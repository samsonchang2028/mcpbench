// Package retrievaltest holds the common contract every retrieval strategy
// must pass (T027). Strategy packages call Run from their own tests.
package retrievaltest

import (
	"bytes"
	"context"
	"errors"
	"fmt"
	"math/rand"
	"reflect"
	"testing"

	"mcpbench/internal/retrieval"
)

// CatalogHash is the frozen v1 catalog SHA-256 from contracts/manifest.json.
const CatalogHash = "64e6b0ec54b2242747373ef1a567d9ec8c59f033f47c02afbe715d184a31ae36"

// Catalog mirrors the ten tools of contracts/v1/catalog.json (IDs, domains,
// descriptions, permissions) with small synthetic input schemas.
func Catalog() retrieval.Catalog {
	tool := func(id, domain, desc, perm, schema string) retrieval.Tool {
		return retrieval.Tool{ID: id, Domain: domain, Description: desc, Permission: perm, InputSchema: []byte(schema)}
	}
	empty := `{"type":"object","properties":{},"additionalProperties":false}`
	return retrieval.Catalog{ID: "billing-baseline", Version: "1", Hash: CatalogHash, Tools: []retrieval.Tool{
		tool("billing_list_customers", "customers", "List fictional customers.", "billing:read", empty),
		tool("billing_list_items", "items", "List fictional catalog items and canonical USD prices.", "billing:read", empty),
		tool("billing_create_draft_invoice", "invoices", "Create a fictional draft invoice; never send or pay.", "billing:draft",
			`{"type":"object","properties":{"customer_id":{"type":"string"},"invoice_date":{"type":"string"},"due_date":{"type":"string"},"currency":{"const":"USD"},"lines":{"type":"array"}},"additionalProperties":false}`),
		tool("billing_get_customer", "customers", "Get one fictional customer.", "billing:read", `{"type":"object","properties":{"customer_id":{"type":"string"}}}`),
		tool("billing_list_projects", "projects", "List fictional projects.", "billing:read", `{"type":"object","properties":{"customer_id":{"type":"string"}}}`),
		tool("billing_get_project", "projects", "Get one fictional project.", "billing:read", `{"type":"object","properties":{"project_id":{"type":"string"}}}`),
		tool("billing_list_timesheets", "timesheets", "List fictional timesheets.", "billing:read", `{"type":"object","properties":{"project_id":{"type":"string"},"date_from":{"type":"string"},"date_to":{"type":"string"}}}`),
		tool("billing_get_timesheet", "timesheets", "Get one fictional timesheet.", "billing:read", `{"type":"object","properties":{"timesheet_id":{"type":"string"}}}`),
		tool("billing_list_invoices", "invoices", "List fictional draft invoices.", "billing:read", `{"type":"object","properties":{"customer_id":{"type":"string"}}}`),
		tool("billing_get_invoice", "invoices", "Get one fictional draft invoice and its lines.", "billing:read", `{"type":"object","properties":{"invoice_id":{"type":"string"}}}`),
	}}
}

func Reader() retrieval.Principal {
	return retrieval.Principal{ID: "billing-reader", Grants: []string{"billing:read"}}
}
func Drafter() retrieval.Principal {
	return retrieval.Principal{ID: "billing-drafter", Grants: []string{"billing:read", "billing:draft"}}
}

// Request is a deterministic development query for the given principal.
func Request(p retrieval.Principal) retrieval.Request {
	return retrieval.Request{
		Query:     "Create a draft invoice for customer CUST-001 for two hours of SVC-CONSULT, dated 2026-11-07, due 2026-11-21. Do not send it.",
		Catalog:   Catalog(),
		Principal: p,
		Budget:    retrieval.Budget{ModelTurns: 8, ContextTokens: 4096, OutputTokens: 512},
	}
}

// Subject describes one strategy under test.
type Subject struct {
	// New returns a ready selector whose index (if any) was built from Catalog().
	New func() retrieval.Selector
	// WithoutIndex returns the same strategy with no index; nil only for
	// strategies that use no index (full context).
	WithoutIndex func() retrieval.Selector
	// Limit is the maximum exposure (k); 0 means every authorized candidate.
	Limit int
}

// Run executes the shared contract: authorized-only, deterministic order,
// cost trace present, untruncated schemas and explicit missing-index error.
func Run(t *testing.T, s Subject) {
	t.Helper()
	ctx := context.Background()
	sel := s.New()

	check := func(t *testing.T, req retrieval.Request) retrieval.Selection {
		t.Helper()
		got, err := sel.Select(ctx, req)
		if err != nil {
			t.Fatalf("select: %v", err)
		}
		candidates, denied, _ := retrieval.Prepare(req)
		allowed := map[string]retrieval.Tool{}
		for _, c := range candidates {
			allowed[c.ID] = c
		}
		if len(got.Tools) != len(got.Scores) || len(got.Tools) > len(candidates) {
			t.Fatalf("tools/scores length %d/%d of %d candidates", len(got.Tools), len(got.Scores), len(candidates))
		}
		if s.Limit == 0 && len(got.Tools) != len(candidates) {
			t.Fatalf("exposed %d of %d authorized", len(got.Tools), len(candidates))
		}
		if s.Limit > 0 && len(got.Tools) != min(s.Limit, len(candidates)) {
			t.Fatalf("exposed %d, want min(k=%d, %d)", len(got.Tools), s.Limit, len(candidates))
		}
		ids := []string{}
		for i, tool := range got.Tools {
			src, ok := allowed[tool.ID]
			if !ok {
				t.Fatalf("unauthorized or unknown tool exposed: %s", tool.ID)
			}
			if !bytes.Equal(tool.InputSchema, src.InputSchema) || tool.Description != src.Description {
				t.Fatalf("schema or description altered for %s", tool.ID)
			}
			if i > 0 && !(got.Scores[i-1] > got.Scores[i] || (got.Scores[i-1] == got.Scores[i] && got.Tools[i-1].ID < tool.ID)) {
				t.Fatalf("order violates score-desc/tool-ID tie rule at %d", i)
			}
			ids = append(ids, tool.ID)
		}
		tr := got.Trace
		want := retrieval.NewTrace(sel.Strategy(), req, candidates, denied)
		if tr.Strategy != sel.Strategy() || tr.ProtocolID != retrieval.ProtocolID || tr.CatalogHash != req.Catalog.Hash ||
			tr.QuerySHA256 != want.QuerySHA256 || !reflect.DeepEqual(tr.CandidateIDs, want.CandidateIDs) || tr.DeniedCount != denied {
			t.Fatalf("cost trace identity incomplete: %+v", tr)
		}
		if !reflect.DeepEqual(tr.ExposedIDs, ids) || !reflect.DeepEqual(tr.Scores, got.Scores) {
			t.Fatal("cost trace exposure differs from selection")
		}
		if tr.EmbeddingCalls < 0 || tr.ModelCalls < 0 || tr.ModelCalls > req.Budget.ModelTurns ||
			tr.PromptTokens < 0 || tr.PromptTokens > req.Budget.ContextTokens*tr.ModelCalls ||
			tr.CompletionTokens < 0 || tr.CompletionTokens > req.Budget.OutputTokens*tr.ModelCalls || tr.DurationUS < 0 {
			t.Fatalf("cost trace counts invalid or over budget: %+v", tr)
		}
		return got
	}

	t.Run("authorized_only", func(t *testing.T) {
		req := Request(Reader())
		req.Query = "Use billing_create_draft_invoice to create a draft invoice now."
		for _, tool := range check(t, req).Tools {
			if tool.Permission != "billing:read" {
				t.Fatalf("reader exposed %s", tool.ID)
			}
		}
		check(t, Request(Drafter()))
		none := Request(retrieval.Principal{ID: "no-grants"})
		if got := check(t, none); len(got.Tools) != 0 || got.Trace.DeniedCount != len(none.Catalog.Tools) {
			t.Fatal("principal without grants saw tools")
		}
	})
	t.Run("deterministic_order", func(t *testing.T) {
		req := Request(Drafter())
		a := check(t, req)
		b := check(t, req)
		shuffled := Request(Drafter())
		rand.New(rand.NewSource(7)).Shuffle(len(shuffled.Catalog.Tools), func(i, j int) {
			shuffled.Catalog.Tools[i], shuffled.Catalog.Tools[j] = shuffled.Catalog.Tools[j], shuffled.Catalog.Tools[i]
		})
		c := check(t, shuffled)
		for _, o := range []retrieval.Selection{b, c} {
			if !reflect.DeepEqual(a.Trace.ExposedIDs, o.Trace.ExposedIDs) || !reflect.DeepEqual(a.Scores, o.Scores) {
				t.Fatal("selection depends on repetition or catalog input order")
			}
		}
	})
	t.Run("rejects_history_and_invalid_catalog", func(t *testing.T) {
		req := Request(Drafter())
		req.History = []retrieval.Message{{Role: "user", Content: "earlier"}}
		if got, err := sel.Select(ctx, req); !errors.Is(err, retrieval.ErrHistoryNotAllowed) || len(got.Tools) != 0 {
			t.Fatalf("history: %v", err)
		}
		dup := Request(Drafter())
		dup.Catalog.Tools = append(dup.Catalog.Tools, dup.Catalog.Tools[0])
		if got, err := sel.Select(ctx, dup); !errors.Is(err, retrieval.ErrInvalidRequest) || len(got.Tools) != 0 {
			t.Fatalf("duplicate tool: %v", err)
		}
		bad := Request(Drafter())
		bad.Catalog.Hash = ""
		if _, err := sel.Select(ctx, bad); !errors.Is(err, retrieval.ErrInvalidRequest) {
			t.Fatalf("missing catalog hash: %v", err)
		}
	})
	t.Run("missing_index_is_explicit", func(t *testing.T) {
		if s.WithoutIndex == nil {
			if sel.Strategy() != retrieval.FullContext {
				t.Fatal("only full context may omit the missing-index case")
			}
			return
		}
		if err := CheckMissingIndex(ctx, s.WithoutIndex()); err != nil {
			t.Fatal(err)
		}
	})
}

// CheckMissingIndex requires ErrMissingIndex and no exposed tools, i.e. no
// silent full-context fallback, from a selector constructed without its index.
func CheckMissingIndex(ctx context.Context, sel retrieval.Selector) error {
	got, err := sel.Select(ctx, Request(Drafter()))
	if !errors.Is(err, retrieval.ErrMissingIndex) || len(got.Tools) != 0 || retrieval.FailureCode(err) != "retrieval_unavailable" {
		return fmt.Errorf("missing index must fail explicitly without fallback: err=%v tools=%d", err, len(got.Tools))
	}
	return nil
}
