package store

import (
	"context"
	"encoding/json"
	"strings"
	"testing"
	"time"

	"github.com/jackc/pgx/v5"
	"mcpbench/internal/billing"
)

var readTools = []string{billing.GetCustomer, billing.ListProjects, billing.GetProject, billing.ListTimesheets, billing.GetTimesheet, billing.ListInvoices, billing.GetInvoice}

func readerMapping() (mapping, billing.Access) {
	m, a := valid()
	m.principal = "billing-reader"
	m.workflow = "read_only"
	m.tools = append([]string{billing.ListCustomers, billing.ListItems}, readTools...)
	return m, a
}

func TestReadToolAuthorization(t *testing.T) {
	for _, tool := range readTools {
		t.Run(tool, func(t *testing.T) {
			m, a := readerMapping()
			if _, e := authorize(m, a, tool, time.Now()); e != nil {
				t.Fatal("reader denied its read", e)
			}
			// Drafter workflow with all ten tools also reads.
			d, da := valid()
			d.tools = append([]string{billing.ListCustomers, billing.ListItems, billing.CreateDraft}, readTools...)
			if _, e := authorize(d, da, tool, time.Now()); e != nil {
				t.Fatal("drafter denied read", e)
			}
			for name, change := range map[string]func(*mapping, *billing.Access){
				"excluded":      func(m *mapping, a *billing.Access) { m.tools = []string{billing.ListCustomers} },
				"verifier":      func(m *mapping, a *billing.Access) { m.phase = "verifying"; m.generation = 1 },
				"expired":       func(m *mapping, a *billing.Access) { m.expiry = time.Now().Add(-time.Second) },
				"wrong token":   func(m *mapping, a *billing.Access) { a.Capability = strings.Repeat("b", 64) },
				"wrong attempt": func(m *mapping, a *billing.Access) { a.AttemptID = "attempt-other" },
				"sealed":        func(m *mapping, a *billing.Access) { m.phase = "agent_sealed" },
				"reader+create": func(m *mapping, a *billing.Access) { m.tools = append(m.tools[:2], billing.CreateDraft) },
			} {
				m, a := readerMapping()
				change(&m, &a)
				if _, e := authorize(m, a, tool, time.Now()); e == nil {
					t.Fatalf("%s admitted", name)
				}
			}
		})
	}
	// A reader's full read ACL still cannot create.
	m, a := readerMapping()
	if _, e := authorize(m, a, billing.CreateDraft, time.Now()); e == nil {
		t.Fatal("reader created")
	}
	// The verifier phase stays scoped to its one create replay.
	m, a = valid()
	m.tools = append(m.tools, readTools...)
	m.phase, m.generation, m.verifier, m.agent = "verifying", 1, m.agent, nil
	m.scope, _ = json.Marshal(billing.Scope{InvoiceID: "INV-UNIT", IdempotencyKey: a.IdempotencyKey, OriginalRequestHash: strings.Repeat("0", 64)})
	for _, tool := range readTools {
		if _, e := authorize(m, a, tool, time.Now()); e == nil {
			t.Fatal("verifier read", tool)
		}
	}
}

// Denied read calls never reach application SQL and never run the tool body.
func TestReadDeniedBeforeApplicationSQL(t *testing.T) {
	for _, tool := range readTools {
		db, a := fixture()
		db.tx.m.tools = []string{billing.ListCustomers}
		args := map[string]string{billing.GetCustomer: `{"customer_id":"CUST-001"}`, billing.GetProject: `{"project_id":"P"}`, billing.GetTimesheet: `{"timesheet_id":"T"}`, billing.GetInvoice: `{"invoice_id":"I"}`}[tool]
		if args == "" {
			args = `{}`
		}
		out, e := (billing.Service{Repo: New(db)}).Call(context.Background(), a, tool, json.RawMessage(args))
		var be *billing.Error
		if out != nil || e == nil || !asError(e, &be) || be.Code != "authorization_denied" || db.tx.commits != 0 || db.tx.rollbacks != 1 {
			t.Fatalf("%s: %v %v", tool, out, e)
		}
		for _, q := range db.tx.queries {
			if strings.Contains(q, `"r_`) {
				t.Fatal("application SQL before authorization", tool)
			}
		}
	}
}

// readTx scripts application reads and records SQL and parameters. It models
// no PostgreSQL semantics; it checks query shape, typed parameters and mapping.
type readTx struct {
	*fakeTx
	rows   [][]any
	exists bool
	one    []any
	sql    []string
	params [][]any
}

func (tx *readTx) QueryRow(ctx context.Context, q string, args ...any) pgx.Row {
	if !strings.Contains(q, `"r_`) {
		return tx.fakeTx.QueryRow(ctx, q, args...)
	}
	tx.sql = append(tx.sql, q)
	tx.params = append(tx.params, args)
	return fakeRow{func(v ...any) error {
		if strings.HasPrefix(q, "SELECT EXISTS") {
			*v[0].(*bool) = tx.exists
			return nil
		}
		if tx.one == nil {
			return pgx.ErrNoRows
		}
		return assign(v, tx.one)
	}}
}
func (tx *readTx) Query(_ context.Context, q string, args ...any) (pgx.Rows, error) {
	tx.sql = append(tx.sql, q)
	tx.params = append(tx.params, args)
	return &readRows{data: tx.rows}, nil
}

type readRows struct {
	pgx.Rows
	data [][]any
	pos  int
}

func (r *readRows) Next() bool             { r.pos++; return r.pos <= len(r.data) }
func (r *readRows) Close()                 {}
func (r *readRows) Err() error             { return nil }
func (r *readRows) Scan(dest ...any) error { return assign(dest, r.data[r.pos-1]) }
func assign(dest []any, values []any) error {
	for i, value := range values {
		switch d := dest[i].(type) {
		case *string:
			*d = value.(string)
		case *bool:
			*d = value.(bool)
		case *int64:
			*d = value.(int64)
		case *int:
			*d = value.(int)
		case *time.Time:
			*d = value.(time.Time)
		default:
			panic("unexpected column")
		}
	}
	return nil
}

type readDB struct{ tx *readTx }

func (db readDB) BeginTx(context.Context, pgx.TxOptions) (pgx.Tx, error) { return db.tx, nil }

func readFixture(t *testing.T) (*readTx, billing.Service, billing.Access) {
	t.Helper()
	db, _ := fixture()
	m, a := readerMapping()
	db.tx.m = m
	tx := &readTx{fakeTx: db.tx}
	return tx, billing.Service{Repo: New(readDB{tx})}, a
}

func day(s string) time.Time { t, _ := time.Parse("2006-01-02", s); return t }

func TestReadQueriesShapeAndParameters(t *testing.T) {
	tx, s, a := readFixture(t)
	tx.rows = [][]any{{"TS-8B4D", "PRJ-7F3A", "SVC-CONSULT", day("2026-11-06"), int64(120), true}}
	out, e := s.Call(context.Background(), a, billing.ListTimesheets, json.RawMessage(`{"customer_id":"CUST-001","project_id":"PRJ-7F3A","date_from":"2026-11-06","date_to":"2026-11-06","limit":5}`))
	if e != nil || tx.commits != 1 {
		t.Fatal(e)
	}
	got := out.(billing.TimesheetListOutput)
	if len(got.Timesheets) != 1 || got.Timesheets[0].WorkDate != "2026-11-06" || got.NextCursor != nil {
		t.Fatalf("mapping %+v", got)
	}
	q := tx.sql[0]
	want := `SELECT t.timesheet_id,t.project_id,t.item_id,t.work_date,t.minutes,t.billable FROM "` + SchemaName(a.RunID) + `"."timesheets" t JOIN "` + SchemaName(a.RunID) + `"."projects" p ON p.project_id=t.project_id WHERE TRUE AND p.customer_id=$1 AND t.project_id=$2 AND t.work_date>=$3 AND t.work_date<=$4 ORDER BY t.timesheet_id LIMIT $5`
	if q != want {
		t.Fatalf("query\n%s\nwant\n%s", q, want)
	}
	p := tx.params[0]
	if p[0] != "CUST-001" || p[1] != "PRJ-7F3A" || p[2].(time.Time) != day("2026-11-06") || p[4] != 6 {
		t.Fatalf("params %v", p)
	}

	// Cursor continuation: existence in the same filtered set, then keyset.
	tx, s, a = readFixture(t)
	tx.rows = [][]any{{"PRJ-1", "CUST-001", "One", true}, {"PRJ-2", "CUST-001", "Two", true}}
	out, e = s.Call(context.Background(), a, billing.ListProjects, json.RawMessage(`{"customer_id":"CUST-001","limit":1}`))
	if e != nil {
		t.Fatal(e)
	}
	page := out.(billing.ProjectListOutput)
	if len(page.Projects) != 1 || page.NextCursor == nil {
		t.Fatalf("lookahead %+v", page)
	}
	if tx.sql[0] != `SELECT project_id,customer_id,name,active FROM "`+SchemaName(a.RunID)+`"."projects" WHERE active AND customer_id=$1 ORDER BY project_id LIMIT $2` {
		t.Fatal(tx.sql[0])
	}
	tx, s, a = readFixture(t)
	tx.exists = true
	tx.rows = [][]any{{"PRJ-2", "CUST-001", "Two", true}}
	out, e = s.Call(context.Background(), a, billing.ListProjects, json.RawMessage(`{"customer_id":"CUST-001","limit":1,"cursor":"`+*page.NextCursor+`"}`))
	if e != nil || out.(billing.ProjectListOutput).NextCursor != nil {
		t.Fatal(e, out)
	}
	if tx.sql[0] != `SELECT EXISTS (SELECT 1 FROM "`+SchemaName(a.RunID)+`"."projects" WHERE active AND customer_id=$1 AND project_id=$2)` || tx.params[0][1] != "PRJ-1" {
		t.Fatal(tx.sql[0], tx.params[0])
	}
	if !strings.HasSuffix(tx.sql[1], `WHERE active AND customer_id=$1 AND project_id>$2 ORDER BY project_id LIMIT $3`) || tx.params[1][1] != "PRJ-1" || tx.params[1][2] != 2 {
		t.Fatal(tx.sql[1], tx.params[1])
	}
	for _, q := range tx.sql {
		if strings.Contains(q, "PRJ-") || strings.Contains(q, "OFFSET") {
			t.Fatal("cursor text in SQL", q)
		}
	}
	// A cursor whose last ID left the filtered set is invalid, before the page query.
	tx, s, a = readFixture(t)
	tx.exists = false
	_, e = s.Call(context.Background(), a, billing.ListProjects, json.RawMessage(`{"customer_id":"CUST-001","limit":1,"cursor":"`+*page.NextCursor+`"}`))
	var be *billing.Error
	if !asError(e, &be) || be.Code != "invalid_arguments" || len(tx.sql) != 1 || tx.commits != 0 {
		t.Fatal(e, tx.sql)
	}

	tx, s, a = readFixture(t)
	created := time.Date(2026, 11, 7, 1, 2, 3, 0, time.UTC)
	tx.rows = [][]any{{"INV-A", "CUST-001", day("2026-11-07"), day("2026-11-21"), "USD", "draft", int64(25000), int64(0), int64(25000), created}}
	out, e = s.Call(context.Background(), a, billing.ListInvoices, json.RawMessage(`{"status":"draft","date_from":"2026-11-01"}`))
	if e != nil || out.(billing.InvoiceListOutput).Invoices[0].CreatedAt != "2026-11-07T01:02:03Z" {
		t.Fatal(e, out)
	}
	if !strings.HasSuffix(tx.sql[0], `"invoices" WHERE status='draft' AND invoice_date>=$1 ORDER BY invoice_id LIMIT $2`) || tx.params[0][1] != 51 {
		t.Fatal(tx.sql[0], tx.params[0])
	}
}

func TestExactReadsAndNotFound(t *testing.T) {
	for _, tc := range []struct {
		tool, args, table string
		one               []any
	}{
		{billing.GetCustomer, `{"customer_id":"CUST-001"}`, `"customers" WHERE customer_id=$1`, []any{"CUST-001", "Juniper Lantern Studio", false}},
		{billing.GetProject, `{"project_id":"PRJ-7F3A"}`, `"projects" WHERE project_id=$1`, []any{"PRJ-7F3A", "CUST-001", "Lantern Launch", true}},
		{billing.GetTimesheet, `{"timesheet_id":"TS-8B4D"}`, `"timesheets" t WHERE t.timesheet_id=$1`, []any{"TS-8B4D", "PRJ-7F3A", "SVC-CONSULT", day("2026-11-06"), int64(120), true}},
	} {
		t.Run(tc.tool, func(t *testing.T) {
			tx, s, a := readFixture(t)
			tx.one = tc.one
			out, e := s.Call(context.Background(), a, tc.tool, json.RawMessage(tc.args))
			if e != nil || out == nil || !strings.HasSuffix(tx.sql[0], tc.table) || tx.commits != 1 {
				t.Fatal(e, out, tx.sql)
			}
			tx, s, a = readFixture(t)
			out, e = s.Call(context.Background(), a, tc.tool, json.RawMessage(tc.args))
			var be *billing.Error
			if out != nil || !asError(e, &be) || be.Code != "not_found" || tx.commits != 0 {
				t.Fatal("missing record", e, out)
			}
		})
	}
	tx, s, a := readFixture(t)
	tx.one = []any{"INV-A", "CUST-001", day("2026-11-07"), day("2026-11-21"), "USD", "draft", int64(25000), int64(0), int64(25000), time.Date(2026, 11, 7, 0, 0, 0, 0, time.UTC)}
	tx.rows = [][]any{{"LINE-A", "INV-A", "SVC-CONSULT", int64(2), int64(12500), int64(25000), 1}}
	out, e := s.Call(context.Background(), a, billing.GetInvoice, json.RawMessage(`{"invoice_id":"INV-A"}`))
	if e != nil || len(out.(billing.DraftOutput).Lines) != 1 || !strings.HasSuffix(tx.sql[0], `WHERE invoice_id=$1 AND status='draft'`) || !strings.HasSuffix(tx.sql[1], `WHERE invoice_id=$1 ORDER BY line_number LIMIT 11`) {
		t.Fatal(e, out, tx.sql)
	}
	tx, s, a = readFixture(t)
	_, e = s.Call(context.Background(), a, billing.GetInvoice, json.RawMessage(`{"invoice_id":"INV-404"}`))
	var be *billing.Error
	if !asError(e, &be) || be.Code != "not_found" || len(tx.sql) != 1 {
		t.Fatal(e)
	}
}

func asError(e error, out **billing.Error) bool {
	b, ok := e.(*billing.Error)
	*out = b
	return ok
}
