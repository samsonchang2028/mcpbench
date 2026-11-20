package agent

import "testing"

func TestReadToolArguments(t *testing.T) {
	for _, tc := range []struct {
		name, args string
		ok         bool
	}{
		{"billing_get_customer", `{"customer_id":"CUST-001"}`, true},
		{"billing_get_customer", `{}`, false},
		{"billing_get_project", `{"project_id":"PRJ-7F3A"}`, true},
		{"billing_get_project", `{"project_id":"prj"}`, false},
		{"billing_get_timesheet", `{"timesheet_id":"TS-8B4D"}`, true},
		{"billing_get_timesheet", `{"timesheet_id":"TS-8B4D","x":1}`, false},
		{"billing_get_invoice", `{"invoice_id":"INV-A"}`, true},
		{"billing_get_invoice", `{"invoice_id":7}`, false},
		{"billing_list_projects", `{}`, true},
		{"billing_list_projects", `{"customer_id":"CUST-001","limit":100,"cursor":null}`, true},
		{"billing_list_projects", `{"limit":0}`, false},
		{"billing_list_projects", `{"limit":1.0}`, false},
		{"billing_list_timesheets", `{"project_id":"PRJ-7F3A","date_from":"2026-11-06","date_to":"2026-11-06"}`, true},
		{"billing_list_timesheets", `{"date_from":"2026-02-30"}`, false},
		{"billing_list_timesheets", `{"date_from":"2026-11-07","date_to":"2026-11-06"}`, false},
		{"billing_list_invoices", `{"status":"draft","customer_id":"CUST-001"}`, true},
		{"billing_list_invoices", `{"status":"paid"}`, false},
		{"billing_list_invoices", `{"cursor":"bad cursor"}`, false},
		{"billing_send_invoice", `{}`, false},
	} {
		if e := ValidateArguments(tc.name, []byte(tc.args)); (e == nil) != tc.ok {
			t.Errorf("%s %s: %v", tc.name, tc.args, e)
		}
	}
}
