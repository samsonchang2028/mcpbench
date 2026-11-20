package billing

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/base64"
	"encoding/json"
	"regexp"
	"time"
)

// The seven frozen read-only baseline tools (contracts/v1/catalog.json).
const (
	GetCustomer    = "billing_get_customer"
	ListProjects   = "billing_list_projects"
	GetProject     = "billing_get_project"
	ListTimesheets = "billing_list_timesheets"
	GetTimesheet   = "billing_get_timesheet"
	ListInvoices   = "billing_list_invoices"
	GetInvoice     = "billing_get_invoice"
	DefaultLimit   = 50
	MaxLimit       = 100
)

var cursorPattern = regexp.MustCompile(`^[A-Za-z0-9_-]{1,128}$`)

type Project struct {
	ID         string `json:"project_id"`
	CustomerID string `json:"customer_id"`
	Name       string `json:"name"`
	Active     bool   `json:"active"`
}
type Timesheet struct {
	ID        string `json:"timesheet_id"`
	ProjectID string `json:"project_id"`
	ItemID    string `json:"item_id"`
	WorkDate  string `json:"work_date"`
	Minutes   int64  `json:"minutes"`
	Billable  bool   `json:"billable"`
}
type GetCustomerOutput struct {
	Customer Customer `json:"customer"`
}
type GetProjectOutput struct {
	Project Project `json:"project"`
}
type GetTimesheetOutput struct {
	Timesheet Timesheet `json:"timesheet"`
}

// List outputs always carry next_cursor, JSON null at the end of the set.
type ProjectListOutput struct {
	Projects   []Project `json:"projects"`
	NextCursor *string   `json:"next_cursor"`
}
type TimesheetListOutput struct {
	Timesheets []Timesheet `json:"timesheets"`
	NextCursor *string     `json:"next_cursor"`
}
type InvoiceListOutput struct {
	Invoices   []Invoice `json:"invoices"`
	NextCursor *string   `json:"next_cursor"`
}

// Queries carry validated exact filters. After is a cursor's last ID, which the
// repository must confirm exists in the same filtered set before continuing by
// keyset (ID > After). Repositories return at most Limit+1 rows in ID order; the
// extra lookahead row only signals that a next page exists.
type ProjectQuery struct {
	CustomerID, After string
	Limit             int
}
type TimesheetQuery struct {
	CustomerID, ProjectID, DateFrom, DateTo, After string
	Limit                                          int
}
type InvoiceQuery struct {
	CustomerID, DateFrom, DateTo, After string
	Limit                               int
}

// listArgs is the strictly parsed paged-list input. Filters holds only the
// supplied filter members (cursor and limit excluded) for the cursor binding.
type listArgs struct {
	filters map[string]string
	limit   int
	cursor  string
}

var listFields = map[string]map[string]string{
	ListProjects:   {"customer_id": "id"},
	ListTimesheets: {"customer_id": "id", "project_id": "id", "date_from": "date", "date_to": "date"},
	ListInvoices:   {"customer_id": "id", "status": "draft", "date_from": "date", "date_to": "date"},
}

func validDate(d string) bool {
	t, e := time.Parse("2006-01-02", d)
	return e == nil && len(d) == 10 && t.Year() >= 1 && t.Format("2006-01-02") == d
}

func parseGet(raw []byte, field string) (string, error) {
	v, e := decode(raw)
	if e != nil {
		return "", e
	}
	m, ok := v.(map[string]any)
	if !ok || !keys(m, field) {
		return "", Fail("invalid_arguments")
	}
	id, ok := m[field].(string)
	if !ok || !BusinessID.MatchString(id) {
		return "", Fail("invalid_arguments")
	}
	return id, nil
}

func parseList(tool string, raw []byte) (listArgs, error) {
	out := listArgs{filters: map[string]string{}, limit: DefaultLimit}
	allowed := listFields[tool]
	v, e := decode(raw)
	if e != nil {
		return out, e
	}
	m, ok := v.(map[string]any)
	if !ok || allowed == nil {
		return out, Fail("invalid_arguments")
	}
	for k, value := range m {
		switch k {
		case "limit":
			n, ok := value.(json.Number)
			if !ok {
				return out, Fail("invalid_arguments")
			}
			i, e := n.Int64()
			if e != nil || i < 1 || i > MaxLimit {
				return out, Fail("invalid_arguments")
			}
			out.limit = int(i)
		case "cursor":
			if value == nil {
				continue
			}
			s, ok := value.(string)
			if !ok || !cursorPattern.MatchString(s) {
				return out, Fail("invalid_arguments")
			}
			out.cursor = s
		default:
			kind, known := allowed[k]
			s, isString := value.(string)
			if !known || !isString {
				return out, Fail("invalid_arguments")
			}
			switch kind {
			case "id":
				ok = BusinessID.MatchString(s)
			case "date":
				ok = validDate(s)
			case "draft":
				ok = s == "draft"
			}
			if !ok {
				return out, Fail("invalid_arguments")
			}
			out.filters[k] = s
		}
	}
	if from, to := out.filters["date_from"], out.filters["date_to"]; from != "" && to != "" && to < from {
		return out, Fail("invalid_arguments")
	}
	return out, nil
}

// queryHash is the first 16 bytes of SHA256(canonical {run_id, tool_id, filters}).
// Values are pattern-restricted ASCII, so encoding/json's sorted compact output
// equals the canonical profile for this object.
func queryHash(run, tool string, filters map[string]string) []byte {
	b, _ := json.Marshal(map[string]any{"filters": filters, "run_id": run, "tool_id": tool})
	sum := sha256.Sum256(b)
	return sum[:16]
}

// EncodeCursor is unpadded base64url of ASCII(last_id) + NUL + query hash.
func encodeCursor(run, tool string, filters map[string]string, last string) *string {
	b := append(append([]byte(last), 0), queryHash(run, tool, filters)...)
	s := base64.RawURLEncoding.EncodeToString(b)
	return &s
}

// decodeCursor strictly decodes and returns the bounded last ID only when the
// query hash matches this run, tool and filter set.
func decodeCursor(run, tool string, filters map[string]string, cursor string) (string, error) {
	b, e := base64.RawURLEncoding.Strict().DecodeString(cursor)
	if e != nil || base64.RawURLEncoding.EncodeToString(b) != cursor {
		return "", Fail("invalid_arguments")
	}
	i := bytes.IndexByte(b, 0)
	if i < 1 || len(b)-i-1 != 16 {
		return "", Fail("invalid_arguments")
	}
	last := string(b[:i])
	if !BusinessID.MatchString(last) || !bytes.Equal(b[i+1:], queryHash(run, tool, filters)) {
		return "", Fail("invalid_arguments")
	}
	return last, nil
}

// read executes one of the seven read-only tools inside the caller's session.
func read(ctx context.Context, a Access, tx Session, tool string, raw json.RawMessage) (any, error) {
	if tx.VerifierScope() != nil {
		return nil, Fail("authorization_denied")
	}
	switch tool {
	case GetCustomer, GetProject, GetTimesheet, GetInvoice:
		field := map[string]string{GetCustomer: "customer_id", GetProject: "project_id", GetTimesheet: "timesheet_id", GetInvoice: "invoice_id"}[tool]
		id, e := parseGet(raw, field)
		if e != nil {
			return nil, e
		}
		switch tool {
		case GetCustomer:
			v, e := tx.Customer(ctx, id)
			if e != nil || v == nil {
				return nil, found(e)
			}
			return GetCustomerOutput{*v}, nil
		case GetProject:
			v, e := tx.Project(ctx, id)
			if e != nil || v == nil {
				return nil, found(e)
			}
			return GetProjectOutput{*v}, nil
		case GetTimesheet:
			v, e := tx.Timesheet(ctx, id)
			if e != nil || v == nil {
				return nil, found(e)
			}
			return GetTimesheetOutput{*v}, nil
		default:
			v, e := tx.Invoice(ctx, id)
			if e != nil || v == nil {
				return nil, found(e)
			}
			if len(v.Lines) < 1 || len(v.Lines) > 10 {
				return nil, Fail("tool_error")
			}
			return *v, nil
		}
	case ListProjects, ListTimesheets, ListInvoices:
		args, e := parseList(tool, raw)
		if e != nil {
			return nil, e
		}
		after := ""
		if args.cursor != "" {
			if after, e = decodeCursor(a.RunID, tool, args.filters, args.cursor); e != nil {
				return nil, e
			}
		}
		f := args.filters
		p := pager{run: a.RunID, tool: tool, filters: f, after: after, limit: args.limit}
		switch tool {
		case ListProjects:
			v, e := tx.Projects(ctx, ProjectQuery{CustomerID: f["customer_id"], After: after, Limit: args.limit})
			if e != nil {
				return nil, e
			}
			rows, cursor, e := pageOf(p, v, func(r Project) string { return r.ID })
			if e != nil {
				return nil, e
			}
			return ProjectListOutput{rows, cursor}, nil
		case ListTimesheets:
			v, e := tx.Timesheets(ctx, TimesheetQuery{CustomerID: f["customer_id"], ProjectID: f["project_id"], DateFrom: f["date_from"], DateTo: f["date_to"], After: after, Limit: args.limit})
			if e != nil {
				return nil, e
			}
			rows, cursor, e := pageOf(p, v, func(r Timesheet) string { return r.ID })
			if e != nil {
				return nil, e
			}
			return TimesheetListOutput{rows, cursor}, nil
		default:
			v, e := tx.Invoices(ctx, InvoiceQuery{CustomerID: f["customer_id"], DateFrom: f["date_from"], DateTo: f["date_to"], After: after, Limit: args.limit})
			if e != nil {
				return nil, e
			}
			rows, cursor, e := pageOf(p, v, func(r Invoice) string { return r.ID })
			if e != nil {
				return nil, e
			}
			return InvoiceListOutput{rows, cursor}, nil
		}
	}
	return nil, Fail("authorization_denied")
}

type pager struct {
	run, tool, after string
	filters          map[string]string
	limit            int
}

// pageOf trims the lookahead row and derives next_cursor from the last returned
// ID. Repository output beyond Limit+1 rows, or not strictly ascending after the
// cursor, is a faulty adapter: it fails closed rather than repeating or skipping.
func pageOf[T any](p pager, rows []T, id func(T) string) ([]T, *string, error) {
	if len(rows) > p.limit+1 {
		return nil, nil, Fail("tool_error")
	}
	prev := p.after
	for i, r := range rows {
		v := id(r)
		if !BusinessID.MatchString(v) || ((i > 0 || p.after != "") && v <= prev) {
			return nil, nil, Fail("tool_error")
		}
		prev = v
	}
	var cursor *string
	if len(rows) > p.limit {
		rows = rows[:p.limit]
		cursor = encodeCursor(p.run, p.tool, p.filters, id(rows[p.limit-1]))
	}
	if rows == nil {
		rows = []T{}
	}
	return rows, cursor, nil
}

func found(e error) error {
	if e != nil {
		return e
	}
	return Fail("not_found")
}
