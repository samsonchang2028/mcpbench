package agent

import (
	"context"
	"encoding/json"
	"errors"
	"mcpbench/internal/ollama"
	"mcpbench/internal/retrieval"
	"mcpbench/internal/retrieval/embed"
	"mcpbench/internal/retrieval/hierarchical"
	"mcpbench/internal/retrieval/index"
	"mcpbench/observability"
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"testing"
)

const devIndexPath = "../../catalog/v1/ten-tool.dev-index.json"

// snapshotTools serves the ten-tool snapshot schemas, as the real MCP server
// does, so that the dev index's tool digest matches the listing.
type snapshotTools struct{ fakeTools }

func (f *snapshotTools) List(context.Context) ([]Tool, error) {
	raw, e := os.ReadFile("../../catalog/v1/ten-tool.snapshot.json")
	if e != nil {
		return nil, e
	}
	_, c, e := index.ParseSnapshot(raw, index.DefaultLimits())
	if e != nil {
		return nil, e
	}
	out := []Tool{}
	for _, t := range c.Tools {
		if f.principal == "billing-reader" && t.Permission != "billing:read" {
			continue
		}
		var schema map[string]any
		if e := json.Unmarshal(t.InputSchema, &schema); e != nil {
			return nil, e
		}
		out = append(out, Tool{t.ID, t.Description, schema})
	}
	return out, nil
}

func intp(v int) *int       { return &v }
func strp(v string) *string { return &v }

func loadDevIndex(t *testing.T) (*index.Index, embed.Embedder) {
	t.Helper()
	idx, emb, e := LoadIndex(devIndexPath)
	if e != nil {
		t.Fatal(e)
	}
	return idx, emb
}

// pinnedFixture is a v1 example request re-labelled as AgentRequest v3 (or a
// hosted v2 request body) with a pin matching the exposure, and a v3 writer.
func pinnedFixture(t *testing.T, name, principal string, isHosted bool) (AgentRequest, AuthInput, *observability.Writer, string, Exposure) {
	t.Helper()
	return pinnedFixtureAt(t, name, principal, isHosted, devIndexPath)
}

func pinnedFixtureAt(t *testing.T, name, principal string, isHosted bool, indexPath string) (AgentRequest, AuthInput, *observability.Writer, string, Exposure) {
	t.Helper()
	q, a, _, _ := fixture(t)
	q.PrincipalID, q.Strategy, q.SchemaVersion = principal, name, 3
	if isHosted {
		q.SchemaVersion = 2
	}
	pin := &RetrievalPin{Exposure: name, CatalogSize: 10}
	var x Exposure
	var e error
	if name == ExposureFullContext {
		x, e = PinnedExposure(name, nil, nil, nil)
	} else {
		idx, emb, e := LoadIndex(indexPath)
		if e != nil {
			t.Fatal(e)
		}
		pin.K, pin.IndexSHA256, pin.EmbedderConfigSHA256 = intp(5), strp(idx.SHA256()), strp(emb.Identity().ConfigSHA256)
		x, e = PinnedExposure(name, idx, emb, nil)
	}
	if e != nil {
		t.Fatal(e)
	}
	q.Retrieval = pin
	path := filepath.Join(t.TempDir(), "events.jsonl")
	w, e := observability.New(path, observability.Context{RunID: q.RunID, AttemptID: q.AttemptID, Source: "agent"}, observability.Options{Validate: ValidateEvent, Secrets: []string{a.Capability, a.IdempotencyKey}, SchemaVersion: 3})
	if e != nil {
		t.Fatal(e)
	}
	return q, a, w, path, x
}

func counted(r ollama.Response, prompt, output int) ollama.Response {
	r.PromptEvalCount, r.EvalCount = &prompt, &output
	return r
}

func routeTo(domains ...string) ollama.Response {
	b, _ := json.Marshal(map[string]any{"domain_ids": domains})
	return counted(selection(hierarchical.RoutingTool, string(b)), 120, 9)
}

func TestCatalogHashBinding(t *testing.T) {
	q, _, _, _ := fixture(t)
	idx, _ := loadDevIndex(t)
	if catalogCanonicalHash() != q.CatalogHash || CatalogSHA256() != idx.CatalogHash() || CatalogSHA256() == q.CatalogHash {
		t.Fatalf("catalog identities: canonical %s file %s index %s", catalogCanonicalHash(), CatalogSHA256(), idx.CatalogHash())
	}
}

func TestPinnedRankedStrategiesEmitV3(t *testing.T) {
	for _, name := range []string{ExposureSemantic, ExposureHybrid, ExposureHierarchical} {
		for _, p := range []string{"billing-drafter", "billing-reader"} {
			q, a, w, path, x := pinnedFixture(t, name, p, false)
			replies := []ollama.Response{answer("Finished")}
			if name == ExposureHierarchical {
				replies = append([]ollama.Response{routeTo("customers")}, replies...)
			}
			m := &fakeModel{replies: replies}
			r, e := (Runner{m, &snapshotTools{fakeTools: fakeTools{principal: p}}, w}).RunWith(context.Background(), q, a, x)
			if e != nil || w.Close() != nil || r.Status != "completed" {
				t.Fatalf("%s %s: %+v %v", name, p, r, e)
			}
			wantCalls := 1
			agentTurn := m.messages[0]
			if name == ExposureHierarchical {
				wantCalls = 2
				route := m.messages[0]
				if len(route.Tools) != 1 || route.Tools[0].Function.Name != hierarchical.RoutingTool || len(route.Messages) != 2 ||
					!strings.HasPrefix(route.Messages[0].Content, hierarchical.RoutingSystemPrompt) || route.Messages[1].Content != q.Prompt {
					t.Fatalf("routing call %+v", route)
				}
				agentTurn = m.messages[1]
			}
			if r.Counts.ModelCalls != wantCalls || len(m.messages) != wantCalls {
				t.Fatalf("%s counts %+v", name, r.Counts)
			}
			if len(agentTurn.Tools) == 0 || len(agentTurn.Tools) > 5 {
				t.Fatalf("%s exposed %d tools", name, len(agentTurn.Tools))
			}
			b, _ := os.ReadFile(path)
			evs := events(t, path)
			for _, ev := range evs {
				if ev["schema_version"] != float64(3) {
					t.Fatal("mixed event versions")
				}
			}
			data := eventsOf(evs, "retrieval.completed")[0]["data"].(map[string]any)
			exposed := []any{}
			for _, tool := range agentTurn.Tools {
				exposed = append(exposed, tool.Function.Name)
				if name == ExposureHierarchical && !strings.Contains(tool.Function.Name, "customer") {
					t.Fatalf("tool %s outside the chosen domain", tool.Function.Name)
				}
				if tool.Function.Name == CreateTool && p == "billing-reader" {
					t.Fatal("reader exposed draft tool")
				}
			}
			if data["strategy"] != name || data["exposure"] != name || data["k"] != float64(5) || !reflect.DeepEqual(data["exposed_tool_ids"], exposed) ||
				data["semantic_findings"] != false || data["catalog_hash"] != q.CatalogHash || data["index_sha256"] != *q.Retrieval.IndexSHA256 {
				t.Fatalf("%s event %v", name, data)
			}
			cost := data["cost"].(map[string]any)
			if name == ExposureHierarchical && (cost["model_calls"] != float64(1) || cost["routing_prompt_tokens"] != float64(120) || cost["routing_completion_tokens"] != float64(9)) {
				t.Fatalf("routing cost %v", cost)
			}
			// The authoritative Python validator applies the v3 semantic rules.
			parityTrace(t, b)
		}
	}
}

// scriptedCaller stands in for the hosted client: it records every Call.
type scriptedCaller struct {
	calls   []Call
	replies []Reply
	errs    []error
}

func (s *scriptedCaller) Complete(_ context.Context, c Call) (Reply, error) {
	s.calls = append(s.calls, c)
	i := len(s.calls) - 1
	if i < len(s.errs) && s.errs[i] != nil {
		return Reply{}, s.errs[i]
	}
	if i >= len(s.replies) {
		return Reply{}, errors.New("no script")
	}
	return s.replies[i], nil
}

type refusal struct{}

func (refusal) Error() string       { return "refused" }
func (refusal) NotDispatched() bool { return true }

func TestHostedPinnedRoutingUsesCohortCaller(t *testing.T) {
	q, a, w, path, x := pinnedFixture(t, ExposureHierarchical, "billing-drafter", true)
	c := &scriptedCaller{replies: []Reply{routeTo("invoices"), counted(answer("Finished"), 300, 4)}}
	r, e := (Runner{Tools: &snapshotTools{fakeTools: fakeTools{principal: "billing-drafter"}}, Events: w}).run(context.Background(), q, a, true, c, x)
	if e != nil || w.Close() != nil || r.Status != "completed" || r.Counts.ModelCalls != 2 {
		t.Fatalf("%+v %v", r, e)
	}
	if len(c.calls) != 2 || c.calls[0].CallID != "model-1" || !c.calls[0].Standalone || c.calls[0].Retry ||
		c.calls[1].CallID != "model-2" || c.calls[1].Standalone {
		t.Fatalf("calls %+v", c.calls)
	}
	b, _ := os.ReadFile(path)
	if strings.Contains(string(b), `"model.`) {
		t.Fatal("hosted path emitted local model telemetry")
	}
	parityTrace(t, b)
}

func TestHostedPinnedFullContextIsUntruncated(t *testing.T) {
	q, a, w, path, x := pinnedFixture(t, ExposureFullContext, "billing-reader", true)
	c := &scriptedCaller{replies: []Reply{counted(answer("Finished"), 3000, 4)}}
	r, e := (Runner{Tools: &snapshotTools{fakeTools: fakeTools{principal: "billing-reader"}}, Events: w}).run(context.Background(), q, a, true, c, x)
	if e != nil || w.Close() != nil || r.Status != "completed" || len(c.calls[0].Tools) != 9 {
		t.Fatalf("%+v %v", r, e)
	}
	data := eventsOf(events(t, path), "retrieval.completed")[0]["data"].(map[string]any)
	if data["k"] != nil || data["embedder"] != nil || data["detail"].(map[string]any)["kind"] != "none" || !reflect.DeepEqual(data["exposed_tool_ids"], data["authorized_tool_ids"]) {
		t.Fatalf("event %v", data)
	}
	b, _ := os.ReadFile(path)
	parityTrace(t, b)
}

func TestRoutingFailureIsChargedWithoutFallback(t *testing.T) {
	for name, tc := range map[string]struct {
		reply     Reply
		err       error
		wantCalls int
	}{
		"text answer":    {reply: counted(answer("customers"), 100, 3), wantCalls: 1},
		"three domains":  {reply: routeTo("customers", "items", "invoices"), wantCalls: 1},
		"unknown domain": {reply: routeTo("payroll"), wantCalls: 1},
		"no usage":       {reply: selection(hierarchical.RoutingTool, `{"domain_ids":["items"]}`), wantCalls: 1},
		"dispatch error": {err: errors.New("response lost"), wantCalls: 1},
		"refused":        {err: refusal{}, wantCalls: 0},
	} {
		q, a, w, path, x := pinnedFixture(t, ExposureHierarchical, "billing-drafter", true)
		c := &scriptedCaller{replies: []Reply{tc.reply}, errs: []error{tc.err}}
		f := &snapshotTools{fakeTools: fakeTools{principal: "billing-drafter"}}
		r, e := (Runner{Tools: f, Events: w}).run(context.Background(), q, a, true, c, x)
		if e != nil || w.Close() != nil || r.Status != "failed" || r.Counts.ModelCalls != tc.wantCalls || len(c.calls) != 1 || len(f.calls) != 0 {
			t.Fatalf("%s: %+v %v calls %d", name, r, e, len(c.calls))
		}
		evs := events(t, path)
		fails := eventsOf(evs, "failure")
		if len(eventsOf(evs, "retrieval.completed")) != 0 || len(fails) != 1 || fails[0]["data"].(map[string]any)["failure"].(map[string]any)["code"] != "retrieval_unavailable" {
			t.Fatalf("%s: events %v", name, evs)
		}
		b, _ := os.ReadFile(path)
		parityTrace(t, b)
	}
}

func TestPinnedIndexFailuresAreRecorded(t *testing.T) {
	missing, emb, loadErr := LoadIndex(filepath.Join(t.TempDir(), "absent.json"))
	if missing != nil || !errors.Is(loadErr, retrieval.ErrMissingIndex) {
		t.Fatal(loadErr)
	}
	for name, setup := range map[string]func(*AgentRequest, *Exposure){
		"retrieval_unavailable": func(q *AgentRequest, x *Exposure) {
			*x, _ = PinnedExposure(ExposureSemantic, nil, emb, loadErr)
		},
		"index_stale": func(q *AgentRequest, x *Exposure) { q.CatalogHash = strings.Repeat("c", 64) },
	} {
		q, a, w, path, x := pinnedFixture(t, ExposureSemantic, "billing-reader", false)
		setup(&q, &x)
		m := &fakeModel{}
		r, e := (Runner{m, &snapshotTools{fakeTools: fakeTools{principal: "billing-reader"}}, w}).RunWith(context.Background(), q, a, x)
		if e != nil || w.Close() != nil || r.Status != "failed" || len(m.messages) != 0 {
			t.Fatalf("%s: %+v %v", name, r, e)
		}
		fails := eventsOf(events(t, path), "failure")
		if len(fails) != 1 || fails[0]["data"].(map[string]any)["failure"].(map[string]any)["code"] != name {
			t.Fatalf("%s: %v", name, fails)
		}
	}
}

func TestPinMismatchRejectedBeforeAnyCall(t *testing.T) {
	other := strings.Repeat("d", 64)
	for name, edit := range map[string]func(*AgentRequest){
		"v1 request":           func(q *AgentRequest) { q.SchemaVersion, q.Retrieval = 1, nil },
		"pin missing":          func(q *AgentRequest) { q.Retrieval = nil },
		"pin names another":    func(q *AgentRequest) { q.Retrieval.Exposure = ExposureHybrid },
		"strategy differs":     func(q *AgentRequest) { q.Strategy = ExposureHybrid },
		"index hash differs":   func(q *AgentRequest) { q.Retrieval.IndexSHA256 = &other },
		"embedder differs":     func(q *AgentRequest) { q.Retrieval.EmbedderConfigSHA256 = &other },
		"k missing":            func(q *AgentRequest) { q.Retrieval.K = nil },
		"k outside grid":       func(q *AgentRequest) { q.Retrieval.K = intp(4) },
		"scaled catalog":       func(q *AgentRequest) { q.Retrieval.CatalogSize = 100 },
		"hosted version label": func(q *AgentRequest) { q.SchemaVersion = 2 },
	} {
		q, a, w, _, x := pinnedFixture(t, ExposureSemantic, "billing-reader", false)
		edit(&q)
		m := &fakeModel{}
		f := &snapshotTools{fakeTools: fakeTools{principal: "billing-reader"}}
		if _, e := (Runner{m, f, w}).RunWith(context.Background(), q, a, x); e == nil || len(m.messages) != 0 || CheckPin(x, q, false) == nil {
			t.Fatalf("%s accepted", name)
		}
	}
	// Native AgentRequest v3 excludes full_context; unpinned cohorts take no pin.
	q, a, w, _, x := pinnedFixture(t, ExposureFullContext, "billing-reader", false)
	if _, e := (Runner{&fakeModel{}, &snapshotTools{}, w}).RunWith(context.Background(), q, a, x); e == nil {
		t.Fatal("native full_context accepted")
	}
	q, a, w, _, _ = pinnedFixture(t, ExposureSemantic, "billing-reader", false)
	if _, e := (Runner{&fakeModel{}, &snapshotTools{}, w}).RunWith(context.Background(), q, a, FullContextTen()); e == nil {
		t.Fatal("pinned request on an unpinned cohort accepted")
	}
	// The stream version must match: pinned exposures write v3 only.
	q, a, w2, _ := fixture(t)
	if _, e := (Runner{&fakeModel{}, &fakeTools{}, w2}).RunWith(context.Background(), q, a, LegacySmoke3()); e != nil {
		t.Fatal(e)
	}
	q, a, _, _, x = pinnedFixture(t, ExposureSemantic, "billing-reader", false)
	_, _, v2, _ := fixture(t)
	if _, e := (Runner{&fakeModel{}, &snapshotTools{}, v2}).RunWith(context.Background(), q, a, x); e == nil {
		t.Fatal("pinned exposure on a v2 stream accepted")
	}
}

// driftedTools serves one schema that differs from the indexed snapshot.
type driftedTools struct{ snapshotTools }

func (f *driftedTools) List(ctx context.Context) ([]Tool, error) {
	out, e := f.snapshotTools.List(ctx)
	if e == nil {
		out[0].InputSchema.(map[string]any)["description"] = "changed after indexing"
	}
	return out, e
}

func TestListedSchemaDriftIsIndexStale(t *testing.T) {
	for _, name := range []string{ExposureSemantic, ExposureHybrid, ExposureHierarchical} {
		q, a, w, path, x := pinnedFixture(t, name, "billing-drafter", false)
		m := &fakeModel{}
		r, e := (Runner{m, &driftedTools{snapshotTools{fakeTools{principal: "billing-drafter"}}}, w}).RunWith(context.Background(), q, a, x)
		if e != nil || w.Close() != nil || r.Status != "failed" || len(m.messages) != 0 {
			t.Fatalf("%s: %+v %v", name, r, e)
		}
		fails := eventsOf(events(t, path), "failure")
		if len(fails) != 1 || fails[0]["data"].(map[string]any)["failure"].(map[string]any)["code"] != "index_stale" {
			t.Fatalf("%s: %v", name, fails)
		}
	}
}

const prodIndexPath = "../../catalog/v1/ten-tool.prod-index.json"

func TestProductionIndexIsSemanticFinding(t *testing.T) {
	for _, name := range []string{ExposureSemantic, ExposureHybrid, ExposureHierarchical} {
		q, a, w, path, x := pinnedFixtureAt(t, name, "billing-reader", false, prodIndexPath)
		if *q.Retrieval.EmbedderConfigSHA256 != embed.Production().ConfigSHA256 {
			t.Fatal("production index loaded with another embedder")
		}
		replies := []ollama.Response{answer("Finished")}
		if name == ExposureHierarchical {
			replies = append([]ollama.Response{routeTo("customers", "items")}, replies...)
		}
		r, e := (Runner{&fakeModel{replies: replies}, &snapshotTools{fakeTools{principal: "billing-reader"}}, w}).RunWith(context.Background(), q, a, x)
		if e != nil || w.Close() != nil || r.Status != "completed" {
			t.Fatalf("%s: %+v %v", name, r, e)
		}
		data := eventsOf(events(t, path), "retrieval.completed")[0]["data"].(map[string]any)
		label := data["embedder"].(map[string]any)
		if data["semantic_findings"] != true || label["development_only"] != false || label["model_id"] != embed.Production().ModelID || data["index_sha256"] != *q.Retrieval.IndexSHA256 {
			t.Fatalf("%s event %v", name, data)
		}
		b, _ := os.ReadFile(path)
		parityTrace(t, b)
	}
}

func TestProductionIndexUnseenQueryIsStale(t *testing.T) {
	for _, name := range []string{ExposureSemantic, ExposureHybrid, ExposureHierarchical} {
		q, a, w, path, x := pinnedFixtureAt(t, name, "billing-drafter", false, prodIndexPath)
		q.Prompt = "List every customer created this week."
		m := &fakeModel{replies: []ollama.Response{routeTo("customers")}}
		r, e := (Runner{m, &snapshotTools{fakeTools{principal: "billing-drafter"}}, w}).RunWith(context.Background(), q, a, x)
		if e != nil || w.Close() != nil || r.Status != "failed" || len(m.messages) != 0 || r.Counts.ModelCalls != 0 {
			t.Fatalf("%s: %+v %v", name, r, e)
		}
		fails := eventsOf(events(t, path), "failure")
		if len(fails) != 1 || fails[0]["data"].(map[string]any)["failure"].(map[string]any)["code"] != "index_stale" {
			t.Fatalf("%s: %v", name, fails)
		}
	}
}
