package integration_test

import (
	"context"
	"encoding/json"
	"sort"
	"testing"
	"time"

	sdk "github.com/modelcontextprotocol/go-sdk/mcp"
)

// T024 live validation: every one of the ten catalog tools executes a real
// seeded query (or the real draft write) through the admitted gateway for an
// owned, activated ten-tool drafter run. Skipped unless MCPBENCH_INTEGRATION_LIVE.
var tenTools = []string{"billing_create_draft_invoice", "billing_get_customer", "billing_get_invoice", "billing_get_project",
	"billing_get_timesheet", "billing_list_customers", "billing_list_invoices", "billing_list_items",
	"billing_list_projects", "billing_list_timesheets"}

func liveCall(t *testing.T, s *sdk.ClientSession, name, arguments string) map[string]any {
	t.Helper()
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	r, err := s.CallTool(ctx, &sdk.CallToolParams{Name: name, Arguments: json.RawMessage(arguments)})
	if err != nil || r.IsError {
		t.Fatalf("%s failed", name)
	}
	raw, err := json.Marshal(r.StructuredContent)
	var out map[string]any
	if err != nil || json.Unmarshal(raw, &out) != nil || len(out) == 0 {
		t.Fatalf("%s returned no structured result", name)
	}
	return out
}

func firstRow(t *testing.T, out map[string]any, list, field string) string {
	t.Helper()
	rows, _ := out[list].([]any)
	if len(rows) == 0 {
		t.Fatalf("%s: seeded rows missing", list)
	}
	row, _ := rows[0].(map[string]any)
	id, _ := row[field].(string)
	if id == "" {
		t.Fatalf("%s: %s missing", list, field)
	}
	return id
}

func TestLiveAllTenToolsExecuteSeededQueries(t *testing.T) {
	s, _ := connect(t, false)
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	listed, err := s.ListTools(ctx, &sdk.ListToolsParams{})
	cancel()
	if err != nil || listed.NextCursor != "" {
		t.Fatal("catalog incomplete")
	}
	names := []string{}
	for _, tool := range listed.Tools {
		names = append(names, tool.Name)
	}
	sort.Strings(names)
	if len(names) != 10 {
		t.Fatalf("listed %d tools, want 10", len(names))
	}
	for i := range names {
		if names[i] != tenTools[i] {
			t.Fatalf("unexpected catalog %v", names)
		}
	}
	executed := map[string]bool{}
	run := func(name, arguments string) map[string]any {
		executed[name] = true
		return liveCall(t, s, name, arguments)
	}

	customers := run("billing_list_customers", `{}`)
	run("billing_list_items", `{}`)
	projects := run("billing_list_projects", `{}`)
	timesheets := run("billing_list_timesheets", `{}`)
	run("billing_list_invoices", `{}`)
	customer := firstRow(t, customers, "customers", "customer_id")
	run("billing_get_customer", `{"customer_id":"`+customer+`"}`)
	run("billing_get_project", `{"project_id":"`+firstRow(t, projects, "projects", "project_id")+`"}`)
	run("billing_get_timesheet", `{"timesheet_id":"`+firstRow(t, timesheets, "timesheets", "timesheet_id")+`"}`)
	draft, err := call(context.Background(), s)
	executed["billing_create_draft_invoice"] = true
	if err != nil || draft.Invoice.ID == "" || draft.Invoice.Total != 25000 {
		t.Fatal("server-computed draft mismatch")
	}
	got := run("billing_get_invoice", `{"invoice_id":"`+draft.Invoice.ID+`"}`)
	if inv, _ := got["invoice"].(map[string]any); inv == nil || inv["invoice_id"] != draft.Invoice.ID {
		t.Fatal("get_invoice did not return the created draft")
	}
	if len(executed) != 10 {
		t.Fatalf("executed %d distinct tools, want 10", len(executed))
	}
	// Invalid arguments reject at the server without a write.
	ctx, cancel = context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	if r, err := s.CallTool(ctx, &sdk.CallToolParams{Name: "billing_get_customer", Arguments: json.RawMessage(`{"customer_id":"not valid"}`)}); err == nil && (r == nil || !r.IsError) {
		t.Fatal("invalid customer_id accepted")
	}
}
