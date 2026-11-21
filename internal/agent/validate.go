package agent

import (
	"bytes"
	_ "embed"
	"encoding/json"
	"errors"
	"fmt"
	"github.com/google/jsonschema-go/jsonschema"
	"io"
	"mcpbench/internal/ollama"
	"regexp"
	"strings"
	"sync"
	"time"
)

//go:embed schema.json
var schemaBytes []byte

//go:embed event-v2.schema.json
var eventV2SchemaBytes []byte

//go:embed schema-v3.json
var v3SchemaBytes []byte
var invalid = errors.New("invalid contract document")

// StrictJSON rejects duplicate keys, noninteger numeric lexical forms, invalid
// UTF-8/scalars, trailing values, and documents/nesting beyond the wire limits.
func StrictJSON(b []byte) (any, error) { return ollama.StrictJSON(b) }

var resolvedSchemas sync.Map

func Validate(kind string, b []byte) error {
	v, e := StrictJSON(b)
	if e != nil {
		return invalid
	}
	selected, cacheKey := schemaBytes, kind
	doc, _ := v.(map[string]any)
	switch {
	case kind == "Event" && doc != nil && doc["schema_version"] == float64(2):
		selected, cacheKey = eventV2SchemaBytes, "Event-v2"
	case (kind == "Event" || kind == "AgentRequest") && doc != nil && doc["schema_version"] == float64(3):
		selected, cacheKey = v3SchemaBytes, kind+"-v3"
	}
	cached, ok := resolvedSchemas.Load(cacheKey)
	if !ok {
		var root map[string]any
		if json.Unmarshal(selected, &root) != nil {
			return invalid
		}
		root["$ref"] = "#/$defs/" + kind
		raw, _ := json.Marshal(root)
		var s jsonschema.Schema
		if json.Unmarshal(raw, &s) != nil {
			return invalid
		}
		r, e := s.Resolve(nil)
		if e != nil {
			return fmt.Errorf("schema unavailable: %w", e)
		}
		resolvedSchemas.Store(cacheKey, r)
		cached = r
	}
	if cached.(*jsonschema.Resolved).Validate(v) != nil {
		return invalid
	}
	return nil
}
func Decode(kind string, b []byte, out any) error {
	if e := Validate(kind, b); e != nil {
		return e
	}
	return json.Unmarshal(b, out)
}

var businessID = regexp.MustCompile(`^[A-Z][A-Z0-9_-]{0,63}$`)

func ValidateArguments(name string, b []byte) error {
	d := json.NewDecoder(bytes.NewReader(b))
	d.UseNumber()
	for {
		t, e := d.Token()
		if e == io.EOF {
			break
		}
		if e != nil {
			return invalid
		}
		if n, ok := t.(json.Number); ok && strings.ContainsAny(string(n), ".eE") {
			return invalid
		}
	}
	kind := "EmptyArgs"
	if name == "billing_create_draft_invoice" {
		kind = "CreateDraftArgs"
	} else if readArgs[name] != "" {
		return validateReadArguments(readArgs[name], b)
	} else if name != "billing_list_customers" && name != "billing_list_items" {
		return invalid
	}
	if e := Validate(kind, b); e != nil {
		return e
	}
	if kind == "EmptyArgs" {
		return nil
	}
	var a struct {
		CustomerID  string `json:"customer_id"`
		InvoiceDate string `json:"invoice_date"`
		DueDate     string `json:"due_date"`
		Lines       []struct {
			ItemID   string `json:"item_id"`
			Quantity int    `json:"quantity"`
		} `json:"lines"`
	}
	if json.Unmarshal(b, &a) != nil {
		return invalid
	}
	i, e := time.Parse("2006-01-02", a.InvoiceDate)
	if e != nil || i.Year() < 1 {
		return invalid
	}
	due, e := time.Parse("2006-01-02", a.DueDate)
	if e != nil || due.Year() < 1 || due.Before(i) || !businessID.MatchString(a.CustomerID) {
		return invalid
	}
	seen := map[string]bool{}
	for _, l := range a.Lines {
		if seen[l.ItemID] || !businessID.MatchString(l.ItemID) {
			return invalid
		}
		seen[l.ItemID] = true
	}
	return nil
}

// readArgs maps the seven frozen read-only tools to their catalog input_ref.
var readArgs = map[string]string{
	"billing_get_customer":    "GetCustomerArgs",
	"billing_list_projects":   "ListProjectsArgs",
	"billing_get_project":     "GetProjectArgs",
	"billing_list_timesheets": "ListTimesheetsArgs",
	"billing_get_timesheet":   "GetTimesheetArgs",
	"billing_list_invoices":   "ListInvoicesArgs",
	"billing_get_invoice":     "GetInvoiceArgs",
}

// validateReadArguments applies the frozen schema, then real calendar dates and
// the contract's inclusive range rule (date_to may not precede date_from).
func validateReadArguments(kind string, b []byte) error {
	if e := Validate(kind, b); e != nil {
		return e
	}
	var a struct {
		DateFrom *string `json:"date_from"`
		DateTo   *string `json:"date_to"`
	}
	if json.Unmarshal(b, &a) != nil {
		return invalid
	}
	for _, d := range []*string{a.DateFrom, a.DateTo} {
		if d != nil && !validCalendar(time.DateOnly, *d) {
			return invalid
		}
	}
	if a.DateFrom != nil && a.DateTo != nil && *a.DateTo < *a.DateFrom {
		return invalid
	}
	return nil
}
func validateAuth(a AuthInput, run, attempt, mode string) error {
	b, _ := json.Marshal(a)
	if Validate("AuthInput", b) != nil || a.RunID != run || a.AttemptID != attempt || a.Mode != mode {
		return invalid
	}
	return nil
}
