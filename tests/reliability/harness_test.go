// Package reliability_test is the T035 scoped fault-injection harness. Every
// fault lives in a test-owned in-process fake: a scripted native model or
// hosted caller, a fake MCP transport over the real billing.Service backed by
// an in-memory transactional repository, a temp-dir retrieval index, and the
// real JSONL writer with test-chosen limits or validator. Nothing here touches
// the host network, processes, Docker, PostgreSQL or any real service.
package reliability_test

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"testing"
	"time"

	"mcpbench/internal/agent"
	"mcpbench/internal/billing"
	"mcpbench/internal/hosted"
	"mcpbench/internal/ollama"
	"mcpbench/internal/retrieval"
	"mcpbench/internal/retrieval/embed"
	"mcpbench/internal/retrieval/hierarchical"
	"mcpbench/internal/retrieval/hybrid"
	"mcpbench/internal/retrieval/index"
	"mcpbench/internal/retrieval/semantic"
	"mcpbench/observability"
)

// ---- fault table ----------------------------------------------------------

type wantFailure struct {
	Event       string `json:"event"`
	Stage       string `json:"stage"`
	Code        string `json:"code"`
	Disposition string `json:"disposition"`
}

type expect struct {
	Result          string        `json:"result"` // "returned" or "error"
	Status          string        `json:"status"`
	LoadError       string        `json:"load_error,omitempty"`
	SelectCode      string        `json:"select_code,omitempty"`
	Failures        []wantFailure `json:"failures"`
	Exposed         int           `json:"exposed"` // -1: no retrieval.completed (no fallback)
	ModelRequests   int           `json:"model_requests"`
	ToolDispatches  int           `json:"tool_dispatches"`
	Counts          agent.Counts  `json:"counts"`
	Invoices        int           `json:"invoices"`
	Commits         *int          `json:"commits,omitempty"`
	InvoiceReported *bool         `json:"invoice_reported,omitempty"`
	ArtifactOK      bool          `json:"artifact_complete"`
	TelemetryError  string        `json:"telemetry_error,omitempty"`
	Events          *int          `json:"events,omitempty"`
	OpenOperations  *int          `json:"open_operations,omitempty"`
	EvaluatorLabel  string        `json:"evaluator_label"`
}

type fault struct {
	ID             string `json:"id"`
	Category       string `json:"category"`
	Strategy       string `json:"strategy"`
	Runner         string `json:"runner"`
	Injection      string `json:"injection"`
	PendingPackage string `json:"pending_package,omitempty"`
	Expect         expect `json:"expect"`
}

type table struct {
	Schema  string `json:"schema"`
	Scope   string `json:"scope"`
	Budgets struct {
		ModelTurns       int `json:"model_turns"`
		ToolCalls        int `json:"tool_calls"`
		TransientRetries int `json:"transient_retries"`
		ContextTokens    int `json:"context_tokens"`
		OutputTokens     int `json:"output_tokens"`
	} `json:"budgets"`
	Faults []fault `json:"faults"`
}

func loadTable(t *testing.T) table {
	t.Helper()
	b, err := os.ReadFile("faults.json")
	if err != nil {
		t.Fatal(err)
	}
	var tb table
	dec := json.NewDecoder(bytes.NewReader(b))
	dec.DisallowUnknownFields()
	if err := dec.Decode(&tb); err != nil {
		t.Fatalf("faults.json: %v", err)
	}
	return tb
}

// ---- scripted native model ------------------------------------------------

type scriptedModel struct {
	mu       sync.Mutex
	requests []ollama.Request
	replies  []ollama.Response
	block    bool
}

func (m *scriptedModel) Chat(ctx context.Context, q ollama.Request) (ollama.Response, error) {
	m.mu.Lock()
	m.requests = append(m.requests, q)
	block := m.block
	var r ollama.Response
	var err error
	if !block {
		if len(m.replies) == 0 {
			err = errors.New("script exhausted")
		} else {
			r, m.replies = m.replies[0], m.replies[1:]
		}
	}
	m.mu.Unlock()
	if block {
		<-ctx.Done()
		return ollama.Response{}, ctx.Err()
	}
	return r, err
}

// ---- scripted hosted caller -----------------------------------------------

type chargedTransient struct{}

func (chargedTransient) Error() string          { return "charged transient provider failure" }
func (chargedTransient) ChargedTransient() bool { return true }

// callerStep is one scripted hosted request outcome.
type callerStep struct {
	reply     ollama.Response
	transient bool
	block     bool
}

type scriptedCaller struct {
	mu    sync.Mutex
	calls []agent.Call
	steps []callerStep
}

func (c *scriptedCaller) Complete(ctx context.Context, call agent.Call) (agent.Reply, error) {
	c.mu.Lock()
	c.calls = append(c.calls, call)
	var s callerStep
	if len(c.steps) == 0 {
		c.mu.Unlock()
		return agent.Reply{}, errors.New("script exhausted")
	}
	s, c.steps = c.steps[0], c.steps[1:]
	c.mu.Unlock()
	switch {
	case s.block:
		<-ctx.Done()
		return agent.Reply{}, ctx.Err()
	case s.transient:
		return agent.Reply{}, chargedTransient{}
	}
	return s.reply, nil
}

// ---- replies --------------------------------------------------------------

const createArgs = `{"customer_id":"CUST-001","invoice_date":"2026-11-07","due_date":"2026-11-21","lines":[{"item_id":"SVC-CONSULT","quantity":2}]}`

func tokens(n int) *int { return &n }

func answer(s string) ollama.Response {
	return ollama.Response{Done: true, Message: ollama.Message{Role: "assistant", Content: s}, PromptEvalCount: tokens(900), EvalCount: tokens(20)}
}

func calls(names, args []string) ollama.Response {
	r := ollama.Response{Done: true, Message: ollama.Message{Role: "assistant"}, PromptEvalCount: tokens(900), EvalCount: tokens(40)}
	for i := range names {
		r.Message.ToolCalls = append(r.Message.ToolCalls, ollama.ToolCall{ID: "model-supplied", Function: ollama.Function{Name: names[i], Arguments: json.RawMessage(args[i])}})
	}
	return r
}

func call(name, args string) ollama.Response { return calls([]string{name}, []string{args}) }

// ---- in-memory transactional billing repository ---------------------------

type draft struct {
	hash string
	out  billing.DraftOutput
}

// memoryRepo is a synthetic store: sessions are serialized (the LockKey
// contract), writes are staged and become visible only on commit, exactly
// one SaveDraft per committed create.
type memoryRepo struct {
	mu      sync.Mutex
	drafts  map[string]draft // idempotency key -> committed draft
	commits int
}

func newRepo() *memoryRepo { return &memoryRepo{drafts: map[string]draft{}} }

func (r *memoryRepo) invoices() int { r.mu.Lock(); defer r.mu.Unlock(); return len(r.drafts) }

func (r *memoryRepo) WithSession(ctx context.Context, a billing.Access, tool string, fn func(billing.Session) error) error {
	if _, ok := ctx.Deadline(); !ok {
		return billing.Fail("db_error")
	}
	r.mu.Lock()
	defer r.mu.Unlock()
	s := &memorySession{repo: r, staged: map[string]draft{}}
	if err := fn(s); err != nil {
		return err // rollback: staged writes discarded
	}
	if ctx.Err() != nil {
		return &billing.Error{Code: "db_error", Message: "db_error", Retryable: true}
	}
	for k, d := range s.staged {
		r.drafts[k] = d
		r.commits++
	}
	return nil
}

type memorySession struct {
	repo   *memoryRepo
	staged map[string]draft
}

func (s *memorySession) AllowedTools() []string {
	return []string{billing.ListCustomers, billing.ListItems, billing.CreateDraft}
}
func (s *memorySession) VerifierScope() *billing.Scope { return nil }
func (s *memorySession) Customers(context.Context) ([]billing.Customer, error) {
	return []billing.Customer{{ID: "CUST-001", Name: "Synthetic Studio", Active: true}}, nil
}
func (s *memorySession) Items(context.Context) ([]billing.Item, error) {
	return []billing.Item{{ID: "SVC-CONSULT", Name: "Consulting", Unit: "hour", Currency: "USD", Price: 12500, Active: true}}, nil
}
func (s *memorySession) ActiveCustomers(ctx context.Context) ([]billing.Customer, error) {
	return s.Customers(ctx)
}
func (s *memorySession) ActiveItems(ctx context.Context) ([]billing.Item, error) { return s.Items(ctx) }
func (s *memorySession) LockKey(context.Context, string) error                   { return nil }
func (s *memorySession) FindDraft(_ context.Context, key string) (*billing.DraftOutput, string, error) {
	if d, ok := s.staged[key]; ok {
		return &d.out, d.hash, nil
	}
	if d, ok := s.repo.drafts[key]; ok {
		return &d.out, d.hash, nil
	}
	return nil, "", nil
}
func (s *memorySession) SaveDraft(_ context.Context, key, hash string, d billing.DraftOutput) error {
	s.staged[key] = draft{hash, d}
	return nil
}
func (s *memorySession) Customer(context.Context, string) (*billing.Customer, error) { return nil, nil }
func (s *memorySession) Project(context.Context, string) (*billing.Project, error)   { return nil, nil }
func (s *memorySession) Timesheet(context.Context, string) (*billing.Timesheet, error) {
	return nil, nil
}
func (s *memorySession) Invoice(context.Context, string) (*billing.DraftOutput, error) {
	return nil, nil
}
func (s *memorySession) Projects(context.Context, billing.ProjectQuery) ([]billing.Project, error) {
	return []billing.Project{}, nil
}
func (s *memorySession) Timesheets(context.Context, billing.TimesheetQuery) ([]billing.Timesheet, error) {
	return []billing.Timesheet{}, nil
}
func (s *memorySession) Invoices(context.Context, billing.InvoiceQuery) ([]billing.Invoice, error) {
	return []billing.Invoice{}, nil
}

// ---- fake MCP transport ---------------------------------------------------

// transport is the agent.Tools seam: it carries trusted access (never model
// arguments) into the real billing.Service, and injects scoped faults.
type transport struct {
	mu         sync.Mutex
	service    billing.Service
	access     billing.Access
	listed     func() []agent.Tool
	listErr    error
	callDown   bool // every Call fails before reaching the store
	hang       bool // Call blocks until its context ends
	loseAfter  int  // the first N responses are lost after the store returns
	dispatches int
	args       []string
}

func (f *transport) List(context.Context) ([]agent.Tool, error) {
	if f.listErr != nil {
		return nil, f.listErr
	}
	return f.listed(), nil
}

func (f *transport) Call(ctx context.Context, name string, args json.RawMessage) (agent.ToolResult, error) {
	f.mu.Lock()
	f.dispatches++
	f.args = append(f.args, string(args))
	down, hang := f.callDown, f.hang
	f.mu.Unlock()
	if down {
		return agent.ToolResult{}, agent.TransientError{}
	}
	if hang {
		<-ctx.Done()
		return agent.ToolResult{}, ctx.Err()
	}
	v, err := f.service.Call(ctx, f.access, name, args)
	f.mu.Lock()
	lose := f.loseAfter > 0
	if lose {
		f.loseAfter--
	}
	f.mu.Unlock()
	if lose {
		return agent.ToolResult{}, agent.TransientError{} // committed, ack lost
	}
	if err != nil {
		var b *billing.Error
		if !errors.As(err, &b) {
			b = billing.Fail("tool_error")
		}
		return agent.ToolResult{ToolID: name, IsError: true, Error: &agent.ToolError{Code: b.Code, Message: b.Code, Retryable: b.Retryable}}, nil
	}
	raw, _ := json.Marshal(v)
	return agent.ToolResult{ToolID: name, Result: raw}, nil
}

func smoke3Listing() []agent.Tool {
	out := []agent.Tool{}
	for _, n := range []string{billing.ListCustomers, billing.ListItems, billing.CreateDraft} {
		out = append(out, agent.Tool{Name: n, Description: "Synthetic billing tool", InputSchema: map[string]any{"type": "object", "properties": map[string]any{}}})
	}
	return out
}

// ---- ten-tool catalog and retrieval index ---------------------------------

type catalogTool struct {
	Name, Description, Domain, Permission string
}

func contractCatalog(t *testing.T) []catalogTool {
	t.Helper()
	b, err := os.ReadFile("../../contracts/v1/catalog.json")
	if err != nil {
		t.Fatal(err)
	}
	var c struct {
		Tools []catalogTool `json:"tools"`
	}
	if json.Unmarshal(b, &c) != nil || len(c.Tools) != 10 {
		t.Fatal("contract catalog")
	}
	return c.Tools
}

// tenSchema keeps schemas small enough for the frozen 4096-byte pre-check.
func tenSchema(name string, extra bool) map[string]any {
	props := map[string]any{name + "_id": map[string]any{"type": "string"}}
	if extra {
		props["added_after_index_build"] = map[string]any{"type": "string"}
	}
	return map[string]any{"type": "object", "additionalProperties": false, "properties": props}
}

// tenListing is what an ACL-filtered drafter listing returns. changed names
// a tool whose schema changed after the index was built.
func tenListing(c []catalogTool, changed string) func() []agent.Tool {
	return func() []agent.Tool {
		out := []agent.Tool{}
		for _, t := range c {
			out = append(out, agent.Tool{Name: t.Name, Description: t.Description, InputSchema: tenSchema(t.Name, t.Name == changed)})
		}
		return out
	}
}

// retrievalCatalog mirrors what the agent derives from the listing, so an
// index built here matches the run unless a fault intervenes.
func retrievalCatalog(t *testing.T, c []catalogTool, q agent.AgentRequest) retrieval.Catalog {
	t.Helper()
	out := retrieval.Catalog{ID: q.CatalogID, Version: "1", Hash: q.CatalogHash}
	for _, ct := range c {
		raw, err := json.Marshal(tenSchema(ct.Name, false))
		if err != nil {
			t.Fatal(err)
		}
		out.Tools = append(out.Tools, retrieval.Tool{ID: ct.Name, Domain: ct.Domain, Description: ct.Description, Permission: ct.Permission, InputSchema: raw})
	}
	return out
}

// writeIndex builds the dev index for cat and stores it in a temp file.
func writeIndex(t *testing.T, cat retrieval.Catalog) string {
	t.Helper()
	idx, err := index.Build(context.Background(), cat, embed.Dev{}, index.Limits{})
	if err != nil {
		t.Fatal(err)
	}
	path := filepath.Join(t.TempDir(), "index.json")
	if err := idx.Write(path); err != nil {
		t.Fatal(err)
	}
	return path
}

func corrupt(t *testing.T, path string) {
	t.Helper()
	b, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	// Flip one hex digit of the recorded index_sha256: the JSON stays valid,
	// so only the integrity check can reject it.
	key := []byte(`"index_sha256":"`)
	i := bytes.LastIndex(b, key)
	if i < 0 {
		t.Fatal("index layout changed: no index_sha256 to corrupt")
	}
	j := i + len(key)
	if b[j] == '0' {
		b[j] = '1'
	} else {
		b[j] = '0'
	}
	if err := os.WriteFile(path, b, 0o600); err != nil {
		t.Fatal(err)
	}
}

// newSelector builds a production selector of the strategy over idx (nil ok).
func newSelector(t *testing.T, strategy string, idx *index.Index) retrieval.Selector {
	t.Helper()
	switch strategy {
	case retrieval.SemanticTopK:
		s, err := semantic.New(idx, embed.Dev{}, semantic.Config{K: semantic.PrimaryK})
		if err != nil {
			t.Fatal(err)
		}
		return s
	case retrieval.Hybrid:
		s, err := hybrid.New(idx, embed.Dev{}, hybrid.DefaultConfig())
		if err != nil {
			t.Fatal(err)
		}
		return s
	case retrieval.Hierarchical:
		// Every hierarchical fault here must fail at index validation, before routing.
		router := hierarchical.RouterFunc(func(context.Context, hierarchical.RouteRequest) (hierarchical.RouteResponse, error) {
			t.Error("routing call made despite an index fault")
			return hierarchical.RouteResponse{}, errors.New("unexpected routing call")
		})
		s, err := hierarchical.New(hierarchical.Config{Index: idx, Embedder: embed.Dev{}, Router: router, K: semantic.PrimaryK})
		if err != nil {
			t.Fatal(err)
		}
		return s
	}
	t.Fatalf("no selector for %q", strategy)
	return nil
}

// launchSelector is the launcher shape this harness assumes: index.Load, and
// on failure a selector that reports the Load error. No production launcher
// wires a ranked strategy yet (cmd/agent knows smoke3 and full_context_ten),
// and semantic/hybrid New accept only an *index.Index, so a Load error cannot
// reach the selector except through a wrapper like this one.
type launchSelector struct {
	strategy string
	err      error
}

func (l launchSelector) Strategy() string { return l.strategy }
func (l launchSelector) Select(context.Context, retrieval.Request) (retrieval.Selection, error) {
	return retrieval.Selection{}, l.err
}

func exposure(strategy string, sel retrieval.Selector) agent.Exposure {
	return agent.Exposure{Name: strategy, Selector: sel, Grants: agent.DefaultGrants()}
}

// ---- requests, writers and evidence ---------------------------------------

func nativeRequest(t *testing.T) (agent.AgentRequest, agent.AuthInput) {
	t.Helper()
	b, err := os.ReadFile("../../contracts/v1/agent-request.example.json")
	if err != nil {
		t.Fatal(err)
	}
	var q agent.AgentRequest
	if err := agent.Decode("AgentRequest", b, &q); err != nil {
		t.Fatal(err)
	}
	return q, agent.AuthInput{SchemaVersion: 1, RunID: q.RunID, AttemptID: q.AttemptID, Mode: "agent", Capability: strings.Repeat("a", 64), IdempotencyKey: "idem-reliability-one"}
}

// hostedInvocation refreshes the offline example admission so validation passes now.
func hostedInvocation(t *testing.T) (hosted.Object, agent.AuthInput) {
	t.Helper()
	raw, err := os.ReadFile("../../contracts/hosted/v1/invocation.example.json")
	if err != nil {
		t.Fatal(err)
	}
	v, err := hosted.Parse(raw, true)
	if err != nil {
		t.Fatal(err)
	}
	inv := v.(map[string]any)
	admission := hosted.Obj(inv, "admission")
	stamp := time.Now().UTC().Truncate(time.Second).Format(time.RFC3339)
	for _, f := range []string{"admitted_at", "endpoint_checked_at", "privacy_checked_at", "compatibility_checked_at", "key_checked_at"} {
		admission[f] = stamp
	}
	digest := hosted.CanonicalHash(admission)
	hosted.Obj(inv, "request")["admission_hash"] = digest
	hosted.Obj(inv, "reserved_grant")["admission_hash"] = digest
	r := hosted.Obj(inv, "request")
	return inv, agent.AuthInput{SchemaVersion: 1, RunID: hosted.Str(r, "run_id"), AttemptID: hosted.Str(r, "attempt_id"), Mode: "agent", Capability: strings.Repeat("a", 64), IdempotencyKey: "idem-reliability-one"}
}

type writerFault struct {
	maxEvents  int
	rejectType string
}

func newWriter(t *testing.T, a agent.AuthInput, wf writerFault) (*observability.Writer, string) {
	t.Helper()
	path := filepath.Join(t.TempDir(), "events.jsonl")
	validate := agent.ValidateEvent
	if wf.rejectType != "" {
		validate = func(e map[string]any) error {
			if e["event_type"] == wf.rejectType {
				return errors.New("injected telemetry loss")
			}
			return agent.ValidateEvent(e)
		}
	}
	w, err := observability.New(path, observability.Context{RunID: a.RunID, AttemptID: a.AttemptID, Source: "agent"},
		observability.Options{Validate: validate, Secrets: []string{a.Capability, a.IdempotencyKey}, MaxEvents: wf.maxEvents})
	if err != nil {
		t.Fatal(err)
	}
	return w, path
}

func readEvents(t *testing.T, path string) []map[string]any {
	t.Helper()
	b, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	out := []map[string]any{}
	for _, line := range strings.Split(strings.TrimRight(string(b), "\n"), "\n") {
		if line == "" {
			continue
		}
		var ev map[string]any
		if err := json.Unmarshal([]byte(line), &ev); err != nil {
			t.Fatalf("event line is not JSON: %v", err)
		}
		if err := agent.ValidateEvent(ev); err != nil {
			t.Fatalf("persisted event fails the contract: %v", err)
		}
		out = append(out, ev)
	}
	return out
}

func failuresOf(evs []map[string]any) []wantFailure {
	out := []wantFailure{}
	for _, ev := range evs {
		data, _ := ev["data"].(map[string]any)
		f, ok := data["failure"].(map[string]any)
		if !ok {
			continue
		}
		out = append(out, wantFailure{Event: ev["event_type"].(string), Stage: f["stage"].(string), Code: f["code"].(string), Disposition: f["disposition"].(string)})
	}
	return out
}

func exposedOf(evs []map[string]any) int {
	n := -1
	for _, ev := range evs {
		if ev["event_type"] == "retrieval.completed" {
			if n != -1 {
				return -2 // more than one selection step
			}
			n = len(ev["data"].(map[string]any)["exposed_tool_ids"].([]any))
		}
	}
	return n
}

// observed is everything a scenario reports for assertion.
type observed struct {
	result      agent.AgentResult
	runErr      error
	closeErr    error
	summary     observability.Summary
	events      []map[string]any
	requests    int
	dispatches  int
	repo        *memoryRepo
	loadErr     error
	selectErr   error
	nativeReqs  []ollama.Request
	hostedCalls []agent.Call
	transport   *transport
}
