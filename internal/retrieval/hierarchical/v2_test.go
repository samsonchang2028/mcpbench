package hierarchical

import (
	"context"
	"encoding/json"
	"os"
	"reflect"
	"strings"
	"testing"

	"mcpbench/internal/retrieval"
	"mcpbench/internal/retrieval/embed"
	"mcpbench/internal/retrieval/index"
)

// The v2 domain list equals contracts/retrieval/v2/protocol.json (core plus
// breadth) and the v1 list stays contracts/retrieval/v1's.
func TestProtocolDomainsMatchContracts(t *testing.T) {
	type proto struct {
		ProtocolID string `json:"protocol_id"`
		Hierarchy  struct {
			Core          []Domain `json:"core_domains"`
			Breadth       []Domain `json:"breadth_domains"`
			MaxDomains    int      `json:"max_domains"`
			RoutingPrompt string   `json:"routing_system_prompt"`
		} `json:"hierarchy"`
	}
	for _, c := range []struct {
		file string
		p    Protocol
	}{{"../../../contracts/retrieval/v1/protocol.json", ProtocolV1()}, {"../../../contracts/retrieval/v2/protocol.json", ProtocolV2()}} {
		raw, err := os.ReadFile(c.file)
		if err != nil {
			t.Fatal(err)
		}
		var p proto
		if err := json.Unmarshal(raw, &p); err != nil {
			t.Fatal(err)
		}
		all := append(append([]Domain{}, p.Hierarchy.Core...), p.Hierarchy.Breadth...)
		want := append([]Domain{}, c.p.Domains...)
		sortDomains(all)
		if p.ProtocolID != c.p.ID || p.Hierarchy.MaxDomains != c.p.MaxDomains || p.Hierarchy.RoutingPrompt != c.p.SystemPrompt ||
			!reflect.DeepEqual(all, want) {
			t.Fatalf("%s: protocol differs from Go: %+v", c.file, p)
		}
		if !strings.Contains(c.p.ToolDescription, "1 to "+string(rune('0'+c.p.MaxDomains))) {
			t.Fatalf("tool description %q", c.p.ToolDescription)
		}
	}
	if len(V2Domains()) != 20 || len(BreadthDomains()) != 15 {
		t.Fatal("v2 domain counts")
	}
	if _, ok := ProtocolByID("mcpbench-retrieval-v9"); ok {
		t.Fatal("unknown protocol accepted")
	}
}

func sortDomains(ds []Domain) {
	for i := range ds {
		for j := i + 1; j < len(ds); j++ {
			if ds[j].ID < ds[i].ID {
				ds[i], ds[j] = ds[j], ds[i]
			}
		}
	}
}

// v1 requests are unchanged: BuildRouteRequest equals the v1 protocol form.
func TestV1RouteRequestUnchanged(t *testing.T) {
	a := BuildRouteRequest("q", CoreDomains(), 64)
	b := BuildRouteRequestFor(ProtocolV1(), "q", CoreDomains(), 64)
	if a.SHA256() != b.SHA256() || !strings.HasPrefix(a.System, RoutingSystemPrompt) {
		t.Fatal("v1 route request changed")
	}
	v2 := BuildRouteRequestFor(ProtocolV2(), "q", CoreDomains(), 64)
	if !strings.HasPrefix(v2.System, RoutingSystemPromptV2) || !strings.Contains(string(v2.Tool.InputSchema), `"maxItems":3`) {
		t.Fatalf("v2 route request: %s %s", v2.System, v2.Tool.InputSchema)
	}
}

func loadV2Dev(t *testing.T, size string) (*index.Index, retrieval.Catalog) {
	t.Helper()
	raw, err := os.ReadFile("../../../catalog/scaled-v2/" + size + ".snapshot.json")
	if err != nil {
		t.Fatal(err)
	}
	_, c, err := index.ParseSnapshot(raw, index.Limits{})
	if err != nil {
		t.Fatal(err)
	}
	idx, err := index.Load("../../../catalog/scaled-v2/"+size+".dev-index.json", c.Hash, embed.Dev{}.Identity())
	if err != nil {
		t.Fatal(err)
	}
	return idx, c
}

// Under protocol v2 a breadth catalog routes up to three of its twenty domains;
// v1 rejects the third domain and cannot describe breadth domains at all.
func TestV2RoutesThreeOfTwentyDomains(t *testing.T) {
	idx, c := loadV2Dev(t, "1000")
	grants := []string{"billing:read", "billing:draft", "workspace:read"}
	req := retrieval.Request{Query: "Create a draft invoice for the customer for two hours of consulting.", Catalog: c,
		Principal: retrieval.Principal{ID: "billing-drafter", Grants: grants},
		Budget:    retrieval.Budget{ModelTurns: 8, ContextTokens: 8192, OutputTokens: 1024}, Protocol: retrieval.ProtocolV2ID}
	r := &scripted{resp: call("customers", "invoices", "items")}
	s, err := New(Config{Index: idx, Embedder: embed.Dev{}, Router: r, K: 10, Protocol: retrieval.ProtocolV2ID})
	if err != nil {
		t.Fatal(err)
	}
	sel, rt, err := s.SelectRouted(context.Background(), req)
	if err != nil || rt.Outcome != OutcomeRouted || len(rt.OfferedDomains) != 20 || len(rt.ChosenDomains) != 3 ||
		sel.Trace.ProtocolID != retrieval.ProtocolV2ID || len(sel.Tools) != 10 {
		t.Fatalf("v2 select: %v %+v %+v", err, rt, sel.Trace)
	}
	for _, tl := range sel.Tools {
		if tl.Domain != "customers" && tl.Domain != "invoices" && tl.Domain != "items" {
			t.Fatalf("exposed %s outside chosen domains", tl.ID)
		}
	}
	sys := r.reqs[0].System
	if !strings.HasPrefix(sys, RoutingSystemPromptV2) || !strings.Contains(sys, "\ncalendar: ") || !strings.Contains(sys, "\nsupport_tickets: ") {
		t.Fatalf("routing system prompt: %q", sys)
	}
	// Four domains are too many under v2.
	r4 := &scripted{resp: call("calendar", "customers", "invoices", "items")}
	s4, _ := New(Config{Index: idx, Embedder: embed.Dev{}, Router: r4, K: 10, Protocol: retrieval.ProtocolV2ID})
	if _, rt, err := s4.SelectRouted(context.Background(), req); err == nil || rt.Detail != ReasonTooMany {
		t.Fatalf("four domains: %v %+v", err, rt)
	}
	// A v2 request on a v1 selector (and vice versa) is rejected before routing.
	v1, _ := New(Config{Index: idx, Embedder: embed.Dev{}, Router: r, K: 10})
	before := r.calls
	if _, err := v1.Select(context.Background(), req); err == nil || r.calls != before {
		t.Fatalf("v2 request on v1 selector: %v", err)
	}
	req.Protocol = ""
	if _, err := s.Select(context.Background(), req); err == nil || r.calls != before {
		t.Fatalf("v1 request on v2 selector: %v", err)
	}
	// v1 cannot describe breadth domains: no routing call is made.
	if _, err := v1.Select(context.Background(), req); err == nil || r.calls != before {
		t.Fatalf("v1 over breadth catalog: %v", err)
	}
	// Without workspace:read, only the five billing domains are offered.
	req.Protocol = retrieval.ProtocolV2ID
	req.Principal.Grants = []string{"billing:read", "billing:draft"}
	_, rt, err = s.SelectRouted(context.Background(), req)
	if err != nil || len(rt.OfferedDomains) != 5 {
		t.Fatalf("billing-only grants: %v %+v", err, rt)
	}
}

func TestUnknownRequestProtocolRejected(t *testing.T) {
	idx, c := loadV2Dev(t, "10")
	r := &scripted{resp: call("invoices")}
	s, _ := New(Config{Index: idx, Embedder: embed.Dev{}, Router: r, K: 5})
	_, err := s.Select(context.Background(), retrieval.Request{Query: "q", Catalog: c, Protocol: "mcpbench-retrieval-v9",
		Principal: retrieval.Principal{ID: "p", Grants: []string{"billing:read"}}, Budget: retrieval.Budget{ModelTurns: 1, ContextTokens: 1, OutputTokens: 1}})
	if err == nil || r.calls != 0 {
		t.Fatalf("unknown protocol: %v", err)
	}
	if _, err := New(Config{Index: idx, Embedder: embed.Dev{}, Router: r, K: 5, Protocol: "x"}); err == nil {
		t.Fatal("unknown selector protocol accepted")
	}
}
