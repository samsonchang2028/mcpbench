package agent

import (
	"bytes"
	"context"
	"encoding/json"
	"mcpbench/internal/ollama"
	"mcpbench/internal/retrieval"
	"mcpbench/observability"
	"os"
	"os/exec"
	"reflect"
	"strings"
	"testing"
	"time"
)

// Captured from the pre-seam hardcoded exposure (commit 3fba8aa) with the same
// fakes: the default path must reproduce these bytes exactly.
var legacyGolden = map[string][2]string{
	"billing-drafter": {"912509ca8dc87b368915d358068b32b1d49acde49aaa01f4e3d1f4d6da19e800", `{"authorized_tool_ids":["billing_list_customers","billing_list_items","billing_create_draft_invoice"],"catalog_hash":"ba4fd63a813139a67c1ff960dbb29589f11fa12b821875f0ad73172482d2137b","duration_ms":0,"exposed_tool_ids":["billing_list_customers","billing_list_items","billing_create_draft_invoice"],"query_hash":"09ebfa26aef330fc942da8be63953ba244eec8896d47ef1d9abf9d9d98d92825","schema_hash":"5cb835e1a9f1d7491722d9ae89df6c03c7bac28d56dc11b65d5067d6b420cbc2"}`},
	"billing-reader":  {"1f48ae8e34a043abb2693cc258606652e744524eb5226106f1910c3481073928", `{"authorized_tool_ids":["billing_list_customers","billing_list_items"],"catalog_hash":"ba4fd63a813139a67c1ff960dbb29589f11fa12b821875f0ad73172482d2137b","duration_ms":0,"exposed_tool_ids":["billing_list_customers","billing_list_items"],"query_hash":"09ebfa26aef330fc942da8be63953ba244eec8896d47ef1d9abf9d9d98d92825","schema_hash":"69a74691caae3d0a473d66bf73d7288fb54256e520b0677676496a8e304b3011"}`},
}

func events(t *testing.T, path string) []map[string]any {
	t.Helper()
	b, e := os.ReadFile(path)
	if e != nil {
		t.Fatal(e)
	}
	out := []map[string]any{}
	for _, line := range strings.Split(strings.TrimSpace(string(b)), "\n") {
		var ev map[string]any
		if json.Unmarshal([]byte(line), &ev) != nil {
			t.Fatal("bad event line")
		}
		out = append(out, ev)
	}
	return out
}
func eventsOf(evs []map[string]any, kind string) []map[string]any {
	out := []map[string]any{}
	for _, ev := range evs {
		if ev["event_type"] == kind {
			out = append(out, ev)
		}
	}
	return out
}

func TestDefaultExposureBytesUnchanged(t *testing.T) {
	for _, p := range []string{"billing-drafter", "billing-reader"} {
		for _, explicit := range []bool{false, true} {
			q, a, w, path := fixture(t)
			q.PrincipalID = p
			m := &fakeModel{replies: []ollama.Response{answer("Finished")}}
			r := Runner{m, &fakeTools{principal: p}, w}
			var e error
			if explicit {
				_, e = r.RunWith(context.Background(), q, a, LegacySmoke3())
			} else {
				_, e = r.Run(context.Background(), q, a)
			}
			if e != nil || w.Close() != nil {
				t.Fatal(e)
			}
			req, _ := json.Marshal(m.messages[0])
			got := eventsOf(events(t, path), "retrieval.completed")
			data, _ := json.Marshal(got[0]["data"])
			if len(got) != 1 || hash(req) != legacyGolden[p][0] || string(data) != legacyGolden[p][1] {
				t.Fatalf("%s legacy exposure bytes changed: %s %s", p, hash(req), data)
			}
		}
	}
	if x, e := ExposureByName(""); e != nil || x.Name != ExposureSmoke3 {
		t.Fatal("default exposure is not the legacy smoke cohort")
	}
	if x, e := ExposureByName(ExposureFullContext); e != nil || !x.Pinned() || x.Name == ExposureFullContextTen || x.legacy() {
		t.Fatal("full_context does not resolve to the pinned v3 cohort")
	}
	for _, name := range []string{"full-context", ExposureSemantic, ExposureHybrid, ExposureHierarchical} {
		if _, e := ExposureByName(name); e == nil {
			t.Fatalf("exposure %q accepted without its index", name)
		}
	}
}

func TestEmbeddedCatalogMatchesContract(t *testing.T) {
	b, e := os.ReadFile("../../contracts/v1/catalog.json")
	if e != nil || !bytes.Equal(b, catalogBytes) {
		t.Fatal("internal/agent/catalog.json differs from contracts/v1/catalog.json")
	}
	b, e = os.ReadFile("../../catalog/v1/ten-tool.snapshot.json")
	if e != nil || !bytes.Equal(b, snapshotBytes) {
		t.Fatal("internal/agent/ten-tool.snapshot.json differs from catalog/v1/ten-tool.snapshot.json")
	}
	if _, e = snapshotCatalog(); e != nil {
		t.Fatal(e)
	}
}

// tenTools lists the catalog as the ACL-filtered MCP server would, in catalog
// (not tool-ID) order, with distinct schemas compared byte for byte. The frozen
// v1 budget (4096 context tokens, byte-bound pre-check) keeps them small.
type tenTools struct {
	fakeTools
	only map[string]bool
}

func (f *tenTools) List(context.Context) ([]Tool, error) {
	catalog, _ := tenCatalog()
	var c struct {
		Tools []catalogEntry `json:"tools"`
	}
	json.Unmarshal(catalogBytes, &c)
	out := []Tool{}
	for _, t := range c.Tools {
		if f.only != nil && !f.only[t.Name] || f.principal == "billing-reader" && catalog[t.Name].Permission != "billing:read" {
			continue
		}
		out = append(out, Tool{t.Name, t.Description, tenSchema(t.Name)})
	}
	return out, nil
}
func tenSchema(name string) map[string]any {
	return map[string]any{"type": "object", "additionalProperties": false, "properties": map[string]any{
		name + "_probe": map[string]any{"type": "string", "description": "probe " + name}}}
}
func tenFixture(t *testing.T, p string) (AgentRequest, AuthInput, *observability.Writer, string) {
	q, a, w, path := fixture(t)
	q.PrincipalID = p
	return q, a, w, path
}

func TestFullContextTenExposesAllAuthorizedSchemas(t *testing.T) {
	for p, want := range map[string]int{"billing-drafter": 10, "billing-reader": 9} {
		q, a, w, path := tenFixture(t, p)
		var trace *retrieval.CostTrace
		x := FullContextTen()
		x.Trace = func(c retrieval.CostTrace) error { trace = &c; return nil }
		m := &fakeModel{replies: []ollama.Response{selection("billing_get_customer", `{"customer_id":"cust_0001"}`), answer("Finished")}}
		f := &tenTools{fakeTools: fakeTools{principal: p, result: ToolResult{ToolID: "billing_get_customer", Result: json.RawMessage(`{"customer":null}`)}}}
		r, e := (Runner{m, f, w}).RunWith(context.Background(), q, a, x)
		if e != nil || w.Close() != nil {
			t.Fatal(e)
		}
		tools := m.messages[0].Tools
		if len(tools) != want || trace == nil || len(trace.ExposedIDs) != want || r.Counts.ModelCalls != 2 {
			t.Fatalf("%s exposed %d tools, result %+v", p, len(tools), r)
		}
		for i, tool := range tools {
			if i > 0 && tools[i-1].Function.Name >= tool.Function.Name {
				t.Fatal("full_context_ten is not in tool-ID order")
			}
			got, _ := json.Marshal(tool.Function.Parameters)
			full, _ := json.Marshal(tenSchema(tool.Function.Name))
			if !bytes.Equal(got, full) || trace.ExposedIDs[i] != tool.Function.Name {
				t.Fatalf("schema for %s truncated or altered", tool.Function.Name)
			}
			if tool.Function.Name == CreateTool && p == "billing-reader" {
				t.Fatal("reader exposed draft tool")
			}
		}
		evs := events(t, path)
		data := eventsOf(evs, "retrieval.completed")[0]["data"].(map[string]any)
		if len(data["exposed_tool_ids"].([]any)) != want || !reflect.DeepEqual(data["exposed_tool_ids"], data["authorized_tool_ids"]) || data["query_hash"] != trace.QuerySHA256 || data["catalog_hash"] != trace.CatalogHash {
			t.Fatalf("selection event %v", data)
		}
		if trace.Strategy != retrieval.FullContext || trace.ProtocolID != retrieval.ProtocolID {
			t.Fatal("trace identity")
		}
		b, _ := os.ReadFile(path)
		parityTrace(t, b)
		paritySelectionTrace(t, *trace)
	}
}

// paritySelectionTrace validates the sidecar against the frozen retrieval/v1 contract.
func paritySelectionTrace(t *testing.T, c retrieval.CostTrace) {
	t.Helper()
	b, _ := json.Marshal(c)
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	cmd := exec.CommandContext(ctx, os.Getenv("MCPBENCH_TEST_PYTHON"), "-c", `import sys,json
from contracts import retrieval_validate as r
r.validate("SelectionTrace", json.load(sys.stdin))`)
	cmd.Dir = "../.."
	cmd.Stdin = bytes.NewReader(b)
	if out, e := cmd.CombinedOutput(); e != nil {
		t.Fatalf("SelectionTrace validation: %v %s", e, out)
	}
}

// fakeSelector wraps full context to drop tools, fail, or report routing cost.
type fakeSelector struct {
	keep   map[string]bool
	err    error
	calls  int
	tokens [2]int
	seen   []retrieval.Request
}

func (f *fakeSelector) Strategy() string { return retrieval.Hierarchical }
func (f *fakeSelector) Select(ctx context.Context, req retrieval.Request) (retrieval.Selection, error) {
	f.seen = append(f.seen, req)
	if f.err != nil {
		return retrieval.Selection{}, f.err
	}
	s, e := retrieval.FullContextSelector{}.Select(ctx, req)
	if e != nil {
		return s, e
	}
	s.Trace.Strategy = retrieval.Hierarchical
	if f.keep != nil {
		tools, scores := []retrieval.Tool{}, []float64{}
		for i, tool := range s.Tools {
			if f.keep[tool.ID] {
				tools, scores = append(tools, tool), append(scores, s.Scores[i])
			}
		}
		s.Tools, s.Scores = tools, scores
		s.Trace.ExposedIDs, s.Trace.Scores = []string{}, scores
		for _, tool := range tools {
			s.Trace.ExposedIDs = append(s.Trace.ExposedIDs, tool.ID)
		}
	}
	s.Trace.ModelCalls, s.Trace.PromptTokens, s.Trace.CompletionTokens = f.calls, f.tokens[0], f.tokens[1]
	return s, nil
}

func TestOutOfSelectionCallRejectedWithoutExecution(t *testing.T) {
	// The frozen budget allows 12 tool calls: 12 rejected out-of-selection
	// calls exhaust it exactly like other rejected calls.
	q, a, w, path := tenFixture(t, "billing-drafter")
	sel := &fakeSelector{keep: map[string]bool{"billing_list_items": true}}
	x := FullContextTen()
	x.Selector = sel
	burst := selection("billing_list_customers", `{}`)
	for i := 0; i < q.Budgets.ToolCalls; i++ {
		burst.Message.ToolCalls = append(burst.Message.ToolCalls, ollama.ToolCall{Function: ollama.Function{Name: "billing_get_invoice", Arguments: json.RawMessage(`{"invoice_id":"inv_0001"}`)}})
	}
	m := &fakeModel{replies: []ollama.Response{burst}}
	f := &tenTools{}
	r, e := (Runner{m, f, w}).RunWith(context.Background(), q, a, x)
	if e != nil || w.Close() != nil {
		t.Fatal(e)
	}
	if len(f.calls) != 0 || r.Status != "failed" || r.Counts.ToolCalls != q.Budgets.ToolCalls || len(m.messages[0].Tools) != 1 {
		t.Fatalf("out-of-selection call executed or uncounted: calls=%v result=%+v", f.calls, r)
	}
	if len(sel.seen) != 1 || sel.seen[0].Query != q.Prompt || len(sel.seen[0].History) != 0 {
		t.Fatal("selection not once, prompt-only, history-free")
	}
	fails := eventsOf(events(t, path), "failure")
	reasons := []string{}
	for _, ev := range fails {
		f := ev["data"].(map[string]any)["failure"].(map[string]any)
		reasons = append(reasons, f["code"].(string)+"/"+f["reason"].(string))
	}
	want := []string{}
	for i := 0; i < q.Budgets.ToolCalls; i++ {
		want = append(want, "unknown_tool/tool_not_selected")
	}
	if !reflect.DeepEqual(reasons, append(want, "budget_exhausted/budget_exhausted")) {
		t.Fatalf("failures %v", reasons)
	}
	b, _ := os.ReadFile(path)
	parityTrace(t, b)
}

func TestSelectorErrorFailsWithoutFallback(t *testing.T) {
	for err, code := range map[error]string{retrieval.ErrMissingIndex: "retrieval_unavailable", retrieval.ErrStaleIndex: "index_stale", retrieval.ErrBudget: "budget_exhausted"} {
		q, a, w, path := tenFixture(t, "billing-drafter")
		x := FullContextTen()
		x.Selector = &fakeSelector{err: err}
		traced := false
		x.Trace = func(retrieval.CostTrace) error { traced = true; return nil }
		m := &fakeModel{replies: []ollama.Response{answer("must not run")}}
		f := &tenTools{}
		r, e := (Runner{m, f, w}).RunWith(context.Background(), q, a, x)
		if e != nil || w.Close() != nil {
			t.Fatal(e)
		}
		evs := events(t, path)
		fails := eventsOf(evs, "failure")
		if r.Status != "failed" || len(m.messages) != 0 || len(f.calls) != 0 || traced || len(eventsOf(evs, "retrieval.completed")) != 0 || len(fails) != 1 {
			t.Fatalf("%v fell back or continued: %+v", err, r)
		}
		got := fails[0]["data"].(map[string]any)["failure"].(map[string]any)
		if got["code"] != code || got["stage"] != "retrieval" || fails[0]["phase"] != "retrieval" || got["disposition"] != "terminal" {
			t.Fatalf("%v gave %v", err, got)
		}
		b, _ := os.ReadFile(path)
		parityTrace(t, b)
	}
	// A selector that exposes an ungranted tool is rejected, not trusted.
	q, a, w, _ := tenFixture(t, "billing-reader")
	x := FullContextTen()
	x.Grants = map[string][]string{"billing-reader": {"billing:read"}}
	x.Selector = rogueSelector{}
	m := &fakeModel{}
	if r, e := (Runner{m, &tenTools{fakeTools: fakeTools{principal: "billing-drafter"}}, w}).RunWith(context.Background(), q, a, x); e != nil || r.Status != "failed" || len(m.messages) != 0 {
		t.Fatalf("rogue selection accepted: %+v %v", r, e)
	}
}

type rogueSelector struct{}

func (rogueSelector) Strategy() string { return retrieval.FullContext }
func (rogueSelector) Select(ctx context.Context, req retrieval.Request) (retrieval.Selection, error) {
	req.Principal.Grants = []string{"billing:read", "billing:draft"}
	return retrieval.FullContextSelector{}.Select(ctx, req)
}

func TestRoutingCostChargedToBudgets(t *testing.T) {
	// Seven routing calls leave 1 of 8 turns: the agent's tool turn is the last.
	q, a, w, path := tenFixture(t, "billing-drafter")
	x := FullContextTen()
	sel := &fakeSelector{calls: 7, tokens: [2]int{900, 20}}
	x.Selector = sel
	m := &fakeModel{replies: []ollama.Response{selection("billing_list_items", `{}`), answer("unreachable")}}
	f := &tenTools{}
	r, e := (Runner{m, f, w}).RunWith(context.Background(), q, a, x)
	if e != nil || w.Close() != nil {
		t.Fatal(e)
	}
	if r.Status != "failed" || r.Counts.ModelCalls != 8 || len(m.messages) != 1 || len(f.calls) != 1 || sel.seen[0].Budget.ModelTurns != 8 {
		t.Fatalf("routing call not charged: %+v model=%d", r, len(m.messages))
	}
	starts := eventsOf(events(t, path), "model.started")
	if len(starts) != 1 || starts[0]["call_id"] != "model-8" {
		t.Fatal("agent turn numbering ignores routing call")
	}
	b, _ := os.ReadFile(path)
	parityTrace(t, b)
	for _, tc := range []struct {
		calls  int
		tokens [2]int
		code   string
	}{{8, [2]int{0, 0}, "budget_exhausted"}, {9, [2]int{0, 0}, "budget_exhausted"}, {1, [2]int{4097, 0}, "context_overflow"}, {1, [2]int{10, 513}, "context_overflow"}} {
		q, a, w, path := tenFixture(t, "billing-drafter")
		x := FullContextTen()
		x.Selector = &fakeSelector{calls: tc.calls, tokens: tc.tokens}
		m := &fakeModel{replies: []ollama.Response{answer("unreachable")}}
		r, e := (Runner{m, &tenTools{}, w}).RunWith(context.Background(), q, a, x)
		if e != nil || w.Close() != nil {
			t.Fatal(e)
		}
		fails := eventsOf(events(t, path), "failure")
		if r.Status != "failed" || len(m.messages) != 0 || r.Counts.ModelCalls != tc.calls || len(fails) != 1 ||
			fails[0]["data"].(map[string]any)["failure"].(map[string]any)["code"] != tc.code {
			t.Fatalf("%+v: %+v", tc, r)
		}
	}
}

func TestUnauthorizedToolNeverExposed(t *testing.T) {
	// A principal with no trusted grants: the server listing is ignored for
	// exposure and every call is rejected without execution.
	q, a, w, path := tenFixture(t, "billing-drafter")
	x := FullContextTen()
	x.Grants = map[string][]string{}
	var trace retrieval.CostTrace
	x.Trace = func(c retrieval.CostTrace) error { trace = c; return nil }
	m := &fakeModel{replies: []ollama.Response{selection("billing_list_customers", `{}`), selection(CreateTool, `{}`), answer("none")}}
	f := &tenTools{}
	r, e := (Runner{m, f, w}).RunWith(context.Background(), q, a, x)
	if e != nil || w.Close() != nil {
		t.Fatal(e)
	}
	if len(m.messages[0].Tools) != 0 || len(f.calls) != 0 || r.Status != "completed" || trace.DeniedCount != 10 || len(trace.ExposedIDs) != 0 {
		t.Fatalf("ungranted exposure: tools=%d calls=%v trace=%+v", len(m.messages[0].Tools), f.calls, trace)
	}
	for _, ev := range eventsOf(events(t, path), "failure") {
		if ev["data"].(map[string]any)["failure"].(map[string]any)["code"] != "unauthorized_attempt" {
			t.Fatal("ungranted call not unauthorized_attempt")
		}
	}
	b, _ := os.ReadFile(path)
	parityTrace(t, b)
	paritySelectionTrace(t, trace)
	// A server listing narrower than the trusted grants is not silently a smaller cohort.
	q, a, w, _ = tenFixture(t, "billing-drafter")
	m = &fakeModel{}
	if r, e := (Runner{m, &tenTools{only: map[string]bool{"billing_list_items": true}}, w}).RunWith(context.Background(), q, a, FullContextTen()); e != nil || r.Status != "failed" || len(m.messages) != 0 {
		t.Fatalf("narrowed listing accepted: %+v", r)
	}
}
