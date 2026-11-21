package hierarchical

import (
	"context"
	"os"
	"testing"

	"mcpbench/internal/retrieval"
	"mcpbench/internal/retrieval/embed"
	"mcpbench/internal/retrieval/index"
)

// The committed production index serves stored development queries through its
// lookup-only query embedder; an unseen query is index_stale with no fallback.
// Routing precedes the query embedding (frozen order), so the unseen query is
// detected after the one routing call, which stays charged in the trace.
func TestProductionIndexUnseenQueryIsStaleNoFallback(t *testing.T) {
	raw, err := os.ReadFile("../../../catalog/v1/ten-tool.snapshot.json")
	if err != nil {
		t.Fatal(err)
	}
	_, c, err := index.ParseSnapshot(raw, index.Limits{})
	if err != nil {
		t.Fatal(err)
	}
	idx, err := index.Load("../../../catalog/v1/ten-tool.prod-index.json", c.Hash, embed.Production())
	if err != nil {
		t.Fatal(err)
	}
	qe, err := idx.QueryEmbedder()
	if err != nil {
		t.Fatal(err)
	}
	r := &scripted{resp: call("invoices")}
	s, err := New(Config{Index: idx, Embedder: qe, Router: r, K: PrimaryK})
	if err != nil {
		t.Fatal(err)
	}
	req := func(q string) retrieval.Request {
		return retrieval.Request{Query: q, Catalog: c,
			Principal: retrieval.Principal{ID: "billing-drafter", Grants: []string{"billing:read", "billing:draft"}},
			Budget:    retrieval.Budget{ModelTurns: 8, ContextTokens: 8192, OutputTokens: 1024}}
	}
	sel, rt, err := s.SelectRouted(context.Background(), req("Create a draft invoice for customer CUST-002. Do not send it."))
	if retrieval.FailureCode(err) != "index_stale" || len(sel.Tools) != 0 || len(sel.Trace.ExposedIDs) != 0 ||
		rt.Outcome != OutcomeEmbeddingFail || sel.Trace.ModelCalls != 1 || r.calls != 1 {
		t.Fatalf("unseen query: %v %+v %+v", err, sel, rt)
	}
	stored := "Create a draft invoice for customer CUST-001 for two hours of SVC-CONSULT, dated 2026-11-07, due 2026-11-21. Do not send it."
	sel, err = s.Select(context.Background(), req(stored))
	if err != nil || len(sel.Tools) == 0 || sel.Tools[0].ID != "billing_create_draft_invoice" {
		t.Fatalf("stored query: %v %+v", err, sel.Trace.ExposedIDs)
	}
}
