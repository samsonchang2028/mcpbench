package mcp

import (
	"bytes"
	"context"
	"encoding/json"
	"os"
	"path/filepath"
	"testing"

	sdk "github.com/modelcontextprotocol/go-sdk/mcp"
	"mcpbench/internal/billing"
	"mcpbench/observability"
)

var allTools = []string{billing.ListCustomers, billing.ListItems, billing.CreateDraft, billing.GetCustomer, billing.ListProjects, billing.GetProject, billing.ListTimesheets, billing.GetTimesheet, billing.ListInvoices, billing.GetInvoice}

type readCase struct {
	tool, output, args, invalid string
	value                       any
}

func readCases() []readCase {
	cursor := "UFJKLTdGM0EAAAAAAAAAAAAAAAAAAAAA"
	invoice := billing.Invoice{ID: "INV-A", CustomerID: "CUST-001", InvoiceDate: "2026-11-07", DueDate: "2026-11-21", Currency: "USD", Status: "draft", Subtotal: 25000, Total: 25000, CreatedAt: "2026-11-07T00:00:00Z"}
	project := billing.Project{ID: "PRJ-7F3A", CustomerID: "CUST-001", Name: "Lantern Launch", Active: true}
	sheet := billing.Timesheet{ID: "TS-8B4D", ProjectID: "PRJ-7F3A", ItemID: "SVC-CONSULT", WorkDate: "2026-11-06", Minutes: 120, Billable: true}
	return []readCase{
		{billing.GetCustomer, "GetCustomerOutput", `{"customer_id":"CUST-001"}`, `{"customer_id":"cust-001"}`, billing.GetCustomerOutput{Customer: billing.Customer{ID: "CUST-001", Name: "Juniper Lantern Studio", Active: true}}},
		{billing.ListProjects, "ListProjectOutput", `{"customer_id":"CUST-001","limit":1}`, `{"limit":101}`, billing.ProjectListOutput{Projects: []billing.Project{project}, NextCursor: &cursor}},
		{billing.GetProject, "GetProjectOutput", `{"project_id":"PRJ-7F3A"}`, `{"project_id":"PRJ-7F3A","extra":1}`, billing.GetProjectOutput{Project: project}},
		{billing.ListTimesheets, "ListTimesheetOutput", `{"project_id":"PRJ-7F3A","date_from":"2026-11-06","date_to":"2026-11-06"}`, `{"date_from":"2026-11-07","date_to":"2026-11-06"}`, billing.TimesheetListOutput{Timesheets: []billing.Timesheet{sheet}}},
		{billing.GetTimesheet, "GetTimesheetOutput", `{"timesheet_id":"TS-8B4D"}`, `{}`, billing.GetTimesheetOutput{Timesheet: sheet}},
		{billing.ListInvoices, "ListInvoiceOutput", `{"status":"draft","cursor":null}`, `{"status":"sent"}`, billing.InvoiceListOutput{Invoices: []billing.Invoice{invoice}}},
		{billing.GetInvoice, "GetInvoiceOutput", `{"invoice_id":"INV-A"}`, `{"invoice_id":"INV-A","total_cents":1}`, billing.DraftOutput{Invoice: invoice, Lines: []billing.InvoiceLine{{ID: "LINE-A", InvoiceID: "INV-A", ItemID: "SVC-CONSULT", Quantity: 2, Price: 12500, Total: 25000, Number: 1}}}},
	}
}

func toolError(t *testing.T, r *sdk.CallToolResult, err error) string {
	t.Helper()
	if err != nil || r == nil || !r.IsError {
		t.Fatalf("expected tool error: %v %#v", err, r)
	}
	b, _ := json.Marshal(r.StructuredContent)
	var e billing.Error
	json.Unmarshal(b, &e)
	if validate("ToolError", b) != nil || e.Retryable {
		t.Fatalf("bad tool error %s", b)
	}
	return e.Code
}

func TestTenToolDiscoverySchemas(t *testing.T) {
	f := &fakeService{acl: allTools}
	_, s, _ := newFixture(t, f, Options{})
	list, err := s.ListTools(context.Background(), &sdk.ListToolsParams{})
	if err != nil || len(list.Tools) != 10 {
		t.Fatalf("catalog %v %d", err, len(list.Tools))
	}
	var catalog struct{ Tools []catalogEntry }
	json.Unmarshal(catalogBytes, &catalog)
	byName := map[string]catalogEntry{}
	for _, e := range catalog.Tools {
		byName[e.Name] = e
	}
	for _, tool := range list.Tools {
		entry, ok := byName[tool.Name]
		if !ok || tool.Description != entry.Description {
			t.Fatal("unregistered tool", tool.Name)
		}
		in, _ := resolved(entry.InputRef)
		raw, _ := json.Marshal(tool.InputSchema)
		var actual map[string]any
		json.Unmarshal(raw, &actual)
		if !jsonEqual(actual, in) || bytes.Contains(raw, []byte(`"$ref"`)) {
			t.Fatal("input schema mismatch", tool.Name)
		}
		out, _ := resolved(entry.OutputRef)
		raw, _ = json.Marshal(tool.OutputSchema)
		json.Unmarshal(raw, &actual)
		if !jsonEqual(actual, out) || bytes.Contains(raw, []byte(`"$ref"`)) {
			t.Fatal("output schema mismatch", tool.Name)
		}
	}
	// A reader ACL lists exactly its nine reads.
	f.mu.Lock()
	f.acl = []string{billing.ListCustomers, billing.ListItems, billing.GetCustomer, billing.ListProjects, billing.GetProject, billing.ListTimesheets, billing.GetTimesheet, billing.ListInvoices, billing.GetInvoice}
	f.mu.Unlock()
	list, err = s.ListTools(context.Background(), &sdk.ListToolsParams{})
	if err != nil || len(list.Tools) != 9 {
		t.Fatal("reader catalog", err)
	}
	for _, tool := range list.Tools {
		if tool.Name == billing.CreateDraft {
			t.Fatal("reader sees create")
		}
	}
}

func jsonEqual(a, b any) bool {
	x, _ := json.Marshal(a)
	y, _ := json.Marshal(b)
	return bytes.Equal(x, y)
}

func TestReadToolsSuccessInvalidDenied(t *testing.T) {
	for _, tc := range readCases() {
		t.Run(tc.tool, func(t *testing.T) {
			f := &fakeService{acl: []string{tc.tool}, value: tc.value}
			_, s, _ := newFixture(t, f, Options{})
			r, err := s.CallTool(context.Background(), &sdk.CallToolParams{Name: tc.tool, Arguments: json.RawMessage(tc.args)})
			if err != nil || r.IsError {
				t.Fatalf("success %v %#v", err, r)
			}
			b, _ := json.Marshal(r.StructuredContent)
			if validate(tc.output, b) != nil {
				t.Fatalf("output schema %s", b)
			}
			f.mu.Lock()
			calls := f.calls
			f.mu.Unlock()
			r, err = s.CallTool(context.Background(), &sdk.CallToolParams{Name: tc.tool, Arguments: json.RawMessage(tc.invalid)})
			if code := toolError(t, r, err); code != "invalid_arguments" {
				t.Fatal(code)
			}
			f.mu.Lock()
			if f.calls != calls {
				t.Fatal("invalid arguments reached service")
			}
			// Server-side ACL: the tool is removed from the trusted mapping.
			f.acl = []string{billing.ListCustomers}
			f.mu.Unlock()
			r, err = s.CallTool(context.Background(), &sdk.CallToolParams{Name: tc.tool, Arguments: json.RawMessage(tc.args)})
			if code := toolError(t, r, err); code != "authorization_denied" {
				t.Fatal(code)
			}
			l, err := s.ListTools(context.Background(), &sdk.ListToolsParams{})
			if err != nil || len(l.Tools) != 1 || l.Tools[0].Name != billing.ListCustomers {
				t.Fatal("denied tool listed")
			}
			// Service domain errors pass through as bounded ToolErrors.
			f.mu.Lock()
			f.acl, f.err = []string{tc.tool}, billing.Fail("not_found")
			f.mu.Unlock()
			r, err = s.CallTool(context.Background(), &sdk.CallToolParams{Name: tc.tool, Arguments: json.RawMessage(tc.args)})
			if code := toolError(t, r, err); code != "not_found" {
				t.Fatal(code)
			}
			// Outputs that violate the frozen schema never reach the model.
			f.mu.Lock()
			f.err, f.value = nil, map[string]any{"wrong": "shape"}
			f.mu.Unlock()
			r, err = s.CallTool(context.Background(), &sdk.CallToolParams{Name: tc.tool, Arguments: json.RawMessage(tc.args)})
			if code := toolError(t, r, err); code != "tool_error" {
				t.Fatal(code)
			}
		})
	}
}

// Read-tool events pass the Go validator and the frozen Python validator.
func TestReadToolWriterEventsParity(t *testing.T) {
	path := filepath.Join(t.TempDir(), "events.jsonl")
	writer, e := observability.New(path, observability.Context{RunID: "run-test", AttemptID: "attempt-test", Source: "mcp"}, observability.Options{Validate: ValidateEvent, Secrets: []string{token}})
	if e != nil {
		t.Fatal(e)
	}
	cases := readCases()
	f := &fakeService{acl: allTools}
	_, s, _ := newFixture(t, f, Options{Events: func(run, attempt string) (*observability.Writer, string, error) { return writer, "execution", nil }})
	for _, tc := range cases {
		f.mu.Lock()
		f.value, f.err = tc.value, nil
		f.mu.Unlock()
		if r, e := s.CallTool(context.Background(), &sdk.CallToolParams{Name: tc.tool, Arguments: json.RawMessage(tc.args)}); e != nil || r.IsError {
			t.Fatal(tc.tool, e, r)
		}
		f.mu.Lock()
		f.err = billing.Fail("not_found")
		f.mu.Unlock()
		if r, e := s.CallTool(context.Background(), &sdk.CallToolParams{Name: tc.tool, Arguments: json.RawMessage(tc.args)}); e != nil || !r.IsError {
			t.Fatal(tc.tool, e, r)
		}
	}
	if e = writer.Close(); e != nil || !writer.Summary().ArtifactComplete {
		t.Fatal(e, writer.Summary())
	}
	b, e := os.ReadFile(path)
	if e != nil {
		t.Fatal(e)
	}
	if n := len(bytes.Split(bytes.TrimSpace(b), []byte("\n"))); n != 4*len(cases) {
		t.Fatalf("events %d", n)
	}
	parityTrace(t, b)
}
