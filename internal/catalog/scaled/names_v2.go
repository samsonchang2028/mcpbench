package scaled

// Vocabulary of the generator-v2 breadth tools (T049): fifteen fictional
// workspace domains unrelated to billing. Everything is synthetic: no tool
// describes a real system and nothing is executable beyond its read-only mock.
//
// Breadth IDs, descriptions and input property names never use the billing
// nouns (customer, invoice, item, project, timesheet; see BillingNouns); a unit
// test enforces it. No cross-reference to billing is declared.

// BillingNouns are the core billing entity nouns breadth tools must not use.
var BillingNouns = []string{"customer", "invoice", "item", "project", "timesheet"}

// breadthDomain is one fictional workspace domain.
type breadthDomain struct {
	id          string
	description string // hierarchy routing description (contracts/retrieval/v2)
	idProp      string // the domain's record-ID property
	filterProp  string // an optional list/count filter property
	prefixes    []struct{ slug, text string }
	nouns       []noun
}

// breadthVerbs are the read-only verbs of breadth tools (fmt: noun, qualifier+prefix).
var breadthVerbs = []verb{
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

var breadthQualifiers = []struct{ slug, text string }{
	{"", ""},
	{"archived", " from the archive"},
	{"recent", " updated recently"},
	{"by_date", " by date range"},
	{"by_status", " by status"},
	{"shared", " shared with the team"},
}

type px = struct{ slug, text string }

// BreadthDomainIDs returns the fifteen breadth domain IDs in frozen order.
func BreadthDomainIDs() []string {
	out := make([]string, len(breadthDomains))
	for i, d := range breadthDomains {
		out[i] = d.id
	}
	return out
}

// BreadthDomainDescriptions maps each breadth domain to its fixed routing
// description (declared verbatim in contracts/retrieval/v2/protocol.json).
func BreadthDomainDescriptions() map[string]string {
	out := map[string]string{}
	for _, d := range breadthDomains {
		out[d.id] = d.description
	}
	return out
}

// breadthDomains is the frozen round-robin order of the fifteen domains.
var breadthDomains = []breadthDomain{
	{
		id: "calendar", description: "Look up fictional calendar events and meeting schedules.",
		idProp: "event_id", filterProp: "calendar_id",
		prefixes: []px{{"cal", " in the calendar"}, {"sched", " in the scheduler"}, {"meet", " for meetings"}, {"agenda", " on the agenda"}},
		nouns: []noun{{"events", "calendar events"}, {"meetings", "meetings"}, {"rooms", "meeting rooms"},
			{"attendees", "event attendees"}, {"reminders", "event reminders"}, {"availability", "availability slots"},
			{"recurrences", "recurring events"}, {"bookings", "room bookings"}},
	},
	{
		id: "contacts", description: "Look up fictional people in the shared address book.",
		idProp: "contact_id", filterProp: "group_id",
		prefixes: []px{{"contacts", " in the address book"}, {"people", " in the people directory"}, {"addr", " in the contact list"}, {"rolodex", " in the rolodex"}},
		nouns: []noun{{"contacts", "contacts"}, {"contact_groups", "contact groups"}, {"phone_numbers", "phone numbers"},
			{"email_addresses", "email addresses"}, {"postal_addresses", "postal addresses"}, {"birthdays", "birthdays"},
			{"labels", "contact labels"}, {"vcards", "vCards"}},
	},
	{
		id: "support_tickets", description: "Look up fictional help desk support tickets.",
		idProp: "ticket_id", filterProp: "queue_id",
		prefixes: []px{{"helpdesk", " in the help desk"}, {"support", " for support"}, {"desk", " in the service desk"}, {"care", " for user care"}},
		nouns: []noun{{"tickets", "support tickets"}, {"ticket_comments", "ticket comments"}, {"queues", "support queues"},
			{"escalations", "escalations"}, {"sla_breaches", "SLA breaches"}, {"macros", "reply macros"},
			{"satisfaction_ratings", "satisfaction ratings"}, {"agents", "support agents"}},
	},
	{
		id: "documents", description: "Look up fictional documents, folders and file versions.",
		idProp: "document_id", filterProp: "folder_id",
		prefixes: []px{{"docs", " in the document store"}, {"drive", " on the shared drive"}, {"files", " in file storage"}, {"wiki_docs", " in the editor"}},
		nouns: []noun{{"documents", "documents"}, {"folders", "folders"}, {"file_versions", "file versions"},
			{"comments", "document comments"}, {"permissions", "sharing permissions"}, {"templates", "document templates"},
			{"attachments", "attachments"}, {"revisions", "revisions"}},
	},
	{
		id: "messaging", description: "Look up fictional chat channels and messages.",
		idProp: "message_id", filterProp: "channel_id",
		prefixes: []px{{"chat", " in team chat"}, {"msg", " in messaging"}, {"im", " in instant messages"}, {"channels", " in channels"}},
		nouns: []noun{{"messages", "messages"}, {"channels", "chat channels"}, {"threads", "message threads"},
			{"mentions", "mentions"}, {"reactions", "message reactions"}, {"direct_messages", "direct messages"},
			{"pinned_messages", "pinned messages"}, {"drafts", "unsent message drafts"}},
	},
	{
		id: "hr_directory", description: "Look up fictional employees, teams and org charts.",
		idProp: "employee_id", filterProp: "department_id",
		prefixes: []px{{"hr", " in the HR directory"}, {"staff", " in the staff directory"}, {"org", " in the org chart"}, {"people_ops", " for people operations"}},
		nouns: []noun{{"employees", "employees"}, {"teams", "teams"}, {"departments", "departments"},
			{"managers", "managers"}, {"job_titles", "job titles"}, {"office_locations", "office locations"},
			{"leave_requests", "leave requests"}, {"org_charts", "org charts"}},
	},
	{
		id: "inventory", description: "Look up fictional warehouse stock levels and SKUs.",
		idProp: "sku_id", filterProp: "warehouse_id",
		prefixes: []px{{"inv", " in inventory"}, {"stock", " in stock control"}, {"wh", " in the warehouse"}, {"supply", " in the supply room"}},
		nouns: []noun{{"skus", "SKUs"}, {"stock_levels", "stock levels"}, {"warehouses", "warehouses"},
			{"bins", "storage bins"}, {"reorder_points", "reorder points"}, {"stock_counts", "stock counts"},
			{"suppliers", "suppliers"}, {"stock_movements", "stock movements"}},
	},
	{
		id: "shipping", description: "Look up fictional shipments, parcels and carrier tracking.",
		idProp: "shipment_id", filterProp: "carrier_id",
		prefixes: []px{{"ship", " for shipping"}, {"parcel", " in parcel tracking"}, {"freight", " in freight"}, {"logistics", " in logistics"}},
		nouns: []noun{{"shipments", "shipments"}, {"parcels", "parcels"}, {"carriers", "carriers"},
			{"tracking_events", "tracking events"}, {"delivery_routes", "delivery routes"}, {"labels", "shipping labels"},
			{"pickups", "pickups"}, {"returns", "parcel returns"}},
	},
	{
		id: "marketing", description: "Look up fictional marketing campaigns and audiences.",
		idProp: "campaign_id", filterProp: "audience_id",
		prefixes: []px{{"mkt", " for marketing"}, {"campaigns", " in campaigns"}, {"promo", " for promotions"}, {"newsletter", " in the newsletter tool"}},
		nouns: []noun{{"campaigns", "marketing campaigns"}, {"audiences", "audiences"}, {"email_blasts", "email blasts"},
			{"landing_pages", "landing pages"}, {"ad_sets", "ad sets"}, {"utm_links", "UTM links"},
			{"subscribers", "newsletter subscribers"}, {"creatives", "ad creatives"}},
	},
	{
		id: "analytics", description: "Look up fictional dashboards, metrics and usage reports.",
		idProp: "dashboard_id", filterProp: "metric_id",
		prefixes: []px{{"analytics", " in analytics"}, {"metrics", " in the metrics store"}, {"bi", " in business intelligence"}, {"stats", " in usage stats"}},
		nouns: []noun{{"dashboards", "dashboards"}, {"metrics", "metrics"}, {"page_views", "page views"},
			{"funnels", "conversion funnels"}, {"cohorts", "user cohorts"}, {"events", "tracked events"},
			{"segments", "user segments"}, {"charts", "charts"}},
	},
	{
		id: "issues", description: "Look up fictional bug reports, issues and sprint boards.",
		idProp: "issue_id", filterProp: "board_id",
		prefixes: []px{{"tracker", " in the issue tracker"}, {"bugs", " in the bug tracker"}, {"dev", " for engineering"}, {"agile", " on the sprint board"}},
		nouns: []noun{{"issues", "issues"}, {"bug_reports", "bug reports"}, {"sprints", "sprints"},
			{"boards", "sprint boards"}, {"epics", "epics"}, {"releases", "releases"},
			{"issue_comments", "issue comments"}, {"workflows", "issue workflows"}},
	},
	{
		id: "expenses", description: "Look up fictional employee expense reports and receipts.",
		idProp: "expense_id", filterProp: "report_id",
		prefixes: []px{{"expense", " in expense management"}, {"spend", " for spend control"}, {"travel", " for travel"}, {"receipts", " in receipt capture"}},
		nouns: []noun{{"expenses", "expenses"}, {"expense_reports", "expense reports"}, {"receipts", "receipts"},
			{"reimbursements", "reimbursements"}, {"mileage_claims", "mileage claims"}, {"per_diems", "per diem rates"},
			{"card_transactions", "card transactions"}, {"spend_policies", "spend policies"}},
	},
	{
		id: "assets", description: "Look up fictional company equipment and device assets.",
		idProp: "asset_id", filterProp: "location_id",
		prefixes: []px{{"assets", " in the asset register"}, {"it", " for IT"}, {"equip", " in equipment tracking"}, {"devices", " in device management"}},
		nouns: []noun{{"assets", "assets"}, {"laptops", "laptops"}, {"devices", "devices"},
			{"licenses", "software licenses"}, {"asset_tags", "asset tags"}, {"maintenance_logs", "maintenance logs"},
			{"checkouts", "equipment checkouts"}, {"warranties", "warranties"}},
	},
	{
		id: "knowledge_base", description: "Look up fictional help articles and internal how-to guides.",
		idProp: "article_id", filterProp: "category_id",
		prefixes: []px{{"kb", " in the knowledge base"}, {"help", " in the help center"}, {"wiki", " in the wiki"}, {"guides", " in internal guides"}},
		nouns: []noun{{"articles", "help articles"}, {"categories", "article categories"}, {"faqs", "FAQs"},
			{"how_to_guides", "how-to guides"}, {"article_feedback", "article feedback"}, {"glossary_terms", "glossary terms"},
			{"runbooks", "runbooks"}, {"article_drafts", "article drafts"}},
	},
	{
		id: "surveys", description: "Look up fictional surveys, questions and responses.",
		idProp: "survey_id", filterProp: "form_id",
		prefixes: []px{{"survey", " in surveys"}, {"forms", " in the forms tool"}, {"poll", " in polls"}, {"feedback", " in feedback collection"}},
		nouns: []noun{{"surveys", "surveys"}, {"responses", "survey responses"}, {"questions", "survey questions"},
			{"forms", "forms"}, {"polls", "polls"}, {"nps_scores", "NPS scores"},
			{"respondents", "respondents"}, {"survey_results", "survey results"}},
	},
}
