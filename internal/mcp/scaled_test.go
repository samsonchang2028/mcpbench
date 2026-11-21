package mcp

import (
	"bytes"
	"context"
	"encoding/json"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"testing"

	sdk "github.com/modelcontextprotocol/go-sdk/mcp"
	"mcpbench/internal/billing"
	"mcpbench/internal/catalog/served"
	"mcpbench/internal/retrieval/index"
	"mcpbench/observability"
)

var readTools = func() []string {
	out := []string{}
	for _, n := range allTools {
		if n != billing.CreateDraft {
			out = append(out, n)
		}
	}
	return out
}()

func loadServed(t *testing.T, n int) *served.Catalog {
	t.Helper()
	c, err := served.Load(n)
	if err != nil {
		t.Fatal(err)
	}
	return c
}

// firstMock returns the first distractor (by ID) with permission and mode.
func firstMock(t *testing.T, c *served.Catalog, permission, mode string) (string, string) {
	t.Helper()
	_, _, k, _ := served.Files(c.Size)
	var f struct {
		Tools []struct{ ID, Mode, Permission string }
	}
	if json.Unmarshal(k, &f) != nil {
		t.Fatal("mocks")
	}
	for _, s := range f.Tools {
		if s.Permission == permission && s.Mode == mode {
			tool, _ := c.Tool(s.ID)
			return s.ID, string(tool.InputSchema)
		}
	}
	t.Fatalf("no %s %s mock", permission, mode)
	return "", ""
}

func TestScaledListingIsExactlyPermittedSnapshotTools(t *testing.T) {
	for _, n := range served.Sizes() {
		c := loadServed(t, n)
		for name, acl := range map[string][]string{"billing-drafter": allTools, "billing-reader": readTools} {
			f := &fakeService{acl: acl}
			_, s, _ := newFixture(t, f, Options{Scaled: c})
			list, err := s.ListTools(context.Background(), &sdk.ListToolsParams{})
			if err != nil || list.NextCursor != "" {
				t.Fatalf("%d %s: %v", n, name, err)
			}
			want := []string{}
			for _, tool := range c.Catalog.Tools {
				if tool.Permission == "billing:read" || name == "billing-drafter" {
					want = append(want, tool.ID)
				}
			}
			got := []string{}
			for _, tool := range list.Tools {
				st, ok := c.Tool(tool.Name)
				raw, _ := json.Marshal(tool.InputSchema)
				canon, e := index.Canonical(raw)
				if !ok || e != nil || st.Description != tool.Description || !bytes.Equal(canon, st.InputSchema) {
					t.Fatalf("%d %s: %s differs from the snapshot", n, name, tool.Name)
				}
				got = append(got, tool.Name)
			}
			sort.Strings(want)
			sort.Strings(got)
			if strings.Join(got, ",") != strings.Join(want, ",") {
				t.Fatalf("%d %s: listed %d tools, want %d", n, name, len(got), len(want))
			}
		}
	}
}

func TestDefaultServesOnlyTheTenTools(t *testing.T) {
	f := &fakeService{acl: allTools}
	_, s, _ := newFixture(t, f, Options{})
	list, err := s.ListTools(context.Background(), &sdk.ListToolsParams{})
	if err != nil || len(list.Tools) != 10 {
		t.Fatalf("%v %d", err, len(list.Tools))
	}
	c := loadServed(t, 100)
	id, _ := firstMock(t, c, "billing:read", "fixed_result")
	if _, err := s.CallTool(context.Background(), &sdk.CallToolParams{Name: id, Arguments: json.RawMessage(`{}`)}); err == nil {
		t.Fatal("distractor callable without scaled selection")
	}
}

func mockCode(t *testing.T, r *sdk.CallToolResult) string {
	t.Helper()
	raw, _ := json.Marshal(r.StructuredContent)
	var e struct{ Code string }
	json.Unmarshal(raw, &e)
	return e.Code
}

func TestUngrantedDistractorDeniedAtServer(t *testing.T) {
	c := loadServed(t, 100)
	draft, _ := firstMock(t, c, "billing:draft", "mock_error")
	read, _ := firstMock(t, c, "billing:read", "fixed_result")
	for name, tc := range map[string]struct {
		acl  []string
		tool string
	}{
		"reader calls draft distractor":          {readTools, draft},
		"partial read ACL calls read distractor": {[]string{billing.ListCustomers, billing.ListItems}, read},
		"draft-only ACL calls read distractor":   {[]string{billing.CreateDraft}, read},
		"empty ACL calls read distractor":        {nil, read},
	} {
		f := &fakeService{acl: tc.acl}
		_, s, _ := newFixture(t, f, Options{Scaled: c})
		list, _ := s.ListTools(context.Background(), &sdk.ListToolsParams{})
		for _, tool := range list.Tools {
			if tool.Name == tc.tool {
				t.Fatalf("%s: ungranted distractor listed", name)
			}
		}
		r, err := s.CallTool(context.Background(), &sdk.CallToolParams{Name: tc.tool, Arguments: json.RawMessage(`{"query":"x"}`)})
		if err != nil || !r.IsError || mockCode(t, r) != "authorization_denied" {
			t.Fatalf("%s: %v %+v", name, err, r)
		}
		if f.calls != 0 {
			t.Fatalf("%s: mock reached the billing service", name)
		}
	}
}

func TestMocksAreDeterministicReadOnlyAndRecorded(t *testing.T) {
	c := loadServed(t, 1000)
	path := filepath.Join(t.TempDir(), "events.jsonl")
	writer, e := observability.New(path, observability.Context{RunID: "run-test", AttemptID: "attempt-test", Source: "mcp"}, observability.Options{Validate: ValidateEvent, Secrets: []string{token}})
	if e != nil {
		t.Fatal(e)
	}
	f := &fakeService{acl: allTools}
	_, s, _ := newFixture(t, f, Options{Scaled: c, Events: func(run, attempt string) (*observability.Writer, string, error) { return writer, "execution", nil }})
	fixed, _ := firstMock(t, c, "billing:read", "fixed_result")
	errMock, _ := firstMock(t, c, "billing:read", "mock_error")
	draft, _ := firstMock(t, c, "billing:draft", "mock_error")
	args := func(id string) json.RawMessage {
		tool, _ := c.Tool(id)
		var schema struct {
			Required []string
		}
		json.Unmarshal(tool.InputSchema, &schema)
		m := map[string]any{}
		for _, p := range schema.Required {
			switch p {
			case "query":
				m[p] = "acme"
			case "format":
				m[p] = "csv"
			default:
				m[p] = "CUST-001"
			}
		}
		b, _ := json.Marshal(m)
		return b
	}
	var first []byte
	for i := 0; i < 3; i++ {
		r, err := s.CallTool(context.Background(), &sdk.CallToolParams{Name: fixed, Arguments: args(fixed)})
		if err != nil || r.IsError {
			t.Fatalf("fixed mock: %v %+v", err, r)
		}
		raw, _ := json.Marshal(r.StructuredContent)
		if first == nil {
			first = raw
		} else if !bytes.Equal(first, raw) {
			t.Fatal("mock result not deterministic")
		}
	}
	for id, want := range map[string]string{errMock: "mock_tool", draft: "mock_tool"} {
		r, err := s.CallTool(context.Background(), &sdk.CallToolParams{Name: id, Arguments: args(id)})
		if err != nil || !r.IsError || mockCode(t, r) != want {
			t.Fatalf("%s: %v %+v", id, err, r)
		}
	}
	r, err := s.CallTool(context.Background(), &sdk.CallToolParams{Name: fixed, Arguments: json.RawMessage(`{"unexpected":1}`)})
	if err != nil || !r.IsError || mockCode(t, r) != "invalid_arguments" {
		t.Fatalf("invalid args: %v %+v", err, r)
	}
	f.mu.Lock()
	calls := f.calls
	f.mu.Unlock()
	if calls != 0 {
		t.Fatal("a mock reached the billing service (database path)")
	}
	if e = writer.Close(); e != nil || !writer.Summary().ArtifactComplete {
		t.Fatal(e)
	}
	b, _ := os.ReadFile(path)
	lines := bytes.Split(bytes.TrimSpace(b), []byte("\n"))
	if len(lines) != 6 {
		t.Fatalf("events %s", b)
	}
	reasons := map[string]int{}
	for _, line := range lines {
		var ev struct {
			EventType string `json:"event_type"`
			CallID    string `json:"call_id"`
			Data      struct {
				Failure  map[string]any `json:"failure"`
				Proposed string         `json:"proposed_tool_name"`
			} `json:"data"`
		}
		json.Unmarshal(line, &ev)
		if ev.EventType != "failure" || ev.Data.Failure["call_id"] != ev.CallID || !strings.HasPrefix(ev.CallID, "mcp-") || ev.Data.Proposed == "" {
			t.Fatalf("mock event %s", line)
		}
		reasons[ev.Data.Failure["reason"].(string)+"/"+ev.Data.Failure["code"].(string)]++
	}
	if reasons["scaled_mock:fixed_result/unknown_tool"] != 3 || reasons["scaled_mock:mock_tool/unknown_tool"] != 2 || reasons["scaled_mock:invalid_arguments/invalid_arguments"] != 1 {
		t.Fatalf("reasons %v", reasons)
	}
	parityTrace(t, b)
}

func TestOnlyMockFailureRecordsAreAdmitted(t *testing.T) {
	base := func() map[string]any {
		return map[string]any{"schema_version": 2, "run_id": "run-test", "attempt_id": "attempt-test", "event_id": "e-1", "source": "mcp",
			"sequence": 1, "timestamp": "2026-11-21T00:00:00Z", "event_type": "failure", "phase": "execution", "status": "error",
			"elapsed_ms": 0, "call_id": "mcp-1", "stream_id": "00000000-0000-4000-8000-000000000000",
			"data": map[string]any{"failure": mockEventFailure("execution", "mcp-1", "fixed_result"), "proposed_tool_name": "acct_x"}}
	}
	if e := ValidateEvent(base()); e != nil {
		t.Fatal(e)
	}
	for name, edit := range map[string]func(map[string]any){
		"other reason": func(e map[string]any) {
			e["data"].(map[string]any)["failure"].(map[string]any)["reason"] = "tool_error"
		},
		"unknown outcome": func(e map[string]any) {
			e["data"].(map[string]any)["failure"].(map[string]any)["reason"] = MockReasonPrefix + "ok"
		},
		"code mismatch": func(e map[string]any) { e["data"].(map[string]any)["failure"].(map[string]any)["code"] = "tool_error" },
		"call mismatch": func(e map[string]any) { e["call_id"] = "mcp-2" },
		"no tool name":  func(e map[string]any) { delete(e["data"].(map[string]any), "proposed_tool_name") },
		"agent phase":   func(e map[string]any) { e["phase"] = "agent" },
		"denial recovered": func(e map[string]any) {
			e["data"].(map[string]any)["failure"] = mockEventFailure("execution", "mcp-1", "authorization_denied")
			e["data"].(map[string]any)["failure"].(map[string]any)["disposition"] = "recovered"
		},
		"extra data": func(e map[string]any) { e["data"].(map[string]any)["name_truncated"] = false },
	} {
		e := base()
		edit(e)
		if ValidateEvent(e) == nil {
			t.Fatalf("%s admitted", name)
		}
	}
}

func TestScaledRealSubsetMismatchFailsClosed(t *testing.T) {
	c := loadServed(t, 100)
	tampered := *c
	tampered.Catalog.Tools = append(tampered.Catalog.Tools[:0:0], c.Catalog.Tools...)
	for i, tool := range tampered.Catalog.Tools {
		if tool.ID == billing.ListCustomers {
			tampered.Catalog.Tools[i].Description = "List every fictional customer."
		}
	}
	f := &fakeService{acl: allTools}
	if _, err := New(Options{Service: f, Ready: func(context.Context) error { return nil }, Scaled: &tampered}); err == nil {
		t.Fatal("real tool description drift accepted")
	}
	tampered.Catalog.Tools = append(tampered.Catalog.Tools[:0:0], c.Catalog.Tools...)
	for i, tool := range tampered.Catalog.Tools {
		if tool.ID == billing.GetCustomer {
			tampered.Catalog.Tools[i].InputSchema = []byte(`{"type":"object"}`)
		}
	}
	if _, err := New(Options{Service: f, Ready: func(context.Context) error { return nil }, Scaled: &tampered}); err == nil {
		t.Fatal("real tool schema drift accepted")
	}
}
