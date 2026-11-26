package mcp

import (
	"context"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"testing"

	sdk "github.com/modelcontextprotocol/go-sdk/mcp"
	"mcpbench/internal/agent"
	"mcpbench/internal/catalog/scaled"
	"mcpbench/internal/catalog/served"
	"mcpbench/internal/ollama"
	"mcpbench/internal/retrieval"
	"mcpbench/internal/retrieval/hierarchical"
	"mcpbench/observability"
)

func loadV2(t *testing.T, n int) *served.Catalog {
	t.Helper()
	c, err := served.LoadFamily(served.FamilyV2, n)
	if err != nil {
		t.Fatal(err)
	}
	return c
}

// T049: a family-2 server lists the real tools with the v2 description
// overlay (same schemas), every breadth mock to any authenticated principal
// (run-level workspace:read) and billing near-duplicates by billing grants.
func TestV2ListingOverlayAndWorkspaceGrant(t *testing.T) {
	for _, n := range served.SizesFamily(served.FamilyV2) {
		c := loadV2(t, n)
		for name, acl := range map[string][]string{"billing-drafter": allTools, "billing-reader": readTools} {
			_, s, _ := newFixture(t, &fakeService{acl: acl}, Options{Scaled: c})
			list, err := s.ListTools(context.Background(), &sdk.ListToolsParams{})
			if err != nil {
				t.Fatal(err)
			}
			want := []string{}
			for _, tool := range c.Catalog.Tools {
				switch {
				case tool.Permission == scaled.PermWorkspaceRead, tool.Permission == scaled.PermRead:
					want = append(want, tool.ID)
				case name == "billing-drafter":
					want = append(want, tool.ID)
				}
			}
			got := []string{}
			for _, tool := range list.Tools {
				st, _ := c.Tool(tool.Name)
				if tool.Description != st.Description {
					t.Fatalf("%d %s: %s description differs from the v2 snapshot", n, name, tool.Name)
				}
				if c.Real[tool.Name] && tool.Description != scaled.RealDescriptionsV2[tool.Name] {
					t.Fatalf("real %s not served with the overlay", tool.Name)
				}
				got = append(got, tool.Name)
			}
			sort.Strings(want)
			sort.Strings(got)
			if strings.Join(got, ",") != strings.Join(want, ",") {
				t.Fatalf("%d %s: listed %d, want %d", n, name, len(got), len(want))
			}
		}
	}
	// No ACL, no workspace grant; family 1 never grants it.
	if g := scaledGrants(loadV2(t, 100), nil, nil); len(g) != 0 {
		t.Fatalf("empty ACL grants %v", g)
	}
	for _, g := range scaledGrants(loadServed(t, 100), nil, allTools) {
		if g == scaled.PermWorkspaceRead {
			t.Fatal("family 1 granted workspace:read")
		}
	}
	// The v1 default server still lists contracts/v1 descriptions.
	_, s, _ := newFixture(t, &fakeService{acl: allTools}, Options{Scaled: loadServed(t, 100)})
	list, _ := s.ListTools(context.Background(), &sdk.ListToolsParams{})
	for _, tool := range list.Tools {
		if tool.Description == scaled.RealDescriptionsV2[tool.Name] {
			t.Fatalf("v1 server serves the v2 description of %s", tool.Name)
		}
	}
}

// sessionTools is the agent.Tools seam over the real SDK client session.
type sessionTools struct{ s *sdk.ClientSession }

func (c sessionTools) List(ctx context.Context) ([]agent.Tool, error) {
	r, e := c.s.ListTools(ctx, &sdk.ListToolsParams{})
	if e != nil || r.NextCursor != "" {
		return nil, errors.New("list")
	}
	out := []agent.Tool{}
	for _, t := range r.Tools {
		out = append(out, agent.Tool{Name: t.Name, Description: t.Description, InputSchema: t.InputSchema})
	}
	return out, nil
}

func (c sessionTools) raw(ctx context.Context, name string, args json.RawMessage) (bool, []byte, error) {
	r, e := c.s.CallTool(ctx, &sdk.CallToolParams{Name: name, Arguments: args})
	if e != nil {
		return false, nil, e
	}
	b, e := json.Marshal(r.StructuredContent)
	return r.IsError, b, e
}

func (c sessionTools) Call(ctx context.Context, name string, args json.RawMessage) (agent.ToolResult, error) {
	isErr, b, e := c.raw(ctx, name, args)
	if e != nil || isErr {
		return agent.ToolResult{}, errors.New("call")
	}
	return agent.ToolResult{ToolID: name, Result: b}, nil
}

func (c sessionTools) CallMock(ctx context.Context, name string, args json.RawMessage) (bool, []byte, error) {
	return c.raw(ctx, name, args)
}

// v2Model routes to its domains, then calls the first exposed tool with no
// required input (real tools first when real is set), then answers.
type v2Model struct {
	route    []string
	real     bool
	requests []ollama.Request
	called   string
}

func count(n int) *int { return &n }

func (m *v2Model) Chat(_ context.Context, q ollama.Request) (ollama.Response, error) {
	m.requests = append(m.requests, q)
	r := ollama.Response{Done: true, Message: ollama.Message{Role: "assistant"}, PromptEvalCount: count(300), EvalCount: count(20)}
	switch len(m.requests) {
	case 1:
		args, _ := json.Marshal(map[string]any{"domain_ids": m.route})
		r.Message.ToolCalls = []ollama.ToolCall{{ID: "x", Function: ollama.Function{Name: hierarchical.RoutingTool, Arguments: args}}}
	case 2:
		for _, pass := range []bool{true, false} {
			for _, tl := range q.Tools {
				raw, _ := json.Marshal(tl.Function.Parameters)
				var s struct {
					Required []string `json:"required"`
				}
				json.Unmarshal(raw, &s)
				_, isReal := scaled.RealDescriptionsV2[tl.Function.Name]
				if m.called == "" && len(s.Required) == 0 && (!pass || isReal == m.real) {
					m.called = tl.Function.Name
				}
			}
		}
		r.Message.ToolCalls = []ollama.ToolCall{{ID: "a", Function: ollama.Function{Name: m.called, Arguments: json.RawMessage(`{}`)}}}
	default:
		r.Message.Content = "Finished"
	}
	return r, nil
}

// T049 offline end to end: a scripted-model protocol-v2 hierarchical attempt
// through agent exposure and the real MCP server (tools/list, a breadth mock
// call and a real billing call) over family 2 at size 100. No Docker,
// database, network or model.
func TestV2ScriptedAttemptThroughMCP(t *testing.T) {
	c := loadV2(t, 100)
	f := &fakeService{acl: readTools}
	_, session, _ := newFixture(t, f, Options{Scaled: c})
	idx, emb, err := agent.LoadIndex("../../catalog/scaled-v2/100.dev-index.json")
	if err != nil {
		t.Fatal(err)
	}
	x, err := agent.PinnedExposureProtocol(retrieval.ProtocolV2ID, agent.ExposureHierarchical, idx, emb, nil)
	if err != nil {
		t.Fatal(err)
	}
	raw, err := os.ReadFile("../../contracts/v3/agent-request.example.json")
	if err != nil {
		t.Fatal(err)
	}
	var q agent.AgentRequest
	if err := agent.Decode("AgentRequest", raw, &q); err != nil {
		t.Fatal(err)
	}
	k, ih, cfg := 3, idx.SHA256(), emb.Identity().ConfigSHA256
	q.PrincipalID, q.Strategy, q.CatalogID, q.CatalogHash = "billing-reader", agent.ExposureHierarchical, c.ID, c.SHA256
	q.Retrieval = &agent.RetrievalPin{Exposure: agent.ExposureHierarchical, CatalogSize: 100, K: &k, IndexSHA256: &ih, EmbedderConfigSHA256: &cfg}
	a := agent.AuthInput{SchemaVersion: 1, RunID: q.RunID, AttemptID: q.AttemptID, Mode: "agent", Capability: token, IdempotencyKey: "idem-v2-e2e"}
	attempt := func(tools agent.Tools, m *v2Model) (agent.AgentResult, string) {
		path := filepath.Join(t.TempDir(), "events.jsonl")
		w, err := observability.New(path, observability.Context{RunID: q.RunID, AttemptID: q.AttemptID, Source: "agent"},
			observability.Options{Validate: agent.ValidateEvent, Secrets: []string{a.Capability, a.IdempotencyKey}, SchemaVersion: 3})
		if err != nil {
			t.Fatal(err)
		}
		r, _ := (agent.Runner{Model: m, Tools: tools, Events: w}).RunWith(context.Background(), q, a, x)
		if w.Close() != nil {
			t.Fatal("events")
		}
		ev, _ := os.ReadFile(path)
		return r, string(ev)
	}
	// (a) a breadth-domain route: the model calls a read-only breadth mock.
	breadth := &v2Model{route: []string{"calendar"}}
	r, events := attempt(sessionTools{session}, breadth)
	if r.Status != "completed" || len(breadth.requests) != 3 || breadth.called == "" || f.calls != 0 {
		t.Fatalf("breadth attempt: %+v called %q service calls %d\n%s", r, breadth.called, f.calls, events)
	}
	route := breadth.requests[0]
	if !strings.HasPrefix(route.Messages[0].Content, hierarchical.RoutingSystemPromptV2) || !strings.Contains(route.Messages[0].Content, "\ncalendar: ") {
		t.Fatalf("routing request %q", route.Messages[0].Content)
	}
	for _, want := range []string{`"protocol_id":"mcpbench-retrieval-v2"`, `"scaled_mock:fixed_result"`, `"proposed_tool_name":"` + breadth.called + `"`} {
		if !strings.Contains(events, want) {
			t.Fatalf("events lack %s\n%s", want, events)
		}
	}
	// (b) a billing route: the model sees the v2 overlay and calls a real tool.
	billing := &v2Model{route: []string{"customers"}, real: true}
	r, events = attempt(sessionTools{session}, billing)
	if r.Status != "completed" || f.calls != 1 || scaled.RealDescriptionsV2[billing.called] == "" {
		t.Fatalf("billing attempt: %+v called %q service calls %d\n%s", r, billing.called, f.calls, events)
	}
	for _, tl := range billing.requests[1].Tools {
		if d, real := scaled.RealDescriptionsV2[tl.Function.Name]; real && tl.Function.Description != d {
			t.Fatalf("model saw %s without the v2 overlay", tl.Function.Name)
		}
	}
	if !strings.Contains(events, `"tool.completed"`) || !strings.Contains(events, `"tool_id":"`+billing.called+`"`) {
		t.Fatalf("real call events\n%s", events)
	}
	// The same v2 exposure against a family-1 server is a catalog mismatch
	// before any model call.
	_, s1, _ := newFixture(t, &fakeService{acl: readTools}, Options{Scaled: loadServed(t, 100)})
	m1 := &v2Model{route: []string{"calendar"}}
	if r1, _ := attempt(sessionTools{s1}, m1); r1.Status == "completed" || len(m1.requests) != 0 {
		t.Fatalf("family-1 server accepted: %+v, %d model calls", r1, len(m1.requests))
	}
}
