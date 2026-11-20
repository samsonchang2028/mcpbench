package billing

import (
	"context"
	"encoding/base64"
	"encoding/json"
	"fmt"
	"sort"
	"strings"
	"testing"
)

// seeded is an in-memory read repository mirroring the store contract: exact
// lookups return nil when absent, list reads filter, confirm the cursor ID in
// the same filtered set, continue by keyset and return one lookahead row.
type seeded struct {
	customers  []Customer
	projects   []Project
	timesheets []Timesheet
	invoices   []DraftOutput
	queries    []any
}

func canonicalSeed() seeded {
	return seeded{
		customers:  []Customer{{"CUST-001", "Juniper Lantern Studio", true}, {"CUST-002", "Juniper Lantern Workshop", true}, {"CUST-OLD", "Retired Lantern", false}},
		projects:   []Project{{"PRJ-7F3A", "CUST-001", "Lantern Launch", true}, {"PRJ-9C2E", "CUST-002", "Lantern Refresh", true}, {"PRJ-0OLD", "CUST-001", "Closed", false}},
		timesheets: []Timesheet{{"TS-8B4D", "PRJ-7F3A", "SVC-CONSULT", "2026-11-06", 120, true}, {"TS-2E9A", "PRJ-9C2E", "SVC-ADVISORY", "2026-11-06", 180, true}, {"TS-0NB1", "PRJ-7F3A", "SVC-CONSULT", "2026-11-09", 30, false}},
		invoices: []DraftOutput{
			{Invoice{"INV-A", "CUST-001", "2026-11-07", "2026-11-21", "USD", "draft", 25000, 0, 25000, "2026-11-07T00:00:00Z"}, []InvoiceLine{{"LINE-A", "INV-A", "SVC-CONSULT", 2, 12500, 25000, 1}}},
			{Invoice{"INV-B", "CUST-002", "2026-11-08", "2026-11-22", "USD", "draft", 17500, 0, 17500, "2026-11-08T00:00:00Z"}, []InvoiceLine{{"LINE-B", "INV-B", "SVC-ADVISORY", 1, 17500, 17500, 1}}},
		},
	}
}

func (m *seeded) Customer(_ context.Context, id string) (*Customer, error) {
	for _, v := range m.customers {
		if v.ID == id {
			return &v, nil
		}
	}
	return nil, nil
}
func (m *seeded) Project(_ context.Context, id string) (*Project, error) {
	for _, v := range m.projects {
		if v.ID == id {
			return &v, nil
		}
	}
	return nil, nil
}
func (m *seeded) Timesheet(_ context.Context, id string) (*Timesheet, error) {
	for _, v := range m.timesheets {
		if v.ID == id {
			return &v, nil
		}
	}
	return nil, nil
}
func (m *seeded) Invoice(_ context.Context, id string) (*DraftOutput, error) {
	for _, v := range m.invoices {
		if v.Invoice.ID == id {
			return &v, nil
		}
	}
	return nil, nil
}
func keyset[T any](rows []T, id func(T) string, keep func(T) bool, after string, limit int) ([]T, error) {
	matched := []T{}
	for _, r := range rows {
		if keep(r) {
			matched = append(matched, r)
		}
	}
	sort.Slice(matched, func(i, j int) bool { return id(matched[i]) < id(matched[j]) })
	if after != "" {
		found := false
		for _, r := range matched {
			found = found || id(r) == after
		}
		if !found {
			return nil, Fail("invalid_arguments")
		}
	}
	out := []T{}
	for _, r := range matched {
		if id(r) > after && len(out) < limit+1 {
			out = append(out, r)
		}
	}
	return out, nil
}
func (m *seeded) Projects(_ context.Context, q ProjectQuery) ([]Project, error) {
	m.queries = append(m.queries, q)
	return keyset(m.projects, func(p Project) string { return p.ID }, func(p Project) bool {
		return p.Active && (q.CustomerID == "" || p.CustomerID == q.CustomerID)
	}, q.After, q.Limit)
}
func (m *seeded) Timesheets(_ context.Context, q TimesheetQuery) ([]Timesheet, error) {
	m.queries = append(m.queries, q)
	owner := map[string]string{}
	for _, p := range m.projects {
		owner[p.ID] = p.CustomerID
	}
	return keyset(m.timesheets, func(t Timesheet) string { return t.ID }, func(t Timesheet) bool {
		return (q.CustomerID == "" || owner[t.ProjectID] == q.CustomerID) && (q.ProjectID == "" || t.ProjectID == q.ProjectID) &&
			(q.DateFrom == "" || t.WorkDate >= q.DateFrom) && (q.DateTo == "" || t.WorkDate <= q.DateTo)
	}, q.After, q.Limit)
}
func (m *seeded) Invoices(_ context.Context, q InvoiceQuery) ([]Invoice, error) {
	m.queries = append(m.queries, q)
	headers := []Invoice{}
	for _, d := range m.invoices {
		headers = append(headers, d.Invoice)
	}
	return keyset(headers, func(i Invoice) string { return i.ID }, func(i Invoice) bool {
		return i.Status == "draft" && (q.CustomerID == "" || i.CustomerID == q.CustomerID) &&
			(q.DateFrom == "" || i.InvoiceDate >= q.DateFrom) && (q.DateTo == "" || i.InvoiceDate <= q.DateTo)
	}, q.After, q.Limit)
}

func readService() (Service, *memory, Access) {
	m := &memory{seeded: canonicalSeed()}
	return Service{m}, m, Access{RunID: "run-read-unit", AttemptID: "attempt-unit", IdempotencyKey: "key-unit"}
}
func call(t *testing.T, s Service, a Access, tool, raw string) (map[string]any, error) {
	t.Helper()
	out, e := s.Call(context.Background(), a, tool, json.RawMessage(raw))
	if e != nil {
		if out != nil {
			t.Fatal("result returned with error")
		}
		return nil, e
	}
	b, _ := json.Marshal(out)
	var m map[string]any
	json.Unmarshal(b, &m)
	return m, nil
}
func ids(t *testing.T, m map[string]any, field, key string) []string {
	t.Helper()
	out := []string{}
	for _, r := range m[field].([]any) {
		out = append(out, r.(map[string]any)[key].(string))
	}
	return out
}

func TestReadToolsSuccess(t *testing.T) {
	s, _, a := readService()
	for _, tc := range []struct{ tool, args, want string }{
		{GetCustomer, `{"customer_id":"CUST-001"}`, `{"customer":{"active":true,"customer_id":"CUST-001","name":"Juniper Lantern Studio"}}`},
		{GetCustomer, `{"customer_id":"CUST-OLD"}`, `{"customer":{"active":false,"customer_id":"CUST-OLD","name":"Retired Lantern"}}`},
		{GetProject, `{"project_id":"PRJ-7F3A"}`, `{"project":{"active":true,"customer_id":"CUST-001","name":"Lantern Launch","project_id":"PRJ-7F3A"}}`},
		{GetTimesheet, `{"timesheet_id":"TS-8B4D"}`, `{"timesheet":{"billable":true,"item_id":"SVC-CONSULT","minutes":120,"project_id":"PRJ-7F3A","timesheet_id":"TS-8B4D","work_date":"2026-11-06"}}`},
		{GetInvoice, `{"invoice_id":"INV-A"}`, `{"invoice":{"created_at":"2026-11-07T00:00:00Z","currency":"USD","customer_id":"CUST-001","due_date":"2026-11-21","invoice_date":"2026-11-07","invoice_id":"INV-A","status":"draft","subtotal_cents":25000,"tax_cents":0,"total_cents":25000},"lines":[{"invoice_id":"INV-A","item_id":"SVC-CONSULT","line_id":"LINE-A","line_number":1,"line_total_cents":25000,"quantity":2,"unit_price_cents":12500}]}`},
		{ListProjects, `{}`, `{"next_cursor":null,"projects":[{"active":true,"customer_id":"CUST-001","name":"Lantern Launch","project_id":"PRJ-7F3A"},{"active":true,"customer_id":"CUST-002","name":"Lantern Refresh","project_id":"PRJ-9C2E"}]}`},
		{ListProjects, `{"customer_id":"CUST-002","cursor":null}`, `{"next_cursor":null,"projects":[{"active":true,"customer_id":"CUST-002","name":"Lantern Refresh","project_id":"PRJ-9C2E"}]}`},
		{ListProjects, `{"customer_id":"CUST-404"}`, `{"next_cursor":null,"projects":[]}`},
		{ListInvoices, `{"customer_id":"CUST-002","status":"draft","date_from":"2026-11-08","date_to":"2026-11-08"}`, `{"invoices":[{"created_at":"2026-11-08T00:00:00Z","currency":"USD","customer_id":"CUST-002","due_date":"2026-11-22","invoice_date":"2026-11-08","invoice_id":"INV-B","status":"draft","subtotal_cents":17500,"tax_cents":0,"total_cents":17500}],"next_cursor":null}`},
	} {
		t.Run(tc.tool+tc.args, func(t *testing.T) {
			m, e := call(t, s, a, tc.tool, tc.args)
			if e != nil {
				t.Fatal(e)
			}
			b, _ := json.Marshal(m)
			if string(b) != tc.want {
				t.Fatalf("got %s\nwant %s", b, tc.want)
			}
		})
	}
	// The baseline-time development question: customer via project, exact date.
	m, e := call(t, s, a, ListTimesheets, `{"customer_id":"CUST-001","project_id":"PRJ-7F3A","date_from":"2026-11-06","date_to":"2026-11-06"}`)
	if e != nil || fmt.Sprint(ids(t, m, "timesheets", "timesheet_id")) != "[TS-8B4D]" || m["next_cursor"] != nil {
		t.Fatalf("timesheet filter %v %v", m, e)
	}
	m, e = call(t, s, a, ListTimesheets, `{"customer_id":"CUST-001"}`)
	if e != nil || fmt.Sprint(ids(t, m, "timesheets", "timesheet_id")) != "[TS-0NB1 TS-8B4D]" {
		t.Fatalf("customer ownership via project %v %v", m, e)
	}
}

func TestReadPaginationCursor(t *testing.T) {
	s, m, a := readService()
	m.projects = nil
	for n := 7; n >= 1; n-- {
		m.projects = append(m.projects, Project{fmt.Sprintf("PRJ-%02d", n), "CUST-001", "Synthetic", n != 4})
	}
	got := []string{}
	cursor := "null"
	for pages := 0; ; pages++ {
		if pages > 5 {
			t.Fatal("pagination did not terminate")
		}
		out, e := call(t, s, a, ListProjects, `{"customer_id":"CUST-001","limit":2,"cursor":`+cursor+`}`)
		if e != nil {
			t.Fatal(e)
		}
		got = append(got, ids(t, out, "projects", "project_id")...)
		if out["next_cursor"] == nil {
			break
		}
		c := out["next_cursor"].(string)
		if !cursorPattern.MatchString(c) || strings.Contains(c, "PRJ") {
			t.Fatalf("cursor not opaque base64url: %s", c)
		}
		cursor = `"` + c + `"`
	}
	if fmt.Sprint(got) != "[PRJ-01 PRJ-02 PRJ-03 PRJ-05 PRJ-06 PRJ-07]" {
		t.Fatalf("pages %v", got)
	}
	// Exactly-full final page has no next cursor; default limit is 50.
	out, _ := call(t, s, a, ListProjects, `{"limit":6}`)
	if out["next_cursor"] != nil || len(out["projects"].([]any)) != 6 {
		t.Fatalf("exact page %v", out)
	}
	call(t, s, a, ListProjects, `{}`)
	if q := m.queries[len(m.queries)-1].(ProjectQuery); q.Limit != DefaultLimit || q.After != "" {
		t.Fatalf("default limit %+v", q)
	}
	first, _ := call(t, s, a, ListProjects, `{"customer_id":"CUST-001","limit":2}`)
	c := first["next_cursor"].(string)
	// The cursor binds run, tool and filters; limit changes are allowed.
	if _, e := call(t, s, a, ListProjects, `{"customer_id":"CUST-001","limit":3,"cursor":"`+c+`"}`); e != nil {
		t.Fatal(e)
	}
	other := a
	other.RunID = "run-other"
	raw, _ := base64.RawURLEncoding.DecodeString(c)
	forged := base64.RawURLEncoding.EncodeToString(append([]byte("PRJ-99\x00"), raw[len("PRJ-02\x00"):]...))
	for name, tc := range map[string]struct {
		access Access
		tool   string
		args   string
	}{
		"other run":       {other, ListProjects, `{"customer_id":"CUST-001","cursor":"` + c + `"}`},
		"other filters":   {a, ListProjects, `{"cursor":"` + c + `"}`},
		"other tool":      {a, ListInvoices, `{"customer_id":"CUST-001","cursor":"` + c + `"}`},
		"missing last id": {a, ListProjects, `{"customer_id":"CUST-001","cursor":"` + forged + `"}`},
		"padded":          {a, ListProjects, `{"customer_id":"CUST-001","cursor":"` + c + `A"}`},
		"garbage":         {a, ListProjects, `{"cursor":"bm90LWEtY3Vyc29y"}`},
	} {
		t.Run(name, func(t *testing.T) {
			_, e := call(t, s, tc.access, tc.tool, tc.args)
			code(t, e, "invalid_arguments")
		})
	}
}

func TestReadToolsInvalidArguments(t *testing.T) {
	s, m, a := readService()
	for _, tc := range []struct{ tool, args string }{
		{GetCustomer, `{}`}, {GetCustomer, `{"customer_id":"cust-001"}`}, {GetCustomer, `{"customer_id":"CUST-001","name":"x"}`}, {GetCustomer, `{"customer_id":1}`},
		{GetProject, `{"project_id":""}`}, {GetProject, `{"customer_id":"CUST-001"}`},
		{GetTimesheet, `{"timesheet_id":"TS-8B4D","timesheet_id":"TS-8B4D"}`}, {GetTimesheet, `[]`},
		{GetInvoice, `{"invoice_id":null}`}, {GetInvoice, `{"invoice_id":"INV-A"} {}`},
		{ListProjects, `{"limit":0}`}, {ListProjects, `{"limit":101}`}, {ListProjects, `{"limit":2.0}`}, {ListProjects, `{"limit":"2"}`}, {ListProjects, `{"project_id":"PRJ-7F3A"}`}, {ListProjects, `{"cursor":"has space"}`}, {ListProjects, `null`},
		{ListTimesheets, `{"date_from":"2026-02-30"}`}, {ListTimesheets, `{"date_from":"2026-11-07","date_to":"2026-11-06"}`}, {ListTimesheets, `{"date_to":"26-11-06"}`}, {ListTimesheets, `{"billable":true}`},
		{ListInvoices, `{"status":"sent"}`}, {ListInvoices, `{"project_id":"PRJ-7F3A"}`}, {ListInvoices, `{"date_from":"0000-01-01"}`}, {ListInvoices, `{"cursor":1}`},
	} {
		t.Run(tc.tool+tc.args, func(t *testing.T) {
			before := len(m.queries)
			_, e := call(t, s, a, tc.tool, tc.args)
			code(t, e, "invalid_arguments")
			if len(m.queries) != before {
				t.Fatal("invalid arguments reached repository")
			}
		})
	}
	for _, tc := range []struct{ tool, args string }{
		{GetCustomer, `{"customer_id":"CUST-404"}`}, {GetProject, `{"project_id":"PRJ-404"}`}, {GetTimesheet, `{"timesheet_id":"TS-404"}`}, {GetInvoice, `{"invoice_id":"INV-404"}`},
	} {
		_, e := call(t, s, a, tc.tool, tc.args)
		code(t, e, "not_found")
	}
}

func TestReadToolsDenied(t *testing.T) {
	s, m, a := readService()
	args := map[string]string{GetCustomer: `{"customer_id":"CUST-001"}`, ListProjects: `{}`, GetProject: `{"project_id":"PRJ-7F3A"}`, ListTimesheets: `{}`, GetTimesheet: `{"timesheet_id":"TS-8B4D"}`, ListInvoices: `{}`, GetInvoice: `{"invoice_id":"INV-A"}`}
	// A verifier-scoped session is limited to replaying its one draft.
	m.scope = &Scope{"INV-A", a.IdempotencyKey, strings.Repeat("0", 64)}
	for tool, raw := range args {
		_, e := call(t, s, a, tool, raw)
		code(t, e, "authorization_denied")
	}
	m.scope = nil
	_, e := call(t, s, a, "billing_send_invoice", `{"invoice_id":"INV-A"}`)
	code(t, e, "authorization_denied")
	if len(m.queries) != 0 || m.writes != 0 {
		t.Fatal("denied read reached repository or wrote")
	}
	// A repository denial (store ACL) propagates unchanged and yields no result.
	for tool, raw := range args {
		d := &denying{memory: memory{seeded: canonicalSeed()}}
		out, e := (Service{d}).Call(context.Background(), a, tool, json.RawMessage(raw))
		code(t, e, "authorization_denied")
		if out != nil || d.ran {
			t.Fatal("denied tool executed")
		}
	}
}

type denying struct {
	memory
	ran bool
}

func (d *denying) WithSession(_ context.Context, _ Access, tool string, fn func(Session) error) error {
	return Fail("authorization_denied")
}

func TestFaultyRepositoryPagesFailClosed(t *testing.T) {
	for name, rows := range map[string][]Project{
		"over bound":     {{"PRJ-1", "C", "n", true}, {"PRJ-2", "C", "n", true}, {"PRJ-3", "C", "n", true}},
		"not ascending":  {{"PRJ-2", "C", "n", true}, {"PRJ-1", "C", "n", true}},
		"duplicate":      {{"PRJ-1", "C", "n", true}, {"PRJ-1", "C", "n", true}},
		"bad identifier": {{"prj-1", "C", "n", true}},
	} {
		t.Run(name, func(t *testing.T) {
			_, _, e := pageOf(pager{limit: 1}, rows, func(p Project) string { return p.ID })
			code(t, e, "tool_error")
		})
	}
	m := &memory{seeded: canonicalSeed()}
	m.invoices[0].Lines = nil
	_, e := (Service{m}).Call(context.Background(), Access{RunID: "run-x"}, GetInvoice, json.RawMessage(`{"invoice_id":"INV-A"}`))
	code(t, e, "tool_error")
}
