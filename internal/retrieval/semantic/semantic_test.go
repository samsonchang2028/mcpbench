package semantic

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"math"
	"math/rand"
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"testing"

	"mcpbench/internal/retrieval"
	"mcpbench/internal/retrieval/embed"
	"mcpbench/internal/retrieval/index"
	"mcpbench/internal/retrieval/retrievaltest"
)

var ctx = context.Background()

const (
	snapshotPath = "../../../catalog/v1/ten-tool.snapshot.json"
	devIndexPath = "../../../catalog/v1/ten-tool.dev-index.json"
	devIndexSHA  = "6fb1b38c37cee10a6d689471ca8776f5ce30cd19a56b12134359f111625716de"
)

func mustNew(t *testing.T, idx *index.Index, e embed.Embedder, k int) *Selector {
	t.Helper()
	s, err := New(idx, e, Config{K: k})
	if err != nil {
		t.Fatal(err)
	}
	return s
}

func contractIndex(t *testing.T) *index.Index {
	t.Helper()
	idx, err := index.Build(ctx, retrievaltest.Catalog(), embed.Dev{}, index.Limits{})
	if err != nil {
		t.Fatal(err)
	}
	return idx
}

// committed loads the committed catalog/v1 snapshot and dev index.
func committed(t *testing.T) (retrieval.Catalog, *index.Index) {
	t.Helper()
	raw, err := os.ReadFile(snapshotPath)
	if err != nil {
		t.Fatal(err)
	}
	_, c, err := index.ParseSnapshot(raw, index.Limits{})
	if err != nil {
		t.Fatal(err)
	}
	idx, err := index.Load(devIndexPath, c.Hash, embed.Dev{}.Identity())
	if err != nil {
		t.Fatal(err)
	}
	if idx.SHA256() != devIndexSHA {
		t.Fatalf("committed index sha %s", idx.SHA256())
	}
	return c, idx
}

// missing returns the real result of loading an absent index file.
func missing(t *testing.T) *index.Index {
	t.Helper()
	idx, err := index.Load(filepath.Join(t.TempDir(), "absent.json"), retrievaltest.CatalogHash, embed.Dev{}.Identity())
	if !errors.Is(err, retrieval.ErrMissingIndex) || idx != nil {
		t.Fatalf("load absent index: %v", err)
	}
	return idx
}

func TestContract(t *testing.T) {
	idx := contractIndex(t)
	for _, k := range KGrid {
		t.Run(fmt.Sprintf("k%d", k), func(t *testing.T) {
			retrievaltest.Run(t, retrievaltest.Subject{
				New:          func() retrieval.Selector { return mustNew(t, idx, embed.Dev{}, k) },
				WithoutIndex: func() retrieval.Selector { return mustNew(t, missing(t), embed.Dev{}, k) },
				Limit:        k,
			})
		})
	}
	if err := retrievaltest.CheckMissingIndex(ctx, mustNew(t, missing(t), embed.Dev{}, PrimaryK)); err != nil {
		t.Fatal(err)
	}
}

func TestConfigMatchesProtocol(t *testing.T) {
	raw, err := os.ReadFile("../../../contracts/retrieval/v1/protocol.json")
	if err != nil {
		t.Fatal(err)
	}
	var p struct {
		Strategies []string `json:"strategies"`
		K          struct {
			Grid    []int `json:"grid"`
			Primary int   `json:"primary"`
		} `json:"k"`
	}
	if err := json.Unmarshal(raw, &p); err != nil {
		t.Fatal(err)
	}
	if !reflect.DeepEqual(p.K.Grid, KGrid[:]) || p.K.Primary != PrimaryK || p.Strategies[1] != retrieval.SemanticTopK {
		t.Fatalf("protocol k %v/%d strategies %v", p.K.Grid, p.K.Primary, p.Strategies)
	}
	s := mustNew(t, nil, embed.Dev{}, PrimaryK)
	if s.Strategy() != "semantic_top_k" || s.K() != 5 {
		t.Fatal("strategy identity")
	}
	for _, k := range []int{-1, 0, 1, 4, 6, 9, 11, 1000} {
		if _, err := New(nil, embed.Dev{}, Config{K: k}); !errors.Is(err, ErrConfig) {
			t.Fatalf("k=%d accepted", k)
		}
	}
	if _, err := New(nil, nil, Config{K: 5}); !errors.Is(err, ErrConfig) {
		t.Fatal("nil embedder accepted")
	}
}

type ranked struct {
	id    string
	score float64
}

// Frozen rankings of the committed catalog/v1 dev index (lexical dev embedder,
// not a semantic finding). Each score is also recomputed independently below.
var fixtures = []struct {
	name   string
	query  string
	grants []string
	k      int
	want   []ranked
}{
	{"draft_invoice_drafter_k5", retrievaltest.Request(retrievaltest.Drafter()).Query, []string{"billing:read", "billing:draft"}, 5, []ranked{
		{"billing_create_draft_invoice", 0.27427675845614324},
		{"billing_get_customer", 0.21156360100213842},
		{"billing_list_invoices", 0.2098778083914507},
		{"billing_list_customers", 0.18330330500570974},
		{"billing_list_projects", 0.16395146019725776},
	}},
	{"draft_invoice_reader_k5", retrievaltest.Request(retrievaltest.Drafter()).Query, []string{"billing:read"}, 5, []ranked{
		{"billing_get_customer", 0.21156360100213842},
		{"billing_list_invoices", 0.2098778083914507},
		{"billing_list_customers", 0.18330330500570974},
		{"billing_list_projects", 0.16395146019725776},
		{"billing_list_timesheets", 0.14345052342350947},
	}},
	{"timesheets_k3", "Which timesheets were logged for project PRJ-7 last week?", []string{"billing:read"}, 3, []ranked{
		{"billing_list_timesheets", 0.33900789565502193},
		{"billing_list_projects", 0.28782483780053097},
		{"billing_get_project", 0.27504098416018724},
	}},
	{"items_k5", "Look up the canonical price of catalog items", []string{"billing:read", "billing:draft"}, 5, []ranked{
		{"billing_list_items", 0.53982456362754183},
		{"billing_list_invoices", 0.074270818309243536},
		{"billing_get_project", 0.068761416417252891},
		{"billing_get_timesheet", 0.062513567784811944},
		{"billing_get_invoice", 0.046714183586705156},
	}},
}

func TestFrozenRankingCommittedIndex(t *testing.T) {
	c, idx := committed(t)
	byID := map[string]retrieval.Tool{}
	for _, tool := range c.Tools {
		byID[tool.ID] = tool
	}
	for _, f := range fixtures {
		t.Run(f.name, func(t *testing.T) {
			s := mustNew(t, idx, embed.Dev{}, f.k)
			req := retrieval.Request{Query: f.query, Catalog: c, Principal: retrieval.Principal{ID: "p", Grants: f.grants}}
			got, err := s.Select(ctx, req)
			if err != nil {
				t.Fatal(err)
			}
			if len(got.Tools) != len(f.want) {
				t.Fatalf("exposed %v", got.Trace.ExposedIDs)
			}
			q, _ := embed.Dev{}.Embed(ctx, []string{f.query})
			for i, w := range f.want {
				if got.Tools[i].ID != w.id || math.Abs(got.Scores[i]-w.score) > 1e-12 {
					t.Fatalf("rank %d: got %s %.17g want %s %.17g", i, got.Tools[i].ID, got.Scores[i], w.id, w.score)
				}
				// Independent check: cosine of freshly embedded frozen tool document.
				doc, _ := retrieval.ToolDocument(byID[w.id])
				v, _ := embed.Dev{}.Embed(ctx, []string{doc})
				if math.Abs(embed.Cosine(q[0], v[0])-w.score) > 1e-12 {
					t.Fatalf("%s: index score differs from recomputed cosine", w.id)
				}
			}
			tr := got.Trace
			if tr.Strategy != retrieval.SemanticTopK || tr.IndexSHA256 != devIndexSHA ||
				tr.EmbedderConfigSHA256 != (embed.Dev{}).Identity().ConfigSHA256 || tr.EmbeddingCalls != 1 ||
				tr.ModelCalls != 0 || tr.PromptTokens != 0 || tr.CompletionTokens != 0 || tr.DurationUS < 0 ||
				!reflect.DeepEqual(tr.Scores, got.Scores) || len(tr.ExposedIDs) != f.k {
				t.Fatalf("trace %+v", tr)
			}
		})
	}
}

// A query equal to a tool's frozen document scores exactly 1 for that tool.
func TestExactDocumentScoresOne(t *testing.T) {
	c, idx := committed(t)
	for _, tool := range c.Tools {
		doc, _ := retrieval.ToolDocument(tool)
		got, err := mustNew(t, idx, embed.Dev{}, 10).Select(ctx, retrieval.Request{Query: doc, Catalog: c,
			Principal: retrievaltest.Drafter()})
		if err != nil {
			t.Fatal(err)
		}
		if got.Tools[0].ID != tool.ID || math.Abs(got.Scores[0]-1) > 1e-12 {
			t.Fatalf("%s: top %s %.17g", tool.ID, got.Tools[0].ID, got.Scores[0])
		}
	}
}

// fixed maps a text's first line to a vector (tool documents start with the
// tool ID), giving hand-computed cosine scores.
type fixed struct {
	dim int
	by  map[string][]float64
}

func (f fixed) Identity() embed.Identity {
	return embed.Identity{ModelID: "test-fixed", Version: "1", Dimension: f.dim, Normalization: "l2",
		ConfigSHA256: strings.Repeat("f", 64)}
}

func (f fixed) Embed(ctx context.Context, texts []string) ([][]float64, error) {
	out := make([][]float64, len(texts))
	for i, s := range texts {
		v, ok := f.by[strings.SplitN(s, "\n", 2)[0]]
		if !ok {
			v = make([]float64, f.dim)
		}
		out[i] = append([]float64(nil), v...)
	}
	return out, nil
}

func handCatalog() retrieval.Catalog {
	tool := func(id, perm string) retrieval.Tool {
		return retrieval.Tool{ID: id, Domain: "d", Description: id, Permission: perm,
			InputSchema: []byte(`{"type":"object","properties":{}}`)}
	}
	return retrieval.Catalog{ID: "hand", Version: "1", Hash: strings.Repeat("a", 64), Tools: []retrieval.Tool{
		tool("t_echo", "read"), tool("t_delta", "read"), tool("t_charlie", "read"),
		tool("t_bravo", "read"), tool("t_alpha", "read"), tool("t_secret", "admin"),
	}}
}

// Query (0.6, 0.8, 0): t_secret (0.6,0.8,0) = 1, t_alpha (0,1,0) = 0.8,
// t_bravo and t_charlie (1,0,0) = 0.6 (tie), t_delta (0,0,1) = 0,
// t_echo (zero vector) = 0 (tie with t_delta).
var hand = fixed{dim: 3, by: map[string][]float64{
	"q":         {0.6, 0.8, 0},
	"t_secret":  {0.6, 0.8, 0},
	"t_alpha":   {0, 1, 0},
	"t_bravo":   {1, 0, 0},
	"t_charlie": {1, 0, 0},
	"t_delta":   {0, 0, 1},
}}

func handSelect(t *testing.T, k int, grants ...string) retrieval.Selection {
	t.Helper()
	c := handCatalog()
	idx, err := index.Build(ctx, c, hand, index.Limits{})
	if err != nil {
		t.Fatal(err)
	}
	got, err := mustNew(t, idx, hand, k).Select(ctx, retrieval.Request{Query: "q", Catalog: c,
		Principal: retrieval.Principal{ID: "p", Grants: grants}})
	if err != nil {
		t.Fatal(err)
	}
	return got
}

func assertRanked(t *testing.T, got retrieval.Selection, want []ranked) {
	t.Helper()
	if len(got.Tools) != len(want) {
		t.Fatalf("exposed %v want %v", got.Trace.ExposedIDs, want)
	}
	for i, w := range want {
		if got.Tools[i].ID != w.id || math.Abs(got.Scores[i]-w.score) > 1e-15 || got.Trace.ExposedIDs[i] != w.id {
			t.Fatalf("rank %d: got %s %v want %v", i, got.Tools[i].ID, got.Scores[i], w)
		}
	}
}

func TestHandComputedTiesAndACL(t *testing.T) {
	// k=10 exceeds the 5 authorized tools: all are exposed in ranked order and
	// ties resolve by tool ID ascending. The best match t_secret is denied.
	all := []ranked{{"t_alpha", 0.8}, {"t_bravo", 0.6}, {"t_charlie", 0.6}, {"t_delta", 0}, {"t_echo", 0}}
	got := handSelect(t, 10, "read")
	assertRanked(t, got, all)
	if got.Trace.DeniedCount != 1 || len(got.Trace.CandidateIDs) != 5 {
		t.Fatalf("trace %+v", got.Trace)
	}
	// k=3 cuts inside the ranked list; the bravo/charlie tie keeps ID order.
	assertRanked(t, handSelect(t, 3, "read"), all[:3])
	// Granted, the best match is exposed first.
	assertRanked(t, handSelect(t, 3, "read", "admin"), []ranked{{"t_secret", 1}, {"t_alpha", 0.8}, {"t_bravo", 0.6}})
	// No grants: nothing exposed and no embedding call.
	none := handSelect(t, 5)
	if len(none.Tools) != 0 || none.Trace.EmbeddingCalls != 0 || none.Trace.DeniedCount != 6 {
		t.Fatalf("no-grant selection %+v", none.Trace)
	}
}

func TestDeniedBestMatchNeverReturned(t *testing.T) {
	c, idx := committed(t)
	q := "Use billing_create_draft_invoice to create a fictional draft invoice; never send or pay."
	drafter, err := mustNew(t, idx, embed.Dev{}, 10).Select(ctx, retrieval.Request{Query: q, Catalog: c, Principal: retrievaltest.Drafter()})
	if err != nil || len(drafter.Tools) != 10 || drafter.Tools[0].ID != "billing_create_draft_invoice" {
		t.Fatalf("draft tool is not the best match: %v %v", err, drafter.Trace.ExposedIDs)
	}
	for _, k := range KGrid {
		s := mustNew(t, idx, embed.Dev{}, k)
		reader, err := s.Select(ctx, retrieval.Request{Query: q, Catalog: c, Principal: retrievaltest.Reader()})
		if err != nil {
			t.Fatal(err)
		}
		for _, tool := range reader.Tools {
			if tool.Permission != "billing:read" {
				t.Fatalf("k=%d exposed denied %s", k, tool.ID)
			}
		}
		if len(reader.Tools) != min(k, 9) || reader.Trace.DeniedCount != 1 ||
			!reflect.DeepEqual(reader.Trace.ExposedIDs, drafter.Trace.ExposedIDs[1:1+len(reader.Tools)]) {
			t.Fatalf("k=%d reader %v drafter %v", k, reader.Trace.ExposedIDs, drafter.Trace.ExposedIDs)
		}
	}
}

func TestMissingAndStaleIndex(t *testing.T) {
	req := retrievaltest.Request(retrievaltest.Drafter())
	check := func(name string, s *Selector, r retrieval.Request, want error, code string) {
		t.Helper()
		got, err := s.Select(ctx, r)
		if !errors.Is(err, want) || retrieval.FailureCode(err) != code || len(got.Tools) != 0 ||
			len(got.Trace.ExposedIDs) != 0 || got.Trace.EmbeddingCalls != 0 {
			t.Fatalf("%s: err=%v code=%s tools=%d", name, err, retrieval.FailureCode(err), len(got.Tools))
		}
	}
	check("missing", mustNew(t, missing(t), embed.Dev{}, 5), req, retrieval.ErrMissingIndex, "retrieval_unavailable")
	check("nil", mustNew(t, nil, embed.Dev{}, 5), req, retrieval.ErrMissingIndex, "retrieval_unavailable")

	idx := contractIndex(t)
	s := mustNew(t, idx, embed.Dev{}, 5)
	other := req
	other.Catalog.Hash = strings.Repeat("b", 64)
	check("catalog hash", s, other, retrieval.ErrStaleIndex, "index_stale")
	edited := retrievaltest.Request(retrievaltest.Drafter())
	edited.Catalog.Tools[0].Description = "List every fictional customer."
	check("tool document", s, edited, retrieval.ErrStaleIndex, "index_stale")
	added := retrievaltest.Request(retrievaltest.Drafter())
	added.Catalog.Tools = append(added.Catalog.Tools, retrieval.Tool{ID: "billing_new", Domain: "items",
		Description: "New.", Permission: "billing:read", InputSchema: []byte(`{"type":"object"}`)})
	check("added tool", s, added, retrieval.ErrStaleIndex, "index_stale")
	check("embedder", mustNew(t, idx, hand, 5), req, retrieval.ErrStaleIndex, "index_stale")

	// The committed dev index is stale for the contract catalog (other schemas).
	_, committedIdx := committed(t)
	check("committed index vs other catalog", mustNew(t, committedIdx, embed.Dev{}, 5), req, retrieval.ErrStaleIndex, "index_stale")
}

func TestDeterminism(t *testing.T) {
	c, idx := committed(t)
	rebuilt, err := index.Build(ctx, c, embed.Dev{}, index.Limits{})
	if err != nil || rebuilt.SHA256() != idx.SHA256() {
		t.Fatalf("rebuild sha differs: %v", err)
	}
	req := retrieval.Request{Query: fixtures[0].query, Catalog: c, Principal: retrievaltest.Drafter()}
	strip := func(s retrieval.Selection) retrieval.Selection { s.Trace.DurationUS = 0; return s }
	first, err := mustNew(t, idx, embed.Dev{}, 5).Select(ctx, req)
	if err != nil {
		t.Fatal(err)
	}
	r := rand.New(rand.NewSource(29))
	for i := 0; i < 20; i++ {
		use := idx
		if i%2 == 1 {
			use = rebuilt
		}
		shuffled := req
		shuffled.Catalog.Tools = append([]retrieval.Tool(nil), c.Tools...)
		r.Shuffle(len(shuffled.Catalog.Tools), func(a, b int) {
			shuffled.Catalog.Tools[a], shuffled.Catalog.Tools[b] = shuffled.Catalog.Tools[b], shuffled.Catalog.Tools[a]
		})
		got, err := mustNew(t, use, embed.Dev{}, 5).Select(ctx, shuffled)
		if err != nil || !reflect.DeepEqual(strip(got), strip(first)) {
			t.Fatalf("run %d differs: %v", i, err)
		}
	}
}

type counting struct{ embed.Dev }

func (c counting) EmbedWithUsage(ctx context.Context, texts []string) ([][]float64, int, error) {
	v, err := c.Embed(ctx, texts)
	n := 0
	for _, s := range texts {
		n += len(embed.Tokenize(s))
	}
	return v, n, err
}

type failing struct{ embed.Dev }

func (failing) Embed(context.Context, []string) ([][]float64, error) { return nil, embed.ErrEmbed }

func TestUsageAndFailures(t *testing.T) {
	c, idx := committed(t)
	req := retrieval.Request{Query: "list fictional items", Catalog: c, Principal: retrievaltest.Reader()}
	_, u, err := mustNew(t, idx, embed.Dev{}, 5).SelectWithUsage(ctx, req)
	if err != nil || u != (Usage{}) {
		t.Fatalf("dev embedder usage %+v %v", u, err)
	}
	sel, u, err := mustNew(t, idx, counting{}, 5).SelectWithUsage(ctx, req)
	if err != nil || u != (Usage{EmbeddingTokens: 3, TokensReported: true}) || sel.Trace.EmbeddingCalls != 1 {
		t.Fatalf("reported usage %+v %v", u, err)
	}
	got, err := mustNew(t, idx, failing{}, 5).Select(ctx, req)
	if !errors.Is(err, embed.ErrEmbed) || retrieval.FailureCode(err) != "retrieval_unavailable" || len(got.Tools) != 0 {
		t.Fatalf("embed failure: %v", err)
	}
	cancelled, cancel := context.WithCancel(ctx)
	cancel()
	if got, err := mustNew(t, idx, embed.Dev{}, 5).Select(cancelled, req); !errors.Is(err, retrieval.ErrBudget) || len(got.Tools) != 0 {
		t.Fatalf("cancelled: %v", err)
	}
}
