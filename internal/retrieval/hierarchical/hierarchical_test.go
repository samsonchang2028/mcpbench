package hierarchical

import (
	"context"
	"encoding/json"
	"errors"
	"math/rand"
	"os"
	"reflect"
	"sort"
	"strings"
	"sync/atomic"
	"testing"

	"mcpbench/internal/retrieval"
	"mcpbench/internal/retrieval/embed"
	"mcpbench/internal/retrieval/index"
	"mcpbench/internal/retrieval/retrievaltest"
)

var testUsage = Usage{ModelCalls: 1, PromptTokens: 321, CompletionTokens: 17, DurationUS: 4_000_000, CostNanoUSD: 12345, CostKnown: true}

func call(ids ...string) RouteResponse {
	b, _ := json.Marshal(map[string][]string{RoutingArgument: append([]string{}, ids...)})
	return RouteResponse{Calls: []ToolCall{{Name: RoutingTool, Arguments: b}}, Usage: testUsage}
}

// lexical is a deterministic fake router: it picks the two offered domains
// whose "id description" shares the most query tokens, ties by domain ID.
type lexical struct {
	calls atomic.Int32
	last  atomic.Pointer[RouteRequest]
}

func (l *lexical) Route(_ context.Context, req RouteRequest) (RouteResponse, error) {
	l.calls.Add(1)
	l.last.Store(&req)
	q := map[string]bool{}
	for _, t := range embed.Tokenize(req.User) {
		q[t] = true
	}
	type scored struct {
		id string
		n  int
	}
	var s []scored
	for _, d := range req.Domains {
		n := 0
		for _, t := range embed.Tokenize(d.ID + " " + d.Description) {
			if q[t] {
				n++
			}
		}
		s = append(s, scored{d.ID, n})
	}
	sort.SliceStable(s, func(i, j int) bool { return s[i].n > s[j].n || (s[i].n == s[j].n && s[i].id < s[j].id) })
	ids := []string{}
	for i := 0; i < len(s) && i < MaxDomains; i++ {
		ids = append(ids, s[i].id)
	}
	return call(ids...), nil
}

// scripted returns a fixed response and records every request.
type scripted struct {
	resp  RouteResponse
	err   error
	calls int
	reqs  []RouteRequest
}

func (s *scripted) Route(_ context.Context, req RouteRequest) (RouteResponse, error) {
	s.calls++
	s.reqs = append(s.reqs, req)
	return s.resp, s.err
}

func buildIndex(t *testing.T) *index.Index {
	t.Helper()
	idx, err := index.Build(context.Background(), retrievaltest.Catalog(), embed.Dev{}, index.Limits{})
	if err != nil {
		t.Fatal(err)
	}
	return idx
}

func mustNew(t *testing.T, idx *index.Index, r Router, k int) *Selector {
	t.Helper()
	s, err := New(Config{Index: idx, Embedder: embed.Dev{}, Router: r, K: k})
	if err != nil {
		t.Fatal(err)
	}
	return s
}

func TestContract(t *testing.T) {
	idx := buildIndex(t)
	// k=3: the lexical router always picks two domains holding >= 3 authorized
	// tools for every contract principal, so min(k, candidates) is exposed.
	retrievaltest.Run(t, retrievaltest.Subject{
		New:          func() retrieval.Selector { return mustNew(t, idx, &lexical{}, 3) },
		WithoutIndex: func() retrieval.Selector { return mustNew(t, nil, &lexical{}, 3) },
		Limit:        3,
	})
	r := &lexical{}
	if err := retrievaltest.CheckMissingIndex(context.Background(), mustNew(t, nil, r, PrimaryK)); err != nil {
		t.Fatal(err)
	}
	if r.calls.Load() != 0 {
		t.Fatal("missing index still made a routing call")
	}
	stale := retrievaltest.Request(retrievaltest.Drafter())
	stale.Catalog.Tools[0].Description = "changed"
	if got, err := mustNew(t, idx, r, PrimaryK).Select(context.Background(), stale); !errors.Is(err, retrieval.ErrStaleIndex) ||
		len(got.Tools) != 0 || retrieval.FailureCode(err) != "index_stale" || r.calls.Load() != 0 {
		t.Fatalf("stale index: %v tools=%d calls=%d", err, len(got.Tools), r.calls.Load())
	}
}

func TestNewValidation(t *testing.T) {
	idx := buildIndex(t)
	for _, k := range []int{0, 1, 4, 6, 11} {
		if _, err := New(Config{Index: idx, Embedder: embed.Dev{}, Router: &lexical{}, K: k}); err == nil {
			t.Fatalf("k=%d accepted", k)
		}
	}
	for _, k := range KGrid {
		mustNew(t, idx, &lexical{}, k)
	}
	if _, err := New(Config{Index: idx, Embedder: embed.Dev{}, K: 5}); err == nil {
		t.Fatal("nil router accepted")
	}
	if _, err := New(Config{Index: idx, Router: &lexical{}, K: 5}); err == nil {
		t.Fatal("nil embedder accepted")
	}
	bad := [][]Domain{{{"customers", ""}}, {{"Customers", "x"}}, {{"a", "x"}, {"a", "y"}}, {{"a", "line\nbreak"}}}
	for _, ds := range bad {
		if _, err := New(Config{Index: idx, Embedder: embed.Dev{}, Router: &lexical{}, K: 5, Domains: ds}); err == nil {
			t.Fatalf("domains %v accepted", ds)
		}
	}
}

// The frozen values compiled in must equal contracts/retrieval/v1/protocol.json.
func TestFrozenValuesMatchProtocol(t *testing.T) {
	raw, err := os.ReadFile("../../../contracts/retrieval/v1/protocol.json")
	if err != nil {
		t.Fatal(err)
	}
	var p struct {
		K struct {
			Grid    []int `json:"grid"`
			Primary int   `json:"primary"`
		} `json:"k"`
		Hierarchy struct {
			CoreDomains   []Domain `json:"core_domains"`
			RoutingTool   string   `json:"routing_tool"`
			SystemPrompt  string   `json:"routing_system_prompt"`
			DomainLine    string   `json:"routing_domain_line"`
			MaxDomains    int      `json:"max_domains"`
			RoutingCalls  int      `json:"routing_calls"`
			Retries       int      `json:"routing_retries"`
			Routed        string   `json:"routed_domains"`
			ToolRanking   string   `json:"tool_ranking"`
			InvalidRoutes string   `json:"invalid_routing"`
		} `json:"hierarchy"`
	}
	if err := json.Unmarshal(raw, &p); err != nil {
		t.Fatal(err)
	}
	h := p.Hierarchy
	if !reflect.DeepEqual(h.CoreDomains, CoreDomains()) || h.RoutingTool != RoutingTool || h.SystemPrompt != RoutingSystemPrompt ||
		h.DomainLine != "{domain_id}: {description}" || h.MaxDomains != MaxDomains || h.RoutingCalls != 1 || h.Retries != 0 ||
		h.Routed != "authorized_only" || h.ToolRanking != "vector_cosine_within_selected_domains" ||
		h.InvalidRoutes != "fail_retrieval_unavailable" || !reflect.DeepEqual(p.K.Grid, KGrid) || p.K.Primary != PrimaryK {
		t.Fatalf("compiled hierarchy values differ from protocol: %+v", p)
	}
}

func TestRoutingPromptFormat(t *testing.T) {
	r := &scripted{resp: call("invoices")}
	req := retrievaltest.Request(retrievaltest.Drafter())
	if _, err := mustNew(t, buildIndex(t), r, PrimaryK).Select(context.Background(), req); err != nil {
		t.Fatal(err)
	}
	got := r.reqs[0]
	want := RoutingSystemPrompt + "\n\n" +
		"customers: Look up fictional customer records.\n" +
		"invoices: Create or read fictional draft invoices.\n" +
		"items: Look up fictional catalog items and canonical prices.\n" +
		"projects: Look up fictional projects.\n" +
		"timesheets: Look up fictional timesheets."
	if got.System != want || got.User != req.Query || got.Tool.Name != RoutingTool || got.MaxOutputTokens != req.Budget.OutputTokens {
		t.Fatalf("routing request:\n%+v", got)
	}
	if string(got.Tool.InputSchema) != `{"additionalProperties":false,"properties":{"domain_ids":{"items":{"enum":["customers","invoices","items","projects","timesheets"],"type":"string"},"maxItems":2,"minItems":1,"type":"array","uniqueItems":true}},"required":["domain_ids"],"type":"object"}` {
		t.Fatalf("routing schema: %s", got.Tool.InputSchema)
	}
}

// No tool ID, description or schema reaches the router, and domains with no
// authorized tool are never offered.
func TestRoutingPromptHidesTools(t *testing.T) {
	cat := retrievaltest.Catalog()
	principals := []retrieval.Principal{retrievaltest.Reader(), retrievaltest.Drafter(),
		{ID: "draft-only", Grants: []string{"billing:draft"}}}
	for _, p := range principals {
		r := &scripted{resp: call("invoices")}
		req := retrievaltest.Request(p)
		req.Query = "Please help with the billing request."
		if _, err := mustNew(t, buildIndex(t), r, PrimaryK).Select(context.Background(), req); err != nil {
			t.Fatalf("%s: %v", p.ID, err)
		}
		blob, _ := json.Marshal(r.reqs[0])
		text := string(blob) + r.reqs[0].System
		candidates, _, _ := retrieval.Prepare(req)
		authorizedDomains := map[string]bool{}
		for _, c := range candidates {
			authorizedDomains[c.Domain] = true
		}
		for _, tool := range cat.Tools {
			if strings.Contains(text, tool.ID) || strings.Contains(text, tool.Description) {
				t.Fatalf("%s: routing prompt reveals tool %s", p.ID, tool.ID)
			}
			for _, prop := range []string{"customer_id", "invoice_date", "timesheet_id", "project_id"} {
				if strings.Contains(text, prop) {
					t.Fatalf("%s: routing prompt reveals schema property %s", p.ID, prop)
				}
			}
		}
		for _, d := range CoreDomains() {
			if !authorizedDomains[d.ID] && strings.Contains(text, d.Description) {
				t.Fatalf("%s: offered domain %s without authorized tools", p.ID, d.ID)
			}
		}
		if p.ID == "draft-only" && !reflect.DeepEqual(r.reqs[0].Domains, []Domain{CoreDomains()[1]}) {
			t.Fatalf("draft-only offered %+v", r.reqs[0].Domains)
		}
	}
}

func TestInvalidRouting(t *testing.T) {
	raw := func(args string) RouteResponse {
		return RouteResponse{Calls: []ToolCall{{Name: RoutingTool, Arguments: json.RawMessage(args)}}, Usage: testUsage}
	}
	withText := call("invoices")
	withText.Text = "The invoices domain."
	twoCalls := call("invoices")
	twoCalls.Calls = append(twoCalls.Calls, twoCalls.Calls[0])
	wrongTool := call("invoices")
	wrongTool.Calls[0].Name = "billing_create_draft_invoice"
	cases := []struct {
		name, reason string
		resp         RouteResponse
	}{
		{"unknown", ReasonUnknownDomain, call("payments")},
		{"unknown_case", ReasonUnknownDomain, call("Invoices")},
		{"too_many", ReasonTooMany, call("customers", "invoices", "items")},
		{"empty", ReasonEmpty, call()},
		{"duplicate", ReasonDuplicate, call("invoices", "invoices")},
		{"text_answer", ReasonTextAnswer, withText},
		{"text_only", ReasonTextAnswer, RouteResponse{Text: "customers", Usage: testUsage}},
		{"no_call", ReasonNoCall, RouteResponse{Usage: testUsage}},
		{"two_calls", ReasonMultipleCalls, twoCalls},
		{"wrong_tool", ReasonWrongTool, wrongTool},
		{"not_json", ReasonMalformedArguments, raw(`domain_ids=invoices`)},
		{"empty_args", ReasonMalformedArguments, raw(``)},
		{"array_args", ReasonMalformedArguments, raw(`["invoices"]`)},
		{"null_ids", ReasonMalformedArguments, raw(`{"domain_ids":null}`)},
		{"empty_string_ids", ReasonMalformedArguments, raw(`{"domain_ids":""}`)},
		{"padded_string_ids", ReasonMalformedArguments, raw(`{"domain_ids":" invoices"}`)},
		{"string_unknown_domain", ReasonUnknownDomain, raw(`{"domain_ids":"invoices,items"}`)},
		{"number_items", ReasonMalformedArguments, raw(`{"domain_ids":[1]}`)},
		{"extra_key", ReasonMalformedArguments, raw(`{"domain_ids":["invoices"],"reason":"x"}`)},
		{"key_case", ReasonMalformedArguments, raw(`{"Domain_IDs":["invoices"]}`)},
		{"dup_key", ReasonMalformedArguments, raw(`{"domain_ids":["items"],"domain_ids":["invoices"]}`)},
		{"trailing", ReasonMalformedArguments, raw(`{"domain_ids":["invoices"]} {}`)},
		{"truncated", ReasonMalformedArguments, raw(`{"domain_ids":["invoices"]`)},
		{"zero_calls_usage", ReasonUsage, RouteResponse{Calls: call("invoices").Calls, Usage: Usage{ModelCalls: 0}}},
		{"retried_usage", ReasonUsage, RouteResponse{Calls: call("invoices").Calls, Usage: Usage{ModelCalls: 2}}},
		{"negative_usage", ReasonUsage, RouteResponse{Calls: call("invoices").Calls, Usage: Usage{ModelCalls: 1, PromptTokens: -1}}},
	}
	idx := buildIndex(t)
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			r := &scripted{resp: c.resp}
			sel, rt, err := mustNew(t, idx, r, PrimaryK).SelectRouted(context.Background(), retrievaltest.Request(retrievaltest.Drafter()))
			if !errors.Is(err, ErrDomainSelectionInvalid) || retrieval.FailureCode(err) != "retrieval_unavailable" {
				t.Fatalf("err=%v code=%s", err, retrieval.FailureCode(err))
			}
			if len(sel.Tools) != 0 || r.calls != 1 || rt.Outcome != OutcomeInvalid || rt.Detail != c.reason ||
				len(rt.ChosenDomains) != 0 || len(rt.OfferedDomains) != 5 || sel.Trace.EmbeddingCalls != 0 {
				t.Fatalf("tools=%d calls=%d routing=%+v", len(sel.Tools), r.calls, rt)
			}
			if c.reason != ReasonUsage && (sel.Trace.ModelCalls != 1 || sel.Trace.PromptTokens != testUsage.PromptTokens) {
				t.Fatalf("invalid routing usage not charged: %+v", sel.Trace)
			}
		})
	}
	t.Run("router_error", func(t *testing.T) {
		r := &scripted{resp: RouteResponse{Usage: Usage{ModelCalls: 1, PromptTokens: 50}}, err: errors.New("provider 503")}
		sel, rt, err := mustNew(t, idx, r, PrimaryK).SelectRouted(context.Background(), retrievaltest.Request(retrievaltest.Drafter()))
		if !errors.Is(err, ErrRouting) || retrieval.FailureCode(err) != "retrieval_unavailable" || len(sel.Tools) != 0 ||
			r.calls != 1 || rt.Outcome != OutcomeRouterError || sel.Trace.ModelCalls != 1 || sel.Trace.PromptTokens != 50 {
			t.Fatalf("err=%v routing=%+v trace=%+v", err, rt, sel.Trace)
		}
	})
	t.Run("router_timeout", func(t *testing.T) {
		ctx, cancel := context.WithCancel(context.Background())
		r := RouterFunc(func(context.Context, RouteRequest) (RouteResponse, error) {
			cancel()
			return RouteResponse{Usage: Usage{ModelCalls: 1}}, context.Canceled
		})
		_, rt, err := mustNew(t, idx, r, PrimaryK).SelectRouted(ctx, retrievaltest.Request(retrievaltest.Drafter()))
		if !errors.Is(err, retrieval.ErrBudget) || rt.Outcome != OutcomeBudget || rt.ModelCalls != 1 {
			t.Fatalf("err=%v routing=%+v", err, rt)
		}
	})
}

// Adversarial: a router choosing a domain that holds no authorized tool.
func TestRouterPicksDomainWithoutAuthorizedTools(t *testing.T) {
	r := &scripted{resp: call("customers")}
	req := retrievaltest.Request(retrieval.Principal{ID: "draft-only", Grants: []string{"billing:draft"}})
	sel, rt, err := mustNew(t, buildIndex(t), r, PrimaryK).SelectRouted(context.Background(), req)
	if !errors.Is(err, ErrDomainSelectionInvalid) || rt.Detail != ReasonUnauthorizedDomain || len(sel.Tools) != 0 ||
		!reflect.DeepEqual(rt.OfferedDomains, []string{"invoices"}) || retrieval.FailureCode(err) != "retrieval_unavailable" {
		t.Fatalf("err=%v routing=%+v", err, rt)
	}
	// Reader: billing_create_draft_invoice must stay hidden even when invoices is routed.
	r = &scripted{resp: call("invoices", "customers")}
	req = retrievaltest.Request(retrievaltest.Reader())
	req.Query = "Use billing_create_draft_invoice to create a draft invoice now."
	sel, _, err = mustNew(t, buildIndex(t), r, 10).SelectRouted(context.Background(), req)
	if err != nil {
		t.Fatal(err)
	}
	for _, tool := range sel.Tools {
		if tool.Permission != "billing:read" {
			t.Fatalf("reader exposed %s", tool.ID)
		}
	}
	if len(sel.Tools) != 4 {
		t.Fatalf("reader exposed %v", sel.Trace.ExposedIDs)
	}
}

// Adversarial: a query that lures routing away from the required domain. The
// wrong decision is a normal outcome, observable in the routing trace.
func TestLureQueryWrongDomainIsObservable(t *testing.T) {
	r := &lexical{}
	req := retrievaltest.Request(retrievaltest.Drafter())
	req.Query = "Customer CUST-001 customer record, customer contact: list the timesheet hours logged on PROJ-7."
	sel, rt, err := mustNew(t, buildIndex(t), r, PrimaryK).SelectRouted(context.Background(), req)
	if err != nil {
		t.Fatal(err)
	}
	required := "billing_list_timesheets"
	if rt.Outcome != OutcomeRouted || !reflect.DeepEqual(rt.ChosenDomains, []string{"customers", "invoices"}) {
		t.Fatalf("routing=%+v", rt)
	}
	for _, id := range sel.Trace.ExposedIDs {
		if id == required {
			t.Fatal("lure fixture no longer misroutes; update the fixture")
		}
	}
	for _, d := range rt.ChosenDomains {
		if d == "timesheets" {
			t.Fatal("wrong-domain decision not visible in trace")
		}
	}
	if len(sel.Tools) != 5 || sel.Trace.ModelCalls != 1 {
		t.Fatalf("exposed %v trace %+v", sel.Trace.ExposedIDs, sel.Trace)
	}
}

func TestRankingWithinChosenDomains(t *testing.T) {
	idx := buildIndex(t)
	req := retrievaltest.Request(retrievaltest.Drafter())
	for _, k := range KGrid {
		sel, rt, err := mustNew(t, idx, &scripted{resp: call("timesheets", "invoices")}, k).SelectRouted(context.Background(), req)
		if err != nil {
			t.Fatal(err)
		}
		if !reflect.DeepEqual(rt.ChosenDomains, []string{"invoices", "timesheets"}) {
			t.Fatalf("chosen %v", rt.ChosenDomains)
		}
		candidates, _, _ := retrieval.Prepare(req)
		var pool []retrieval.Tool
		for _, c := range candidates {
			if c.Domain == "invoices" || c.Domain == "timesheets" {
				pool = append(pool, c)
			}
		}
		v, _ := embed.Dev{}.Embed(context.Background(), []string{req.Query})
		scores, _ := idx.CosineScores(v[0], pool)
		wantTools, wantScores := retrieval.Rank(pool, scores)
		n := min(k, len(wantTools))
		if len(sel.Tools) != n || !reflect.DeepEqual(sel.Scores, wantScores[:n]) {
			t.Fatalf("k=%d scores %v want %v", k, sel.Scores, wantScores[:n])
		}
		for i := range n {
			if sel.Tools[i].ID != wantTools[i].ID {
				t.Fatalf("k=%d order %v", k, sel.Trace.ExposedIDs)
			}
		}
	}
}

func TestUsageCharged(t *testing.T) {
	idx := buildIndex(t)
	r := &scripted{resp: call("invoices")}
	sel, rt, err := mustNew(t, idx, r, PrimaryK).SelectRouted(context.Background(), retrievaltest.Request(retrievaltest.Drafter()))
	if err != nil {
		t.Fatal(err)
	}
	tr := sel.Trace
	if tr.ModelCalls != 1 || tr.PromptTokens != 321 || tr.CompletionTokens != 17 || tr.DurationUS < 4_000_000 ||
		tr.EmbeddingCalls != 1 || tr.IndexSHA256 != idx.SHA256() || tr.EmbedderConfigSHA256 != (embed.Dev{}).Identity().ConfigSHA256 {
		t.Fatalf("trace %+v", tr)
	}
	if rt.ModelCalls != 1 || rt.PromptTokens != 321 || rt.CompletionTokens != 17 || rt.DurationUS != 4_000_000 ||
		rt.CostNanoUSD != 12345 || !rt.CostKnown || rt.RequestSHA256 != r.reqs[0].SHA256() {
		t.Fatalf("routing %+v", rt)
	}
	// Routing over the remaining shared budget fails as budget_exhausted, charged.
	over := retrievaltest.Request(retrievaltest.Drafter())
	over.Budget.ContextTokens = 300
	sel, _, err = mustNew(t, idx, r, PrimaryK).SelectRouted(context.Background(), over)
	if retrieval.FailureCode(err) != "budget_exhausted" || len(sel.Tools) != 0 || sel.Trace.PromptTokens != 321 {
		t.Fatalf("over budget: %v %+v", err, sel.Trace)
	}
	// No turn left: no routing call at all.
	none := retrievaltest.Request(retrievaltest.Drafter())
	none.Budget.ModelTurns = 0
	r = &scripted{resp: call("invoices")}
	if _, err := mustNew(t, idx, r, PrimaryK).Select(context.Background(), none); !errors.Is(err, retrieval.ErrBudget) || r.calls != 0 {
		t.Fatalf("zero turns: %v calls=%d", err, r.calls)
	}
	// No authorized domain: nothing to route, nothing charged.
	r = &scripted{resp: call("invoices")}
	sel, rt, err = mustNew(t, idx, r, PrimaryK).SelectRouted(context.Background(), retrievaltest.Request(retrieval.Principal{ID: "none"}))
	if err != nil || r.calls != 0 || rt.Outcome != OutcomeNoDomains || sel.Trace.ModelCalls != 0 || len(sel.Tools) != 0 {
		t.Fatalf("no domains: %v %+v", err, rt)
	}
}

type failingEmbedder struct{ embed.Dev }

func (failingEmbedder) Embed(context.Context, []string) ([][]float64, error) {
	return nil, embed.ErrEmbed
}

func TestEmbeddingFailure(t *testing.T) {
	s, err := New(Config{Index: buildIndex(t), Embedder: failingEmbedder{}, Router: &scripted{resp: call("invoices")}, K: 5})
	if err != nil {
		t.Fatal(err)
	}
	sel, rt, err := s.SelectRouted(context.Background(), retrievaltest.Request(retrievaltest.Drafter()))
	if !errors.Is(err, ErrQueryEmbedding) || retrieval.FailureCode(err) != "retrieval_unavailable" || len(sel.Tools) != 0 ||
		rt.Outcome != OutcomeEmbeddingFail || sel.Trace.ModelCalls != 1 || sel.Trace.EmbeddingCalls != 1 {
		t.Fatalf("err=%v routing=%+v trace=%+v", err, rt, sel.Trace)
	}
}

func TestDeterminism(t *testing.T) {
	idx := buildIndex(t)
	run := func(req retrieval.Request) (retrieval.Selection, Routing) {
		sel, rt, err := mustNew(t, idx, &lexical{}, PrimaryK).SelectRouted(context.Background(), req)
		if err != nil {
			t.Fatal(err)
		}
		sel.Trace.DurationUS, rt.DurationUS = 0, 0
		return sel, rt
	}
	a, ra := run(retrievaltest.Request(retrievaltest.Drafter()))
	shuffled := retrievaltest.Request(retrievaltest.Drafter())
	rand.New(rand.NewSource(11)).Shuffle(len(shuffled.Catalog.Tools), func(i, j int) {
		shuffled.Catalog.Tools[i], shuffled.Catalog.Tools[j] = shuffled.Catalog.Tools[j], shuffled.Catalog.Tools[i]
	})
	for i := 0; i < 5; i++ {
		req := retrievaltest.Request(retrievaltest.Drafter())
		if i%2 == 1 {
			req = shuffled
		}
		b, rb := run(req)
		if !reflect.DeepEqual(a, b) || !reflect.DeepEqual(ra, rb) {
			t.Fatalf("nondeterministic:\n%+v\n%+v", ra, rb)
		}
	}
	// Domain order in the routing output does not change the selection.
	x, rx, _ := mustNew(t, idx, &scripted{resp: call("invoices", "customers")}, PrimaryK).SelectRouted(context.Background(), retrievaltest.Request(retrievaltest.Drafter()))
	y, ry, _ := mustNew(t, idx, &scripted{resp: call("customers", "invoices")}, PrimaryK).SelectRouted(context.Background(), retrievaltest.Request(retrievaltest.Drafter()))
	if !reflect.DeepEqual(x.Trace.ExposedIDs, y.Trace.ExposedIDs) || !reflect.DeepEqual(rx.ChosenDomains, ry.ChosenDomains) {
		t.Fatal("selection depends on routed domain order")
	}
}

// Protocol v1.1 amendment: a single domain sent as a bare string routes exactly
// like the one-element array form.
func TestSingleStringDomainAmendment(t *testing.T) {
	idx := buildIndex(t)
	for _, args := range []string{`{"domain_ids":"invoices"}`, `{"domain_ids":["invoices"]}`} {
		t.Run(args, func(t *testing.T) {
			r := &scripted{resp: RouteResponse{Calls: []ToolCall{{Name: RoutingTool, Arguments: json.RawMessage(args)}}, Usage: testUsage}}
			_, rt, err := mustNew(t, idx, r, PrimaryK).SelectRouted(context.Background(), retrievaltest.Request(retrievaltest.Drafter()))
			if err != nil || len(rt.ChosenDomains) != 1 || rt.ChosenDomains[0] != "invoices" {
				t.Fatalf("err=%v routing=%+v", err, rt)
			}
		})
	}
}
