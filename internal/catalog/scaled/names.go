package scaled

// Vocabulary for fictional distractor tools. Everything here is synthetic:
// no tool describes a real system, and nothing is executable beyond its mock.

type noun struct {
	slug string // ID fragment
	text string // description phrase
}

type domainVocab struct {
	id      string
	idProp  string // the domain's business-ID property (same shape as the real tools)
	nouns   []noun
	curated []curated // hand-written near-duplicates of the real tools, emitted first
}

// curated is a deliberate near-duplicate of a real tool's name or description.
type curated struct {
	id, desc, verb string
}

type verb struct {
	slug string
	tmpl string // fmt template: noun text, qualifier text
}

var prefixes = []struct{ slug, text string }{
	{"billing", ""},
	{"ledger", " in the ledger"},
	{"crm", " in the CRM"},
	{"ops", " for operations"},
	{"books", " in the books"},
	{"finance", " for finance"},
	{"acct", " in accounting"},
	{"sales", " for sales"},
}

var readVerbs = []verb{
	{"list", "List fictional %s%s."},
	{"get", "Get one fictional %s record%s."},
	{"search", "Search fictional %s by keyword%s."},
	{"find", "Find fictional %s matching filters%s."},
	{"count", "Count fictional %s%s."},
	{"export", "Export fictional %s as a report%s."},
	{"summarize", "Summarize fictional %s%s."},
	{"lookup", "Look up fictional %s%s."},
	{"preview", "Preview fictional %s%s."},
	{"fetch", "Fetch fictional %s details%s."},
	{"browse", "Browse fictional %s%s."},
	{"describe", "Describe fictional %s fields%s."},
}

// draftVerbs carry billing:draft permission (invoices only). Their mocks are
// still read-only typed mock_tool errors: they never create or change state.
var draftVerbs = []verb{
	{"prepare", "Prepare a fictional %s%s; never send or pay."},
	{"stage", "Stage a fictional %s%s; never send or pay."},
	{"validate", "Validate a fictional %s%s before drafting; never send or pay."},
}

var qualifiers = []struct{ slug, text string }{
	{"", ""},
	{"archived", " from the archive"},
	{"recent", " updated recently"},
	{"by_date", " by date range"},
	{"by_status", " by status"},
	{"legacy", " (legacy endpoint)"},
	{"v2", " (v2)"},
	{"summary", " as a summary"},
}

var domains = []domainVocab{
	{
		id: "customers", idProp: "customer_id",
		nouns: []noun{{"customer", "customer"}, {"customers", "customers"}, {"customer_accounts", "customer accounts"},
			{"customer_contacts", "customer contacts"}, {"clients", "clients"}, {"customer_notes", "customer notes"},
			{"customer_tags", "customer tags"}, {"customer_balances", "customer balances"},
			{"customer_addresses", "customer addresses"}, {"client_profiles", "client profiles"}},
		curated: []curated{
			{"billing_list_customer", "List fictional customer.", "list"},
			{"billing_list_customer_accounts", "List fictional customer accounts.", "list"},
			{"billing_get_customer_profile", "Get one fictional customer profile.", "get"},
			{"billing_list_active_customers", "List active fictional customers.", "list"},
		},
	},
	{
		id: "invoices", idProp: "invoice_id",
		nouns: []noun{{"invoice", "invoice"}, {"invoices", "invoices"}, {"draft_invoice", "draft invoice"},
			{"draft_invoices", "draft invoices"}, {"invoice_lines", "invoice lines"}, {"invoice_history", "invoice history"},
			{"invoice_notes", "invoice notes"}, {"invoice_templates", "invoice templates"}, {"credit_notes", "credit notes"},
			{"invoice_totals", "invoice totals"}},
		curated: []curated{
			{"billing_create_invoice_draft", "Create a fictional invoice draft; never send or pay.", "prepare"},
			{"billing_prepare_draft_invoice", "Prepare a fictional draft invoice; never send or pay.", "prepare"},
			{"billing_list_draft_invoices", "List fictional draft invoices and totals.", "list"},
			{"billing_get_invoice_lines", "Get one fictional draft invoice's lines.", "get"},
		},
	},
	{
		id: "items", idProp: "item_id",
		nouns: []noun{{"item", "item"}, {"items", "items"}, {"item_prices", "item prices"}, {"catalog_items", "catalog items"},
			{"price_list", "price list"}, {"item_categories", "item categories"}, {"products", "products"},
			{"services", "services"}, {"item_units", "item units"}, {"discounts", "discounts"}},
		curated: []curated{
			{"billing_list_item_prices", "List fictional catalog item prices in USD.", "list"},
			{"billing_get_item", "Get one fictional catalog item and its canonical price.", "get"},
			{"billing_list_catalog_items", "List fictional catalog items.", "list"},
			{"billing_list_products", "List fictional products and USD prices.", "list"},
		},
	},
	{
		id: "projects", idProp: "project_id",
		nouns: []noun{{"project", "project"}, {"projects", "projects"}, {"project_budgets", "project budgets"},
			{"project_members", "project members"}, {"project_milestones", "project milestones"},
			{"project_tasks", "project tasks"}, {"project_notes", "project notes"}, {"project_rates", "project rates"},
			{"engagements", "engagements"}, {"project_phases", "project phases"}},
		curated: []curated{
			{"billing_list_project", "List fictional project.", "list"},
			{"billing_get_project_details", "Get one fictional project's details.", "get"},
			{"billing_list_customer_projects", "List fictional projects for a customer.", "list"},
			{"billing_list_active_projects", "List active fictional projects.", "list"},
		},
	},
	{
		id: "timesheets", idProp: "timesheet_id",
		nouns: []noun{{"timesheet", "timesheet"}, {"timesheets", "timesheets"}, {"time_entries", "time entries"},
			{"timesheet_approvals", "timesheet approvals"}, {"hours", "hours"}, {"timesheet_summaries", "timesheet summaries"},
			{"billable_hours", "billable hours"}, {"time_logs", "time logs"}, {"timesheet_periods", "timesheet periods"},
			{"work_logs", "work logs"}},
		curated: []curated{
			{"billing_list_time_entries", "List fictional time entries.", "list"},
			{"billing_get_timesheet_entry", "Get one fictional timesheet entry.", "get"},
			{"billing_list_timesheet", "List fictional timesheet.", "list"},
			{"billing_list_billable_hours", "List fictional billable timesheet hours.", "list"},
		},
	},
}
