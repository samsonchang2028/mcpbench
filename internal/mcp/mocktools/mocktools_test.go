package mocktools_test

import (
	"encoding/json"
	"errors"
	"testing"

	"mcpbench/internal/mcp/mocktools"
)

const schema = `{"type":"object","properties":{"limit":{"type":"integer","minimum":1}},"additionalProperties":false}`

func tools() []mocktools.Tool {
	return []mocktools.Tool{
		{ID: "billing_list_customers", Permission: "billing:read", InputSchema: json.RawMessage(schema)},
		{ID: "ledger_list_entries", Permission: "billing:read", InputSchema: json.RawMessage(schema)},
		{ID: "ledger_post_entry", Permission: "billing:draft", InputSchema: json.RawMessage(schema)},
	}
}

var real = map[string]bool{"billing_list_customers": true}

func file(specs ...mocktools.Spec) mocktools.File {
	return mocktools.File{CatalogID: "c", CatalogSHA256: "ab", Kind: mocktools.Kind, SchemaVersion: mocktools.SchemaVersion, Tools: specs}
}

func readSpec() mocktools.Spec {
	return mocktools.Spec{ID: "ledger_list_entries", Mode: mocktools.ModeFixedResult, Permission: "billing:read",
		ReadOnly: true, Result: json.RawMessage(`{"entries":[]}`), SideEffects: mocktools.SideEffectsNone}
}

func draftSpec() mocktools.Spec {
	return mocktools.Spec{ID: "ledger_post_entry", Mode: mocktools.ModeMockError, Permission: "billing:draft",
		ReadOnly: true, SideEffects: mocktools.SideEffectsNone}
}

func registry(t *testing.T) *mocktools.Registry {
	t.Helper()
	r, err := mocktools.New(file(readSpec(), draftSpec()), tools(), real)
	if err != nil {
		t.Fatal(err)
	}
	return r
}

func code(t *testing.T, err error) string {
	t.Helper()
	var e *mocktools.Error
	if !errors.As(err, &e) {
		t.Fatalf("want *mocktools.Error, got %v", err)
	}
	return e.Code
}

func TestNewRejectsUnsafeOrMismatchedSpecs(t *testing.T) {
	cases := map[string]func() mocktools.File{
		"not read-only":       func() mocktools.File { s := readSpec(); s.ReadOnly = false; return file(s, draftSpec()) },
		"side effects":        func() mocktools.File { s := readSpec(); s.SideEffects = "writes"; return file(s, draftSpec()) },
		"permission mismatch": func() mocktools.File { s := readSpec(); s.Permission = "billing:draft"; return file(s, draftSpec()) },
		"mocks a real tool": func() mocktools.File {
			s := readSpec()
			s.ID = "billing_list_customers"
			return file(s, readSpec(), draftSpec())
		},
		"unknown catalog tool": func() mocktools.File {
			s := readSpec()
			s.ID = "ledger_absent"
			return file(s, readSpec(), draftSpec())
		},
		"missing mock":          func() mocktools.File { return file(readSpec()) },
		"duplicate mock":        func() mocktools.File { return file(readSpec(), readSpec(), draftSpec()) },
		"error mock has result": func() mocktools.File { s := draftSpec(); s.Result = json.RawMessage(`{}`); return file(readSpec(), s) },
		"fixed without result":  func() mocktools.File { s := readSpec(); s.Result = nil; return file(s, draftSpec()) },
		"unknown mode":          func() mocktools.File { s := readSpec(); s.Mode = "proxy"; return file(s, draftSpec()) },
		"no catalog hash":       func() mocktools.File { f := file(readSpec(), draftSpec()); f.CatalogSHA256 = ""; return f },
	}
	for name, mk := range cases {
		if _, err := mocktools.New(mk(), tools(), real); !errors.Is(err, mocktools.ErrInvalid) {
			t.Errorf("%s: want ErrInvalid, got %v", name, err)
		}
	}
}

func TestCallAuthorizesBeforeValidating(t *testing.T) {
	r := registry(t)
	// Denied even with malformed arguments: the grant check runs first.
	if _, err := r.Call([]string{"billing:read"}, "ledger_post_entry", json.RawMessage(`not json`)); code(t, err) != "authorization_denied" {
		t.Fatalf("want authorization_denied, got %v", err)
	}
	if _, err := r.Call(nil, "ledger_list_entries", json.RawMessage(`{}`)); code(t, err) != "authorization_denied" {
		t.Fatalf("no grants: want authorization_denied, got %v", err)
	}
	if _, err := r.Call([]string{"billing:read"}, "billing_list_customers", json.RawMessage(`{}`)); !errors.Is(err, mocktools.ErrUnknownTool) {
		t.Fatalf("real tool must not be served by mocks, got %v", err)
	}
}

func TestCallValidatesArgumentsAgainstSchema(t *testing.T) {
	r := registry(t)
	for _, args := range []string{``, `[]`, `null`, `{"limit":0}`, `{"extra":1}`, `{} {}`} {
		if _, err := r.Call([]string{"billing:read"}, "ledger_list_entries", json.RawMessage(args)); code(t, err) != "invalid_arguments" {
			t.Errorf("args %q: want invalid_arguments, got %v", args, err)
		}
	}
}

func TestCallResultsAreFixedAndIsolated(t *testing.T) {
	r := registry(t)
	grants := []string{"billing:read", "billing:draft"}
	a, err := r.Call(grants, "ledger_list_entries", json.RawMessage(`{"limit":2}`))
	if err != nil || string(a) != `{"entries":[]}` {
		t.Fatalf("got %s, %v", a, err)
	}
	a[0] = 'X'
	b, _ := r.Call(grants, "ledger_list_entries", json.RawMessage(`{}`))
	if string(b) != `{"entries":[]}` {
		t.Fatal("caller mutation leaked into the registry")
	}
	if _, err := r.Call(grants, "ledger_post_entry", json.RawMessage(`{}`)); code(t, err) != mocktools.ErrorCode {
		t.Fatalf("draft-permission mock must return %s, got %v", mocktools.ErrorCode, err)
	}
}

func TestParseAcceptsOnlyCanonicalBytes(t *testing.T) {
	raw, err := mocktools.Encode(file(draftSpec(), readSpec()))
	if err != nil {
		t.Fatal(err)
	}
	if _, err := mocktools.Parse(raw); err != nil {
		t.Fatal(err)
	}
	if _, err := mocktools.Parse(append([]byte(" "), raw...)); !errors.Is(err, mocktools.ErrInvalid) {
		t.Fatal("non-canonical bytes accepted")
	}
}
