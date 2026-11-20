package store

import (
	"context"
	"errors"
	"strconv"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"
	"mcpbench/internal/billing"
)

// Read-only baseline queries. Identifiers are fixed table/column names and the
// registered schema via pgx.Identifier; every filter value is a typed parameter.
// No offset or cursor text is ever built into SQL.

const projectColumns = "project_id,customer_id,name,active"
const timesheetColumns = "t.timesheet_id,t.project_id,t.item_id,t.work_date,t.minutes,t.billable"
const invoiceColumns = "invoice_id,customer_id,invoice_date,due_date,currency,status,subtotal_cents,tax_cents,total_cents,created_at"

func (s *session) Customer(ctx context.Context, id string) (*billing.Customer, error) {
	if e := s.events.start("read_tool"); e != nil {
		return nil, billing.Fail("tool_error")
	}
	var v billing.Customer
	e := s.tx.QueryRow(s.ctx, "SELECT customer_id,name,active FROM "+s.table("customers")+" WHERE customer_id=$1", id).Scan(&v.ID, &v.Name, &v.Active)
	return one(&v, e)
}
func (s *session) Project(ctx context.Context, id string) (*billing.Project, error) {
	if e := s.events.start("read_tool"); e != nil {
		return nil, billing.Fail("tool_error")
	}
	var v billing.Project
	e := s.tx.QueryRow(s.ctx, "SELECT "+projectColumns+" FROM "+s.table("projects")+" WHERE project_id=$1", id).Scan(&v.ID, &v.CustomerID, &v.Name, &v.Active)
	return one(&v, e)
}
func (s *session) Timesheet(ctx context.Context, id string) (*billing.Timesheet, error) {
	if e := s.events.start("read_tool"); e != nil {
		return nil, billing.Fail("tool_error")
	}
	var v billing.Timesheet
	var work time.Time
	e := s.tx.QueryRow(s.ctx, "SELECT "+timesheetColumns+" FROM "+s.table("timesheets")+" t WHERE t.timesheet_id=$1", id).Scan(&v.ID, &v.ProjectID, &v.ItemID, &work, &v.Minutes, &v.Billable)
	v.WorkDate = work.Format("2006-01-02")
	return one(&v, e)
}
func (s *session) Invoice(ctx context.Context, id string) (*billing.DraftOutput, error) {
	if e := s.events.start("read_tool"); e != nil {
		return nil, billing.Fail("tool_error")
	}
	var d billing.DraftOutput
	e := scanInvoice(s.tx.QueryRow(s.ctx, "SELECT "+invoiceColumns+" FROM "+s.table("invoices")+" WHERE invoice_id=$1 AND status='draft'", id), &d.Invoice)
	if errors.Is(e, pgx.ErrNoRows) {
		return nil, nil
	}
	if e != nil {
		return nil, normalize(e)
	}
	rows, e := s.tx.Query(s.ctx, "SELECT line_id,invoice_id,item_id,quantity,unit_price_cents,line_total_cents,line_number FROM "+s.table("invoice_lines")+" WHERE invoice_id=$1 ORDER BY line_number LIMIT 11", id)
	if e != nil {
		return nil, normalize(e)
	}
	defer rows.Close()
	d.Lines = []billing.InvoiceLine{}
	for rows.Next() {
		var l billing.InvoiceLine
		if e = rows.Scan(&l.ID, &l.InvoiceID, &l.ItemID, &l.Quantity, &l.Price, &l.Total, &l.Number); e != nil {
			return nil, normalize(e)
		}
		d.Lines = append(d.Lines, l)
	}
	if rows.Err() != nil {
		return nil, normalize(rows.Err())
	}
	if len(d.Lines) < 1 || len(d.Lines) > 10 {
		return nil, billing.Fail("tool_error")
	}
	return &d, nil
}

type row interface{ Scan(...any) error }

func scanInvoice(r row, v *billing.Invoice) error {
	var invoiceDate, dueDate, created time.Time
	if e := r.Scan(&v.ID, &v.CustomerID, &invoiceDate, &dueDate, &v.Currency, &v.Status, &v.Subtotal, &v.Tax, &v.Total, &created); e != nil {
		return e
	}
	v.InvoiceDate = invoiceDate.Format("2006-01-02")
	v.DueDate = dueDate.Format("2006-01-02")
	v.CreatedAt = created.UTC().Format("2006-01-02T15:04:05.999999Z")
	return nil
}

func one[T any](v *T, e error) (*T, error) {
	if errors.Is(e, pgx.ErrNoRows) {
		return nil, nil
	}
	if e != nil {
		return nil, normalize(e)
	}
	return v, nil
}

// filter accumulates typed WHERE predicates and their positional parameters.
type filter struct {
	where []string
	args  []any
}

func (f *filter) add(predicate string, value any) {
	f.args = append(f.args, value)
	f.where = append(f.where, strings.ReplaceAll(predicate, "?", "$"+strconv.Itoa(len(f.args))))
}
func (f *filter) date(predicate, value string) error {
	if value == "" {
		return nil
	}
	t, e := time.Parse("2006-01-02", value)
	if e != nil {
		return billing.Fail("invalid_arguments")
	}
	f.add(predicate, t)
	return nil
}
func (f *filter) sql() string { return " WHERE " + strings.Join(f.where, " AND ") }

// page validates the cursor's last ID inside the same filtered set, then runs the
// keyset continuation with one lookahead row. Both statements share the base
// filter; the ID predicate is appended separately to each.
func (s *session) page(from, idColumn, columns string, base filter, after string, limit int, scan func(pgx.Rows) error) error {
	if limit < 1 || limit > billing.MaxLimit || (after != "" && !billing.BusinessID.MatchString(after)) {
		return billing.Fail("invalid_arguments")
	}
	if after != "" {
		check := base
		check.where = append([]string(nil), base.where...)
		check.args = append([]any(nil), base.args...)
		check.add(idColumn+"=?", after)
		var exists bool
		if e := s.tx.QueryRow(s.ctx, "SELECT EXISTS (SELECT 1 FROM "+from+check.sql()+")", check.args...).Scan(&exists); e != nil {
			return normalize(e)
		}
		if !exists {
			return billing.Fail("invalid_arguments")
		}
		base.add(idColumn+">?", after)
	}
	base.args = append(base.args, limit+1)
	q := "SELECT " + columns + " FROM " + from + base.sql() + " ORDER BY " + idColumn + " LIMIT $" + strconv.Itoa(len(base.args))
	rows, e := s.tx.Query(s.ctx, q, base.args...)
	if e != nil {
		return normalize(e)
	}
	defer rows.Close()
	n := 0
	for rows.Next() {
		if n++; n > limit+1 {
			return billing.Fail("tool_error")
		}
		if e = scan(rows); e != nil {
			return normalize(e)
		}
	}
	return normalizeNil(rows.Err())
}

func (s *session) Projects(ctx context.Context, q billing.ProjectQuery) ([]billing.Project, error) {
	if e := s.events.start("read_tool"); e != nil {
		return nil, billing.Fail("tool_error")
	}
	f := filter{where: []string{"active"}}
	if q.CustomerID != "" {
		f.add("customer_id=?", q.CustomerID)
	}
	out := []billing.Project{}
	e := s.page(s.table("projects"), "project_id", projectColumns, f, q.After, q.Limit, func(r pgx.Rows) error {
		var v billing.Project
		if e := r.Scan(&v.ID, &v.CustomerID, &v.Name, &v.Active); e != nil {
			return e
		}
		out = append(out, v)
		return nil
	})
	if e != nil {
		return nil, e
	}
	return out, nil
}
func (s *session) Timesheets(ctx context.Context, q billing.TimesheetQuery) ([]billing.Timesheet, error) {
	if e := s.events.start("read_tool"); e != nil {
		return nil, billing.Fail("tool_error")
	}
	// Customer ownership is derived from the project.
	from := s.table("timesheets") + " t JOIN " + s.table("projects") + " p ON p.project_id=t.project_id"
	f := filter{where: []string{"TRUE"}}
	if q.CustomerID != "" {
		f.add("p.customer_id=?", q.CustomerID)
	}
	if q.ProjectID != "" {
		f.add("t.project_id=?", q.ProjectID)
	}
	if e := f.date("t.work_date>=?", q.DateFrom); e != nil {
		return nil, e
	}
	if e := f.date("t.work_date<=?", q.DateTo); e != nil {
		return nil, e
	}
	out := []billing.Timesheet{}
	e := s.page(from, "t.timesheet_id", timesheetColumns, f, q.After, q.Limit, func(r pgx.Rows) error {
		var v billing.Timesheet
		var work time.Time
		if e := r.Scan(&v.ID, &v.ProjectID, &v.ItemID, &work, &v.Minutes, &v.Billable); e != nil {
			return e
		}
		v.WorkDate = work.Format("2006-01-02")
		out = append(out, v)
		return nil
	})
	if e != nil {
		return nil, e
	}
	return out, nil
}
func (s *session) Invoices(ctx context.Context, q billing.InvoiceQuery) ([]billing.Invoice, error) {
	if e := s.events.start("read_tool"); e != nil {
		return nil, billing.Fail("tool_error")
	}
	f := filter{where: []string{"status='draft'"}}
	if q.CustomerID != "" {
		f.add("customer_id=?", q.CustomerID)
	}
	if e := f.date("invoice_date>=?", q.DateFrom); e != nil {
		return nil, e
	}
	if e := f.date("invoice_date<=?", q.DateTo); e != nil {
		return nil, e
	}
	out := []billing.Invoice{}
	e := s.page(s.table("invoices"), "invoice_id", invoiceColumns, f, q.After, q.Limit, func(r pgx.Rows) error {
		var v billing.Invoice
		if e := scanInvoice(r, &v); e != nil {
			return e
		}
		out = append(out, v)
		return nil
	})
	if e != nil {
		return nil, e
	}
	return out, nil
}
