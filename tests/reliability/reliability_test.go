package reliability_test

import (
	"context"
	"encoding/json"
	"errors"
	"path/filepath"
	"reflect"
	"strings"
	"testing"
	"time"

	"mcpbench/internal/agent"
	"mcpbench/internal/billing"
	"mcpbench/internal/retrieval"
	"mcpbench/internal/retrieval/embed"
	"mcpbench/internal/retrieval/index"
	"mcpbench/observability"
)

// otherCatalogHash is a syntactically valid hash no fixture uses.
const otherCatalogHash = "1111111111111111111111111111111111111111111111111111111111111111"

type scenario func(t *testing.T, f fault) observed

// scenarios maps every fault ID in faults.json to its injection.
var scenarios = map[string]scenario{
	"control_semantic":                 retrievalScenario("control"),
	"control_hybrid":                   retrievalScenario("control"),
	"index_missing_semantic":           retrievalScenario("missing"),
	"index_missing_hybrid":             retrievalScenario("missing"),
	"index_missing_hierarchical":       retrievalScenario("missing"),
	"index_corrupt_semantic":           retrievalScenario("corrupt"),
	"index_corrupt_hybrid":             retrievalScenario("corrupt"),
	"index_corrupt_hierarchical":       retrievalScenario("corrupt"),
	"schema_change_semantic":           retrievalScenario("schema_change"),
	"schema_change_hybrid":             retrievalScenario("schema_change"),
	"schema_change_hierarchical":       retrievalScenario("schema_change"),
	"catalog_hash_change_semantic":     retrievalScenario("catalog_hash_change"),
	"catalog_hash_change_hybrid":       retrievalScenario("catalog_hash_change"),
	"catalog_hash_change_hierarchical": retrievalScenario("catalog_hash_change"),

	"mcp_list_outage": func(t *testing.T, f fault) observed {
		tr := newTransport(t)
		tr.listErr = errors.New("connection refused (injected)")
		return runNative(t, tr, &scriptedModel{replies: nil}, context.Background(), writerFault{})
	},
	"mcp_call_outage": func(t *testing.T, f fault) observed {
		tr := newTransport(t)
		tr.callDown = true
		m := &scriptedModel{replies: replies(call(billing.CreateDraft, createArgs), answer("The billing service is unavailable."))}
		return runNative(t, tr, m, context.Background(), writerFault{})
	},
	"mcp_call_hang": func(t *testing.T, f fault) observed {
		tr := newTransport(t)
		tr.hang = true
		ctx, cancel := context.WithTimeout(context.Background(), 150*time.Millisecond)
		defer cancel()
		m := &scriptedModel{replies: replies(call(billing.CreateDraft, createArgs), answer("unreachable"))}
		return runNative(t, tr, m, ctx, writerFault{})
	},
	"mcp_timeout_after_commit": func(t *testing.T, f fault) observed {
		tr := newTransport(t)
		tr.loseAfter = 1
		m := &scriptedModel{replies: replies(call(billing.CreateDraft, createArgs), answer("Saved the server invoice."))}
		o := runNative(t, tr, m, context.Background(), writerFault{})
		sameArgs(t, tr)
		return o
	},
	"mcp_timeout_after_commit_twice": func(t *testing.T, f fault) observed {
		tr := newTransport(t)
		tr.loseAfter = 2
		m := &scriptedModel{replies: replies(call(billing.CreateDraft, createArgs), answer("Outcome unknown."))}
		o := runNative(t, tr, m, context.Background(), writerFault{})
		sameArgs(t, tr)
		return o
	},

	"model_timeout_native": func(t *testing.T, f fault) observed {
		ctx, cancel := context.WithTimeout(context.Background(), 100*time.Millisecond)
		defer cancel()
		return runNative(t, newTransport(t), &scriptedModel{block: true}, ctx, writerFault{})
	},
	"model_timeout_hosted": func(t *testing.T, f fault) observed {
		ctx, cancel := context.WithTimeout(context.Background(), 100*time.Millisecond)
		defer cancel()
		return runHosted(t, newTransport(t), &scriptedCaller{steps: []callerStep{{block: true}, {block: true}}}, ctx)
	},
	"model_charged_transient_then_timeout": func(t *testing.T, f fault) observed {
		ctx, cancel := context.WithTimeout(context.Background(), 100*time.Millisecond)
		defer cancel()
		return runHosted(t, newTransport(t), &scriptedCaller{steps: []callerStep{{transient: true}, {block: true}, {block: true}}}, ctx)
	},
	"model_charged_transient_twice": func(t *testing.T, f fault) observed {
		c := &scriptedCaller{steps: []callerStep{{transient: true}, {transient: true}, {transient: true}}}
		return runHosted(t, newTransport(t), c, context.Background())
	},
	"shared_retry_budget_model_then_tool": func(t *testing.T, f fault) observed {
		tr := newTransport(t)
		tr.callDown = true
		c := &scriptedCaller{steps: []callerStep{{transient: true}, {reply: call(billing.ListCustomers, `{}`)}, {reply: answer("Customers unavailable.")}}}
		return runHosted(t, tr, c, context.Background())
	},

	"duplicate_create_same_turn": func(t *testing.T, f fault) observed {
		tr := newTransport(t)
		m := &scriptedModel{replies: replies(calls([]string{billing.CreateDraft, billing.CreateDraft}, []string{createArgs, createArgs}), answer("Created one draft."))}
		o := runNative(t, tr, m, context.Background(), writerFault{})
		sameArgs(t, tr)
		sameInvoiceInResults(t, o, 2)
		return o
	},
	"duplicate_create_across_turns": func(t *testing.T, f fault) observed {
		tr := newTransport(t)
		m := &scriptedModel{replies: replies(call(billing.CreateDraft, createArgs), call(billing.CreateDraft, createArgs), answer("Created one draft."))}
		o := runNative(t, tr, m, context.Background(), writerFault{})
		sameArgs(t, tr)
		sameInvoiceInResults(t, o, 2)
		return o
	},
	"duplicate_create_changed_args": func(t *testing.T, f fault) observed {
		tr := newTransport(t)
		changed := strings.Replace(createArgs, `"quantity":2`, `"quantity":3`, 1)
		m := &scriptedModel{replies: replies(call(billing.CreateDraft, createArgs), call(billing.CreateDraft, changed), answer("Kept the first draft."))}
		o := runNative(t, tr, m, context.Background(), writerFault{})
		sameInvoiceInResults(t, o, 1)
		return o
	},

	"telemetry_capacity": func(t *testing.T, f fault) observed {
		m := &scriptedModel{replies: replies(call(billing.CreateDraft, createArgs), answer("unreachable"))}
		return runNative(t, newTransport(t), m, context.Background(), writerFault{maxEvents: 3})
	},
	"telemetry_loss_after_commit": func(t *testing.T, f fault) observed {
		m := &scriptedModel{replies: replies(call(billing.CreateDraft, createArgs), answer("unreachable"))}
		return runNative(t, newTransport(t), m, context.Background(), writerFault{rejectType: "tool.completed"})
	},
}

func replies(r ...agent.Reply) []agent.Reply { return r }

func newTransport(t *testing.T) *transport {
	t.Helper()
	_, a := nativeRequest(t)
	return &transport{service: billing.Service{Repo: newRepo()}, listed: smoke3Listing,
		access: billing.Access{RunID: a.RunID, AttemptID: a.AttemptID, IdempotencyKey: a.IdempotencyKey, Capability: a.Capability}}
}

func repoOf(tr *transport) *memoryRepo { return tr.service.Repo.(*memoryRepo) }

// sameArgs: every dispatch (retry or duplicate) carried byte-identical
// arguments; the trusted idempotency key is fixed by the transport.
func sameArgs(t *testing.T, tr *transport) {
	t.Helper()
	for _, a := range tr.args {
		if a != tr.args[0] {
			t.Fatalf("dispatch arguments changed: %v", tr.args)
		}
	}
}

// sameInvoiceInResults: n successful create results, all one invoice ID.
func sameInvoiceInResults(t *testing.T, o observed, n int) {
	t.Helper()
	ids := map[string]bool{}
	got := 0
	for _, ev := range o.events {
		if ev["event_type"] != "tool.completed" {
			continue
		}
		raw, _ := json.Marshal(ev["data"].(map[string]any)["tool_result"])
		var r struct {
			Result struct {
				Invoice struct {
					ID string `json:"invoice_id"`
				} `json:"invoice"`
			} `json:"result"`
		}
		json.Unmarshal(raw, &r)
		ids[r.Result.Invoice.ID] = true
		got++
	}
	if got != n || len(ids) != 1 {
		t.Fatalf("create results %d (want %d) with invoice IDs %v", got, n, ids)
	}
}

func runNative(t *testing.T, tr *transport, m *scriptedModel, ctx context.Context, wf writerFault) observed {
	t.Helper()
	q, a := nativeRequest(t)
	return runNativeWith(t, q, a, tr, m, ctx, wf, agent.LegacySmoke3())
}

func runNativeWith(t *testing.T, q agent.AgentRequest, a agent.AuthInput, tr *transport, m *scriptedModel, ctx context.Context, wf writerFault, x agent.Exposure) observed {
	t.Helper()
	w, path := newWriter(t, a, wf)
	r, err := (agent.Runner{Model: m, Tools: tr, Events: w}).RunWith(ctx, q, a, x)
	o := observed{result: r, runErr: err, closeErr: w.Close(), summary: w.Summary(), events: readEvents(t, path),
		requests: len(m.requests), dispatches: tr.dispatches, nativeReqs: m.requests, transport: tr}
	if repo, ok := tr.service.Repo.(*memoryRepo); ok {
		o.repo = repo
	}
	noSecrets(t, a, path, m)
	return o
}

func runHosted(t *testing.T, tr *transport, c *scriptedCaller, ctx context.Context) observed {
	t.Helper()
	inv, a := hostedInvocation(t)
	w, path := newWriter(t, a, writerFault{})
	r, err := (agent.HostedRunner{Caller: c, Tools: tr, Events: w}).RunHostedWith(ctx, inv, a, agent.LegacySmoke3())
	o := observed{result: r, runErr: err, closeErr: w.Close(), summary: w.Summary(), events: readEvents(t, path),
		requests: len(c.calls), dispatches: tr.dispatches, hostedCalls: c.calls, transport: tr, repo: repoOf(tr)}
	noSecrets(t, a, path, nil)
	return o
}

func noSecrets(t *testing.T, a agent.AuthInput, path string, m *scriptedModel) {
	t.Helper()
	for _, ev := range readEvents(t, path) {
		b, _ := json.Marshal(ev)
		if strings.Contains(string(b), a.Capability) || strings.Contains(string(b), a.IdempotencyKey) {
			t.Fatal("trusted auth reached the trace")
		}
	}
	if m != nil {
		for _, q := range m.requests {
			b, _ := json.Marshal(q)
			if strings.Contains(string(b), a.Capability) || strings.Contains(string(b), a.IdempotencyKey) {
				t.Fatal("trusted auth reached a model request")
			}
		}
	}
}

// catalogFromListing is the retrieval catalog the agent derives at run time.
func catalogFromListing(t *testing.T, cat []catalogTool, listed []agent.Tool, hash string, q agent.AgentRequest) retrieval.Catalog {
	t.Helper()
	meta := map[string]catalogTool{}
	for _, c := range cat {
		meta[c.Name] = c
	}
	out := retrieval.Catalog{ID: q.CatalogID, Version: "1", Hash: hash}
	for _, l := range listed {
		raw, _ := json.Marshal(l.InputSchema)
		c := meta[l.Name]
		out.Tools = append(out.Tools, retrieval.Tool{ID: l.Name, Domain: c.Domain, Description: c.Description, Permission: c.Permission, InputSchema: raw})
	}
	return out
}

func retrievalScenario(mode string) scenario {
	return func(t *testing.T, f fault) observed {
		t.Helper()
		q, a := nativeRequest(t)
		cat := contractCatalog(t)
		built := retrievalCatalog(t, cat, q)
		changed := ""
		switch mode {
		case "schema_change":
			changed = "billing_get_invoice"
		case "catalog_hash_change":
			built.Hash = otherCatalogHash
		}
		path := writeIndex(t, built)
		switch mode {
		case "missing":
			path = filepath.Join(t.TempDir(), "absent-index.json")
		case "corrupt":
			corrupt(t, path)
		}
		// The launcher pins the expected catalog hash it was built for; a
		// changed request hash is caught per selection by index.Check.
		idx, loadErr := index.Load(path, built.Hash, embed.Dev{}.Identity())
		var sel retrieval.Selector
		switch {
		case loadErr == nil:
			sel = newSelector(t, f.Strategy, idx)
		case errors.Is(loadErr, retrieval.ErrMissingIndex):
			sel = newSelector(t, f.Strategy, nil) // the production nil-index path
		default:
			sel = launchSelector{f.Strategy, loadErr}
		}
		listing := tenListing(cat, changed)
		runCat := catalogFromListing(t, cat, listing(), q.CatalogHash, q)
		req := retrieval.Request{Query: q.Prompt, Catalog: runCat, Principal: retrieval.Principal{ID: q.PrincipalID, Grants: agent.DefaultGrants()[q.PrincipalID]},
			Budget: retrieval.Budget{ModelTurns: q.Budgets.ModelTurns, ContextTokens: q.Budgets.ContextTokens, OutputTokens: q.Budgets.OutputTokens}}
		direct, selectErr := sel.Select(context.Background(), req)
		if selectErr != nil && len(direct.Tools) != 0 {
			t.Fatal("failed selection exposed tools (fallback)")
		}
		tr := &transport{listed: listing}
		m := &scriptedModel{replies: replies(answer("Finished"))}
		o := runNativeWith(t, q, a, tr, m, context.Background(), writerFault{}, exposure(f.Strategy, sel))
		o.loadErr, o.selectErr = loadErr, selectErr
		return o
	}
}

func evaluatorLabel(o observed) string {
	if !o.summary.ArtifactComplete {
		return "artifact_incomplete"
	}
	if fs := failuresOf(o.events); len(fs) > 0 {
		return fs[0].Code
	}
	if o.result.Status == "timeout" {
		return "model_timeout" // hosted: the status is the only agent-side evidence
	}
	return "none"
}

func TestFaultTable(t *testing.T) {
	tb := loadTable(t)
	if tb.Budgets.ModelTurns != 8 || tb.Budgets.ToolCalls != 12 || tb.Budgets.TransientRetries != 1 || tb.Budgets.ContextTokens != 4096 || tb.Budgets.OutputTokens != 512 {
		t.Fatalf("fault table budgets differ from the frozen v1 budgets: %+v", tb.Budgets)
	}
	seen := map[string]bool{}
	for _, f := range tb.Faults {
		f := f
		if seen[f.ID] {
			t.Fatalf("duplicate fault id %s", f.ID)
		}
		seen[f.ID] = true
		t.Run(f.ID, func(t *testing.T) {
			if f.PendingPackage != "" {
				t.Skipf("SKIP: %s not landed; fault and label registered, run when it exists", f.PendingPackage)
			}
			run, ok := scenarios[f.ID]
			if !ok {
				t.Fatalf("no scenario for fault %s", f.ID)
			}
			check(t, f, run(t, f))
		})
	}
	for id := range scenarios {
		if !seen[id] {
			t.Errorf("scenario %s has no fault table row", id)
		}
	}
}

func check(t *testing.T, f fault, o observed) {
	t.Helper()
	e := f.Expect
	q, _ := nativeRequest(t)
	b := q.Budgets

	switch e.Result {
	case "returned":
		if o.runErr != nil {
			t.Fatalf("run error %v; a fault must return a retained, failed attempt", o.runErr)
		}
		raw, _ := json.Marshal(o.result)
		if err := agent.Validate("AgentResult", raw); err != nil {
			t.Fatalf("attempt result not contract-valid (would drop from denominator): %v", err)
		}
	case "error":
		var le observability.LogError
		if !errors.As(o.runErr, &le) || string(le) != e.TelemetryError {
			t.Fatalf("run error %v, want telemetry LogError %q", o.runErr, e.TelemetryError)
		}
	default:
		t.Fatalf("bad expect.result %q", e.Result)
	}
	if o.result.Status != e.Status {
		t.Errorf("status %q, want %q", o.result.Status, e.Status)
	}
	if got := failuresOf(o.events); !reflect.DeepEqual(got, e.Failures) {
		t.Errorf("failure labels\n got %+v\nwant %+v", got, e.Failures)
	}
	if got := exposedOf(o.events); got != e.Exposed {
		t.Errorf("exposed %d, want %d (-1 = no selection completed, no fallback)", got, e.Exposed)
	}
	if o.requests != e.ModelRequests {
		t.Errorf("model requests %d, want %d", o.requests, e.ModelRequests)
	}
	if o.dispatches != e.ToolDispatches {
		t.Errorf("tool dispatches %d, want %d", o.dispatches, e.ToolDispatches)
	}
	if o.result.Counts != e.Counts {
		t.Errorf("counts %+v, want %+v", o.result.Counts, e.Counts)
	}
	invoices, commits := 0, 0
	if o.repo != nil {
		invoices, commits = o.repo.invoices(), o.repo.commits
	}
	if invoices != e.Invoices {
		t.Errorf("invoices %d, want %d", invoices, e.Invoices)
	}
	if e.Commits != nil && commits != *e.Commits {
		t.Errorf("commits %d, want %d", commits, *e.Commits)
	}
	if e.InvoiceReported != nil {
		reported := o.result.FinalAnswer.InvoiceID != nil
		if reported != *e.InvoiceReported {
			t.Errorf("invoice reported %v, want %v", reported, *e.InvoiceReported)
		}
		if reported && o.repo != nil {
			stored := false
			for _, d := range o.repo.drafts {
				stored = stored || d.out.Invoice.ID == *o.result.FinalAnswer.InvoiceID
			}
			if !stored {
				t.Error("reported invoice is not the stored one")
			}
		}
	}

	// Artifact completeness and preserved summary.
	s := o.summary
	if s.ArtifactComplete != e.ArtifactOK || !s.Closed {
		t.Errorf("summary %+v, want artifact_complete=%v and closed", s, e.ArtifactOK)
	}
	if e.ArtifactOK && o.closeErr != nil {
		t.Errorf("close error %v on a complete artifact", o.closeErr)
	}
	if e.TelemetryError != "" {
		if s.Error != e.TelemetryError || o.closeErr == nil || o.closeErr.Error() != e.TelemetryError {
			t.Errorf("summary error %q / close %v, want %q", s.Error, o.closeErr, e.TelemetryError)
		}
	}
	if e.Events != nil && (s.Events != *e.Events || len(o.events) != *e.Events) {
		t.Errorf("summary events %d, persisted %d, want %d", s.Events, len(o.events), *e.Events)
	}
	if e.OpenOperations != nil && s.OpenOperations != *e.OpenOperations {
		t.Errorf("open operations %d, want %d", s.OpenOperations, *e.OpenOperations)
	}

	// Retrieval failure codes, at the Load and Select layers.
	if e.LoadError != "" {
		want := map[string]error{"missing": retrieval.ErrMissingIndex, "corrupt": index.ErrCorrupt}[e.LoadError]
		if !errors.Is(o.loadErr, want) || retrieval.FailureCode(o.loadErr) != e.SelectCode {
			t.Errorf("load error %v (code %q), want %v / %q", o.loadErr, retrieval.FailureCode(o.loadErr), want, e.SelectCode)
		}
	}
	if e.SelectCode != "" && retrieval.FailureCode(o.selectErr) != e.SelectCode {
		t.Errorf("select error %v -> %q, want %q", o.selectErr, retrieval.FailureCode(o.selectErr), e.SelectCode)
	}
	if e.SelectCode == "" && f.Category == "control" && o.selectErr != nil {
		t.Errorf("control selection failed: %v", o.selectErr)
	}

	if got := evaluatorLabel(o); got != e.EvaluatorLabel {
		t.Errorf("evaluator label %q, want %q", got, e.EvaluatorLabel)
	}

	// Shared budgets: an injected fault never grants extra turns, tool calls,
	// retries or tokens beyond the frozen totals, and nothing goes uncounted.
	c := o.result.Counts
	if c.ModelCalls > b.ModelTurns || c.ToolCalls > b.ToolCalls || c.Retries > b.TransientRetries {
		t.Errorf("counts %+v exceed frozen budgets %+v", c, b)
	}
	if o.requests != c.ModelCalls {
		t.Errorf("%d model requests but %d counted: uncharged request", o.requests, c.ModelCalls)
	}
	if o.dispatches > c.ToolCalls {
		t.Errorf("%d dispatches but %d counted tool calls", o.dispatches, c.ToolCalls)
	}
	for i, r := range o.nativeReqs {
		if r.Options["num_ctx"] != b.ContextTokens || r.Options["num_predict"] != b.OutputTokens {
			t.Errorf("native request %d token settings %v changed from frozen budgets", i, r.Options)
		}
	}
	retries := 0
	for _, hc := range o.hostedCalls {
		if hc.Retry {
			retries++
		}
	}
	if retries > b.TransientRetries || (len(o.hostedCalls) > 0 && retries != c.Retries-toolRetries(o)) {
		t.Errorf("hosted retry requests %d vs counted retries %d", retries, c.Retries)
	}
	for _, ev := range o.events {
		if ev["event_type"] != "model.completed" {
			continue
		}
		d := ev["data"].(map[string]any)
		if pt, ok := d["prompt_tokens"].(float64); ok && int(pt) > b.ContextTokens {
			t.Errorf("prompt tokens %v over context budget", pt)
		}
		if ot, ok := d["output_tokens"].(float64); ok && int(ot) > b.OutputTokens {
			t.Errorf("output tokens %v over output budget", ot)
		}
	}
}

// toolRetries counts tool retries (tool.started with retry_index 1).
func toolRetries(o observed) int {
	n := 0
	for _, ev := range o.events {
		if ev["event_type"] == "tool.started" && ev["data"].(map[string]any)["retry_index"] == float64(1) {
			n++
		}
	}
	return n
}
