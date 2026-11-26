package retrieval_test

import (
	"bytes"
	"context"
	"encoding/json"
	"os"
	"reflect"
	"testing"

	"mcpbench/internal/retrieval"
	"mcpbench/internal/retrieval/retrievaltest"
)

func TestFullContextContract(t *testing.T) {
	retrievaltest.Run(t, retrievaltest.Subject{New: func() retrieval.Selector { return retrieval.FullContextSelector{} }})
}

// A deliberately broken index-backed selector proves the harness rejects a
// silent full-context fallback when its index is missing.
type fallback struct{}

func (fallback) Strategy() string { return retrieval.SemanticTopK }
func (fallback) Select(ctx context.Context, r retrieval.Request) (retrieval.Selection, error) {
	s, err := retrieval.FullContextSelector{}.Select(ctx, r)
	s.Trace.Strategy = retrieval.SemanticTopK
	return s, err
}

func TestHarnessRejectsSilentFallback(t *testing.T) {
	if retrievaltest.CheckMissingIndex(context.Background(), fallback{}) == nil {
		t.Fatal("silent full-context fallback passed the missing-index contract")
	}
}

func TestFixtureMatchesFrozenCatalog(t *testing.T) {
	raw, err := os.ReadFile("../../contracts/v1/catalog.json")
	if err != nil {
		t.Fatal(err)
	}
	var cat struct {
		Tools []struct{ Name, Description, Domain, Permission string } `json:"tools"`
	}
	if err := json.Unmarshal(raw, &cat); err != nil {
		t.Fatal(err)
	}
	fixture := retrievaltest.Catalog().Tools
	if len(fixture) != len(cat.Tools) {
		t.Fatal("tool count")
	}
	for i, c := range cat.Tools {
		f := fixture[i]
		if f.ID != c.Name || f.Description != c.Description || f.Domain != c.Domain || f.Permission != c.Permission {
			t.Fatalf("fixture tool %d differs from contracts/v1/catalog.json", i)
		}
	}
}

func TestSelectionTraceExampleMatchesFullContext(t *testing.T) {
	raw, err := os.ReadFile("../../contracts/retrieval/v1/selection-trace.example.json")
	if err != nil {
		t.Fatal(err)
	}
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.DisallowUnknownFields()
	var want retrieval.CostTrace
	if err := dec.Decode(&want); err != nil {
		t.Fatal(err)
	}
	got, err := retrieval.FullContextSelector{}.Select(context.Background(), retrievaltest.Request(retrievaltest.Reader()))
	if err != nil {
		t.Fatal(err)
	}
	got.Trace.DurationUS = 0
	if !reflect.DeepEqual(got.Trace, want) {
		t.Fatalf("trace\n got %+v\nwant %+v", got.Trace, want)
	}
}

func TestRankTieBreakByToolID(t *testing.T) {
	tools := []retrieval.Tool{{ID: "c"}, {ID: "a"}, {ID: "b"}, {ID: "d"}}
	got, scores := retrieval.Rank(tools, []float64{0.5, 0.5, 0.9, 0.5})
	ids := []string{}
	for _, t := range got {
		ids = append(ids, t.ID)
	}
	if !reflect.DeepEqual(ids, []string{"b", "a", "c", "d"}) || !reflect.DeepEqual(scores, []float64{0.9, 0.5, 0.5, 0.5}) {
		t.Fatalf("rank %v %v", ids, scores)
	}
}

func TestToolDocument(t *testing.T) {
	doc, err := retrieval.ToolDocument(retrievaltest.Catalog().Tools[6])
	if err != nil || doc != "billing_list_timesheets\ntimesheets\nList fictional timesheets.\ndate_from date_to project_id" {
		t.Fatalf("%q %v", doc, err)
	}
}

func TestFailureCodes(t *testing.T) {
	for err, code := range map[error]string{retrieval.ErrMissingIndex: "retrieval_unavailable", retrieval.ErrStaleIndex: "index_stale", retrieval.ErrBudget: "budget_exhausted"} {
		if retrieval.FailureCode(err) != code {
			t.Fatal(err)
		}
	}
}

func TestFullContextDoesNotTruncateLargeSchemas(t *testing.T) {
	req := retrievaltest.Request(retrievaltest.Drafter())
	big := append([]byte(`{"type":"object","description":"`), bytes.Repeat([]byte("x"), 1<<20)...)
	req.Catalog.Tools[0].InputSchema = append(big, []byte(`"}`)...)
	got, err := retrieval.FullContextSelector{}.Select(context.Background(), req)
	if err != nil || len(got.Tools) != 10 {
		t.Fatalf("select: %v", err)
	}
	for _, tool := range got.Tools {
		if tool.ID == req.Catalog.Tools[0].ID && !bytes.Equal(tool.InputSchema, req.Catalog.Tools[0].InputSchema) {
			t.Fatal("large schema altered")
		}
	}
}

// T049: the trusted run protocol is recorded in the trace; "" is v1 and an
// unknown protocol is an invalid request.
func TestRequestProtocolRecordedInTrace(t *testing.T) {
	req := retrieval.Request{Query: "q", Catalog: retrievaltest.Catalog(),
		Principal: retrieval.Principal{ID: "p", Grants: []string{"billing:read"}}}
	for _, c := range []struct{ in, want string }{{"", retrieval.ProtocolID}, {retrieval.ProtocolID, retrieval.ProtocolID}, {retrieval.ProtocolV2ID, retrieval.ProtocolV2ID}} {
		req.Protocol = c.in
		s, err := retrieval.FullContextSelector{}.Select(context.Background(), req)
		if err != nil || s.Trace.ProtocolID != c.want {
			t.Fatalf("protocol %q: %v %q", c.in, err, s.Trace.ProtocolID)
		}
	}
	req.Protocol = "mcpbench-retrieval-v9"
	if _, err := (retrieval.FullContextSelector{}).Select(context.Background(), req); err == nil {
		t.Fatal("unknown protocol accepted")
	}
}
