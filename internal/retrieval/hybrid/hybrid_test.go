package hybrid

import (
	"context"
	"errors"
	"fmt"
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

func devIndex(t *testing.T) *index.Index {
	t.Helper()
	idx, err := index.Build(ctx, retrievaltest.Catalog(), embed.Dev{}, index.Limits{})
	if err != nil {
		t.Fatal(err)
	}
	return idx
}

func mustNew(t *testing.T, idx *index.Index, e embed.Embedder, k int) *Selector {
	t.Helper()
	s, err := New(idx, e, Config{K: k})
	if err != nil {
		t.Fatal(err)
	}
	return s
}

func TestContract(t *testing.T) {
	idx := devIndex(t)
	missing := filepath.Join(t.TempDir(), "absent.index.json")
	for _, k := range KGrid {
		k := k
		t.Run(fmt.Sprintf("k%d", k), func(t *testing.T) {
			retrievaltest.Run(t, retrievaltest.Subject{
				New: func() retrieval.Selector { return mustNew(t, idx, embed.Dev{}, k) },
				WithoutIndex: func() retrieval.Selector {
					// A REAL missing index: Load of an absent file.
					none, err := index.Load(missing, retrievaltest.CatalogHash, embed.Dev{}.Identity())
					if !errors.Is(err, retrieval.ErrMissingIndex) || none != nil {
						t.Fatalf("load absent index: %v", err)
					}
					return mustNew(t, none, embed.Dev{}, k)
				},
				Limit: k,
			})
		})
	}
}

func TestCheckMissingIndex(t *testing.T) {
	if err := retrievaltest.CheckMissingIndex(ctx, mustNew(t, nil, embed.Dev{}, PrimaryK)); err != nil {
		t.Fatal(err)
	}
}

func TestConfig(t *testing.T) {
	for _, k := range []int{0, -1, 1, 4, 6, 11, 1000} {
		if _, err := New(nil, embed.Dev{}, Config{K: k}); !errors.Is(err, ErrConfig) {
			t.Errorf("k=%d accepted: %v", k, err)
		}
	}
	if _, err := New(nil, nil, DefaultConfig()); !errors.Is(err, ErrConfig) {
		t.Error("nil embedder accepted")
	}
	if s := mustNew(t, nil, embed.Dev{}, DefaultConfig().K); s.K() != 5 || s.Strategy() != "hybrid" {
		t.Fatalf("default: k=%d strategy=%s", s.K(), s.Strategy())
	}
}

// fixedEmbedder maps texts to preset 2-d unit vectors: tool documents by their
// first line (the tool ID) and queries by the full text. It counts calls.
type fixedEmbedder struct {
	cfg   string
	by    map[string][]float64
	calls *int
	fail  bool
}

func (f fixedEmbedder) Identity() embed.Identity {
	return embed.Identity{ModelID: "test-fixed", Version: "1", Dimension: 2, Normalization: "l2", ConfigSHA256: f.cfg}
}

func (f fixedEmbedder) Embed(_ context.Context, texts []string) ([][]float64, error) {
	if f.calls != nil {
		*f.calls++
	}
	if f.fail {
		return nil, embed.ErrEmbed
	}
	out := make([][]float64, len(texts))
	for i, s := range texts {
		v, ok := f.by[strings.SplitN(s, "\n", 2)[0]]
		if !ok {
			v = []float64{0, 0}
		}
		out[i] = v
	}
	return out, nil
}

// rrf sums 1/d in float64 at run time, in argument order (keyword term
// first), exactly as the selector does; Go constant arithmetic would round
// differently. Arguments are 60 + rank.
func rrf(denominators ...int) float64 {
	var f float64
	for _, d := range denominators {
		f += 1 / float64(d)
	}
	return f
}

var cfgA, cfgB = strings.Repeat("a", 64), strings.Repeat("b", 64)

func tool(id, desc, perm string) retrieval.Tool {
	return retrieval.Tool{ID: id, Domain: "d", Description: desc, Permission: perm,
		InputSchema: []byte(`{"type":"object","properties":{}}`)}
}

// rankFixture: documents (tokens) and preset vectors, query "apple" -> [1,0]:
//
//	tool_a: tool a d apple                (dl 4)  vec [0, 1]     cos 0
//	tool_b: tool b d apple apple banana   (dl 6)  vec [.6, .8]   cos .6
//	tool_c: tool c d cherry               (dl 4)  vec [1, 0]     cos 1
//	tool_d: tool d d date                 (dl 4)  vec [.8, .6]   cos .8
//
// N = 4, avgdl = 4.5, df(apple) = 2, idf = ln 2.
// BM25: tool_a = ln2*2.2/(1+1.1) = ln2*1.0476; tool_b = ln2*2*2.2/(2+1.5) = ln2*1.2571;
// tool_c = tool_d = 0 (omitted). BM25 list: tool_b=1, tool_a=2.
// Vector list: tool_c=1, tool_d=2, tool_b=3, tool_a=4.
// Fused: tool_b = 1/61+1/63 = .032266, tool_a = 1/62+1/64 = .031754,
// tool_c = 1/61 = .016393, tool_d = 1/62 = .016129.
func rankFixture() (retrieval.Catalog, fixedEmbedder) {
	c := retrieval.Catalog{ID: "fixture", Version: "1", Hash: strings.Repeat("c", 64), Tools: []retrieval.Tool{
		tool("tool_d", "date", "p"), tool("tool_c", "cherry", "p"),
		tool("tool_b", "apple apple banana", "p"), tool("tool_a", "apple", "p"),
	}}
	e := fixedEmbedder{cfg: cfgA, by: map[string][]float64{
		"tool_a": {0, 1}, "tool_b": {0.6, 0.8}, "tool_c": {1, 0}, "tool_d": {0.8, 0.6},
		"apple": {1, 0}, "zzz": {1, 0},
	}}
	return c, e
}

func request(c retrieval.Catalog, query string, grants ...string) retrieval.Request {
	return retrieval.Request{Query: query, Catalog: c, Principal: retrieval.Principal{ID: "p", Grants: grants},
		Budget: retrieval.Budget{ModelTurns: 8, ContextTokens: 4096, OutputTokens: 512}}
}

func build(t *testing.T, c retrieval.Catalog, e embed.Embedder) *index.Index {
	t.Helper()
	idx, err := index.Build(ctx, c, e, index.Limits{})
	if err != nil {
		t.Fatal(err)
	}
	return idx
}

func TestKnownRankingHandComputed(t *testing.T) {
	c, e := rankFixture()
	idx := build(t, c, e)
	s := mustNew(t, idx, e, 3)
	got, d, err := s.SelectDetail(ctx, request(c, "apple", "p"))
	if err != nil {
		t.Fatal(err)
	}
	type row struct {
		id     string
		bm, vr int
		fused  float64
	}
	want := []row{
		{"tool_b", 1, 3, rrf(61, 63)},
		{"tool_a", 2, 4, rrf(62, 64)},
		{"tool_c", 0, 1, rrf(61)},
		{"tool_d", 0, 2, rrf(62)},
	}
	// Decimal hand values guard against an expression typo above.
	for i, v := range []float64{0.0322664585, 0.0317540323, 0.0163934426, 0.0161290323} {
		if diff := want[i].fused - v; diff > 1e-10 || diff < -1e-10 {
			t.Fatalf("hand value %d: %.10f", i, want[i].fused)
		}
	}
	if len(d.Candidates) != 4 {
		t.Fatalf("candidates %d", len(d.Candidates))
	}
	for i, w := range want {
		g := d.Candidates[i]
		if g.ToolID != w.id || g.BM25Rank != w.bm || g.VectorRank != w.vr || g.FusedScore != w.fused || g.FusedRank != i+1 {
			t.Errorf("rank %d: got %+v want %+v", i+1, g, w)
		}
	}
	if !reflect.DeepEqual(got.Trace.ExposedIDs, []string{"tool_b", "tool_a", "tool_c"}) ||
		!reflect.DeepEqual(got.Scores, []float64{want[0].fused, want[1].fused, want[2].fused}) {
		t.Fatalf("exposed %v scores %v", got.Trace.ExposedIDs, got.Scores)
	}
	if d.KeywordListLen != 2 || d.VectorListLen != 4 || d.EmbeddingCalls != 1 || got.Trace.EmbeddingCalls != 1 ||
		d.IndexSHA256 != idx.SHA256() || got.Trace.IndexSHA256 != idx.SHA256() ||
		d.Embedder != e.Identity() || got.Trace.EmbedderConfigSHA256 != cfgA || d.K != 3 || d.RRFConstant != 60 {
		t.Fatalf("trace detail: %+v / %+v", d, got.Trace)
	}
	if d.BM25US < 0 || d.EmbeddingUS < 0 || d.FusionUS < 0 || d.PrefilterUS < 0 || d.DurationUS < 0 {
		t.Fatalf("negative timings: %+v", d)
	}

	// k = 10 >= candidates: every candidate, still in fused order.
	all, _ := mustNew(t, idx, e, 10).Select(ctx, request(c, "apple", "p"))
	if !reflect.DeepEqual(all.Trace.ExposedIDs, []string{"tool_b", "tool_a", "tool_c", "tool_d"}) {
		t.Fatalf("k>=n: %v", all.Trace.ExposedIDs)
	}
}

func TestNoKeywordMatchIsVectorOnly(t *testing.T) {
	c, e := rankFixture()
	_, d, err := mustNew(t, build(t, c, e), e, 3).SelectDetail(ctx, request(c, "zzz", "p"))
	if err != nil {
		t.Fatal(err)
	}
	want := []string{"tool_c", "tool_d", "tool_b", "tool_a"}
	for i, g := range d.Candidates {
		if g.ToolID != want[i] || g.BM25Rank != 0 || g.FusedScore != rrf(61+i) {
			t.Fatalf("rank %d: %+v", i+1, g)
		}
	}
	if d.KeywordListLen != 0 {
		t.Fatal("zero BM25 scores entered the keyword list")
	}
}

// tie_b ranks 1st by BM25 and 2nd by cosine; tie_a the reverse. Both fuse to
// exactly 1/61 + 1/62, so the tie rule (tool ID ascending) puts tie_a first.
func TestDeterministicTies(t *testing.T) {
	c := retrieval.Catalog{ID: "ties", Version: "1", Hash: strings.Repeat("e", 64), Tools: []retrieval.Tool{
		tool("tie_b", "apple apple", "p"), tool("tie_a", "apple", "p"), tool("tie_c", "cherry", "p"),
	}}
	e := fixedEmbedder{cfg: cfgA, by: map[string][]float64{
		"tie_a": {1, 0}, "tie_b": {0.6, 0.8}, "tie_c": {0, 1}, "apple": {1, 0},
	}}
	idx := build(t, c, e)
	for run := 0; run < 5; run++ {
		got, d, err := mustNew(t, idx, e, 3).SelectDetail(ctx, request(c, "apple", "p"))
		if err != nil {
			t.Fatal(err)
		}
		a, b := d.Candidates[0], d.Candidates[1]
		if a.ToolID != "tie_a" || b.ToolID != "tie_b" || a.BM25Rank != 2 || b.BM25Rank != 1 ||
			a.FusedScore != b.FusedScore || a.FusedScore != rrf(62, 61) {
			t.Fatalf("tie: %+v %+v", a, b)
		}
		if !reflect.DeepEqual(got.Trace.ExposedIDs, []string{"tie_a", "tie_b", "tie_c"}) {
			t.Fatalf("tie order %v", got.Trace.ExposedIDs)
		}
	}
}

// aaa_secret matches the query best in both lists (and sorts first by ID), but
// the principal lacks its permission. It is never exposed or scored and takes
// no rank: authorized ranks equal those of a catalog where it was never granted.
func TestDeniedToolNeverRanksOrExposes(t *testing.T) {
	c, e := rankFixture()
	c.Tools = append(c.Tools, tool("aaa_secret", "apple apple apple apple", "secret"))
	e.by["aaa_secret"] = []float64{1, 0}
	idx := build(t, c, e)
	s := mustNew(t, idx, e, 10)

	// Sanity: when granted, it would be first in both lists.
	_, granted, err := s.SelectDetail(ctx, request(c, "apple", "p", "secret"))
	if err != nil {
		t.Fatal(err)
	}
	if g := granted.Candidates[0]; g.ToolID != "aaa_secret" || g.BM25Rank != 1 || g.VectorRank != 1 {
		t.Fatalf("fixture: denied tool would not rank first: %+v", g)
	}

	got, d, err := s.SelectDetail(ctx, request(c, "apple", "p"))
	if err != nil {
		t.Fatal(err)
	}
	if got.Trace.DeniedCount != 1 || len(d.Candidates) != 4 {
		t.Fatalf("denied=%d candidates=%d", got.Trace.DeniedCount, len(d.Candidates))
	}
	for _, id := range append(append([]string{}, got.Trace.CandidateIDs...), got.Trace.ExposedIDs...) {
		if id == "aaa_secret" {
			t.Fatal("denied tool in trace candidates/exposure")
		}
	}
	for _, g := range d.Candidates {
		if g.ToolID == "aaa_secret" {
			t.Fatal("denied tool scored")
		}
	}
	// Ranks over authorized candidates only: the hand-computed fixture ranks.
	wantRanks := map[string][2]int{"tool_b": {1, 3}, "tool_a": {2, 4}, "tool_c": {0, 1}, "tool_d": {0, 2}}
	for _, g := range d.Candidates {
		if w := wantRanks[g.ToolID]; g.BM25Rank != w[0] || g.VectorRank != w[1] {
			t.Errorf("%s ranks (%d,%d) shifted by denied tool, want %v", g.ToolID, g.BM25Rank, g.VectorRank, w)
		}
	}
	if !reflect.DeepEqual(got.Trace.ExposedIDs, []string{"tool_b", "tool_a", "tool_c", "tool_d"}) ||
		got.Scores[0] != rrf(61, 63) {
		t.Fatalf("exposed %v scores %v", got.Trace.ExposedIDs, got.Scores)
	}
}

// The metadata prefilter (catalog snapshot match + grants) runs before any
// scoring: a request catalog that does not match the indexed snapshot fails
// as index_stale before the query is embedded, and invalid requests fail
// before the index is consulted.
func TestMetadataFilterBeforeScoring(t *testing.T) {
	c, e := rankFixture()
	calls := 0
	e.calls = &calls
	idx := build(t, c, e)
	calls = 0
	s := mustNew(t, idx, e, 3)

	extra := c
	extra.Tools = append(append([]retrieval.Tool{}, c.Tools...), tool("tool_e", "apple", "p"))
	got, d, err := s.SelectDetail(ctx, request(extra, "apple", "p"))
	if !errors.Is(err, retrieval.ErrStaleIndex) || retrieval.FailureCode(err) != "index_stale" ||
		len(got.Tools) != 0 || calls != 0 || d.EmbeddingCalls != 0 || len(d.Candidates) != 0 {
		t.Fatalf("unsnapshotted tool: err=%v tools=%d calls=%d", err, len(got.Tools), calls)
	}

	altered := c
	altered.Tools = append([]retrieval.Tool{}, c.Tools...)
	altered.Tools[0].Description = "apple apple apple"
	if _, err := s.Select(ctx, request(altered, "apple", "p")); !errors.Is(err, retrieval.ErrStaleIndex) || calls != 0 {
		t.Fatalf("altered tool document: %v calls=%d", err, calls)
	}

	bad := request(c, "apple", "p")
	bad.History = []retrieval.Message{{Role: "user", Content: "x"}}
	if _, err := s.Select(ctx, bad); !errors.Is(err, retrieval.ErrHistoryNotAllowed) || calls != 0 {
		t.Fatalf("history: %v calls=%d", err, calls)
	}

	// No grants: prefilter leaves nothing; nothing is exposed.
	none, d, err := s.SelectDetail(ctx, request(c, "apple"))
	if err != nil || len(none.Tools) != 0 || none.Trace.DeniedCount != 4 || len(d.Candidates) != 0 {
		t.Fatalf("no grants: err=%v tools=%d", err, len(none.Tools))
	}
}

func TestStaleAndMissingIndex(t *testing.T) {
	c, e := rankFixture()
	idx := build(t, c, e)

	// Another embedder configuration than the index was built with.
	other := e
	other.cfg = cfgB
	got, err := mustNew(t, idx, other, 5).Select(ctx, request(c, "apple", "p"))
	if !errors.Is(err, retrieval.ErrStaleIndex) || retrieval.FailureCode(err) != "index_stale" || len(got.Tools) != 0 {
		t.Fatalf("embedder mismatch: %v", err)
	}
	// Another catalog hash.
	moved := c
	moved.Hash = strings.Repeat("f", 64)
	if got, err := mustNew(t, idx, e, 5).Select(ctx, request(moved, "apple", "p")); !errors.Is(err, retrieval.ErrStaleIndex) || len(got.Tools) != 0 {
		t.Fatalf("catalog mismatch: %v", err)
	}
	// Stale on disk: a loaded index for another catalog is rejected by Load.
	path := filepath.Join(t.TempDir(), "i.json")
	if err := idx.Write(path); err != nil {
		t.Fatal(err)
	}
	if _, err := index.Load(path, moved.Hash, e.Identity()); !errors.Is(err, retrieval.ErrStaleIndex) {
		t.Fatalf("load stale: %v", err)
	}
	loaded, err := index.Load(path, c.Hash, e.Identity())
	if err != nil {
		t.Fatal(err)
	}
	if _, err := mustNew(t, loaded, e, 5).Select(ctx, request(c, "apple", "p")); err != nil {
		t.Fatalf("loaded index: %v", err)
	}
	// Missing: absent file, nil index; no fallback, no embedding call.
	calls := 0
	e.calls = &calls
	none, lerr := index.Load(filepath.Join(t.TempDir(), "absent.json"), c.Hash, e.Identity())
	got, d, err := mustNew(t, none, e, 5).SelectDetail(ctx, request(c, "apple", "p"))
	if !errors.Is(lerr, retrieval.ErrMissingIndex) || !errors.Is(err, retrieval.ErrMissingIndex) ||
		retrieval.FailureCode(err) != "retrieval_unavailable" || len(got.Tools) != 0 || calls != 0 || d.EmbeddingCalls != 0 {
		t.Fatalf("missing: load=%v select=%v tools=%d calls=%d", lerr, err, len(got.Tools), calls)
	}
	// Unavailable embedder: explicit retrieval_unavailable, the call is charged.
	broken := e
	broken.fail = true
	got, d, err = mustNew(t, idx, broken, 5).SelectDetail(ctx, request(c, "apple", "p"))
	if err == nil || retrieval.FailureCode(err) != "retrieval_unavailable" || len(got.Tools) != 0 || d.EmbeddingCalls != 1 {
		t.Fatalf("embedder failure: %v tools=%d", err, len(got.Tools))
	}
}

func TestDeterministicAcrossRuns(t *testing.T) {
	strip := func(d Detail) Detail {
		d.PrefilterUS, d.IndexCheckUS, d.BM25US, d.EmbeddingUS, d.CosineUS, d.FusionUS, d.DurationUS = 0, 0, 0, 0, 0, 0, 0
		return d
	}
	req := retrievaltest.Request(retrievaltest.Drafter())
	var first retrieval.Selection
	var firstD Detail
	for run := 0; run < 5; run++ {
		// Fresh index and selector each run.
		got, d, err := mustNew(t, devIndex(t), embed.Dev{}, PrimaryK).SelectDetail(ctx, req)
		if err != nil {
			t.Fatal(err)
		}
		got.Trace.DurationUS = 0
		if run == 0 {
			first, firstD = got, strip(d)
			if len(got.Tools) != PrimaryK || got.Tools[0].ID != "billing_create_draft_invoice" {
				t.Fatalf("dev ranking: %v", got.Trace.ExposedIDs)
			}
			continue
		}
		if !reflect.DeepEqual(got, first) || !reflect.DeepEqual(strip(d), firstD) {
			t.Fatalf("run %d differs", run)
		}
	}
}
