package index

import (
	"bytes"
	"context"
	"errors"
	"math"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"mcpbench/internal/retrieval"
	"mcpbench/internal/retrieval/embed"
	"mcpbench/internal/retrieval/retrievaltest"
)

var ctx = context.Background()

func build(t *testing.T, c retrieval.Catalog) *Index {
	t.Helper()
	idx, err := Build(ctx, c, embed.Dev{}, Limits{})
	if err != nil {
		t.Fatal(err)
	}
	return idx
}

func TestDeterministicBytesAndHash(t *testing.T) {
	a := build(t, retrievaltest.Catalog())
	shuffled := retrievaltest.Catalog()
	for i, j := 0, len(shuffled.Tools)-1; i < j; i, j = i+1, j-1 {
		shuffled.Tools[i], shuffled.Tools[j] = shuffled.Tools[j], shuffled.Tools[i]
	}
	b := build(t, shuffled)
	if !bytes.Equal(a.Bytes(), b.Bytes()) || a.SHA256() != b.SHA256() {
		t.Fatal("index bytes/hash depend on catalog order or are nondeterministic")
	}
	if got := a.Domains(); strings.Join(got, ",") != "customers,invoices,items,projects,timesheets" {
		t.Fatalf("domains %v", got)
	}
	if a.CatalogHash() != retrievaltest.CatalogHash || a.Embedder() != (embed.Dev{}).Identity() {
		t.Fatal("identity not recorded")
	}
	// The SHA covers catalog hash, embedder config, tokenizer and BM25 params.
	for _, frag := range []string{`"catalog_hash":"` + retrievaltest.CatalogHash, `"config_sha256":"` + (embed.Dev{}).Identity().ConfigSHA256,
		`"tokenizer":"mcpbench-lex-v1"`, `"bm25":{"b_milli":750,"idf":"` + IDF + `","k1_milli":1200}`} {
		if !bytes.Contains(a.Bytes(), []byte(frag)) {
			t.Fatalf("missing %s", frag)
		}
	}
	other := retrievaltest.Catalog()
	other.Hash = strings.Repeat("1", 64)
	if build(t, other).SHA256() == a.SHA256() {
		t.Fatal("catalog hash not covered")
	}
	if c := mustBuild(t, retrievaltest.Catalog(), fixed{cfg: strings.Repeat("a", 64)}); c.SHA256() == mustBuild(t, retrievaltest.Catalog(), fixed{cfg: strings.Repeat("b", 64)}).SHA256() {
		t.Fatal("embedder config not covered")
	}
	// Size report only; memory after fresh admission is UNRUN (T028 DAG clause).
	t.Logf("ten-tool dev index: %d serialized bytes, %d vector bytes in memory", len(a.Bytes()), len(a.vec)*len(a.vec[0])*8)
}

func TestNoGrantsStored(t *testing.T) {
	raw := build(t, retrievaltest.Catalog()).Bytes()
	for _, s := range []string{"billing:read", "billing:draft", "permission", "grant"} {
		if bytes.Contains(raw, []byte(s)) {
			t.Fatalf("index contains %q", s)
		}
	}
}

func TestLoadMissingStaleTampered(t *testing.T) {
	dir := t.TempDir()
	idx := build(t, retrievaltest.Catalog())
	dev := (embed.Dev{}).Identity()
	path := filepath.Join(dir, "i.json")
	if err := idx.Write(path); err != nil {
		t.Fatal(err)
	}
	got, err := Load(path, retrievaltest.CatalogHash, dev)
	if err != nil || got.SHA256() != idx.SHA256() || !bytes.Equal(got.Bytes(), idx.Bytes()) {
		t.Fatalf("round trip: %v", err)
	}
	if _, err := Load(filepath.Join(dir, "absent.json"), retrievaltest.CatalogHash, dev); !errors.Is(err, retrieval.ErrMissingIndex) ||
		retrieval.FailureCode(err) != "retrieval_unavailable" {
		t.Fatalf("missing: %v", err)
	}
	if _, err := Load(path, strings.Repeat("0", 64), dev); !errors.Is(err, retrieval.ErrStaleIndex) || errors.Is(err, ErrCorrupt) {
		t.Fatalf("stale catalog: %v", err)
	}
	other := dev
	other.ConfigSHA256 = strings.Repeat("f", 64)
	if _, err := Load(path, retrievaltest.CatalogHash, other); !errors.Is(err, retrieval.ErrStaleIndex) ||
		retrieval.FailureCode(err) != "index_stale" {
		t.Fatalf("stale embedder: %v", err)
	}
	raw := idx.Bytes()
	// Flip one bit at 128 positions spread over header, statistics, vectors and hash.
	for pos := 0; pos < len(raw); pos += len(raw)/128 + 1 {
		bad := append([]byte(nil), raw...)
		bad[pos] ^= 0x01
		p := filepath.Join(dir, "bad.json")
		if err := os.WriteFile(p, bad, 0o644); err != nil {
			t.Fatal(err)
		}
		if _, err := Load(p, retrievaltest.CatalogHash, dev); !errors.Is(err, retrieval.ErrStaleIndex) {
			t.Fatalf("tampered byte %d accepted: %v", pos, err)
		}
	}
	// Whitespace-only change is not the canonical encoding.
	p := filepath.Join(dir, "ws.json")
	os.WriteFile(p, append([]byte(" "), raw...), 0o644)
	if _, err := Load(p, retrievaltest.CatalogHash, dev); !errors.Is(err, ErrCorrupt) {
		t.Fatalf("non-canonical accepted: %v", err)
	}
}

func TestCheck(t *testing.T) {
	idx := build(t, retrievaltest.Catalog())
	dev := (embed.Dev{}).Identity()
	var none *Index
	if err := none.Check(retrievaltest.Catalog(), dev); !errors.Is(err, retrieval.ErrMissingIndex) {
		t.Fatal(err)
	}
	if err := idx.Check(retrievaltest.Catalog(), dev); err != nil {
		t.Fatal(err)
	}
	changed := retrievaltest.Catalog()
	changed.Tools[0].InputSchema = []byte(`{"type":"object","properties":{"q":{"type":"string"}}}`)
	if err := idx.Check(changed, dev); !errors.Is(err, retrieval.ErrStaleIndex) {
		t.Fatalf("schema change not stale: %v", err)
	}
	other := dev
	other.Dimension = 128
	if err := idx.Check(retrievaltest.Catalog(), other); !errors.Is(err, retrieval.ErrStaleIndex) {
		t.Fatal(err)
	}
	if _, err := none.BM25Scores("x", nil); !errors.Is(err, retrieval.ErrMissingIndex) {
		t.Fatal(err)
	}
	if _, err := idx.BM25Scores("x", []retrieval.Tool{{ID: "not_indexed"}}); !errors.Is(err, retrieval.ErrStaleIndex) {
		t.Fatal(err)
	}
}

func TestInvalidSchemaFails(t *testing.T) {
	for _, s := range []string{
		``, `[]`, `{"type":"object"`, `{"properties":{}}`, `{"type":"string"}`,
		`{"type":"object","properties":[]}`, `{"type":"object","properties":{"a":{"type":"strng"}}}`,
		`{"type":"object","properties":{"a":{"$ref":"#/$defs/Missing"}}}`,
		`{"type":"object","properties":{"a":{"type":"string","pattern":"("}}}`,
		`{"type":"object","required":"a"}`, `{"type":"object"} {}`,
	} {
		c := retrievaltest.Catalog()
		c.Tools[3].InputSchema = []byte(s)
		if _, err := Build(ctx, c, embed.Dev{}, Limits{}); !errors.Is(err, ErrInvalid) {
			t.Errorf("schema %q: %v", s, err)
		}
	}
	for _, mut := range []func(*retrieval.Catalog){
		func(c *retrieval.Catalog) { c.Tools[1].ID = c.Tools[0].ID },
		func(c *retrieval.Catalog) { c.Tools[1].ID = "Bad-ID" },
		func(c *retrieval.Catalog) { c.Tools[1].Domain = "" },
		func(c *retrieval.Catalog) { c.Tools[1].Permission = "" },
		func(c *retrieval.Catalog) { c.Hash = "nothex" },
		func(c *retrieval.Catalog) { c.Tools = nil },
	} {
		c := retrievaltest.Catalog()
		mut(&c)
		if _, err := Build(ctx, c, embed.Dev{}, Limits{}); !errors.Is(err, ErrInvalid) {
			t.Errorf("invalid catalog accepted: %v", err)
		}
	}
}

func TestLimitsEnforced(t *testing.T) {
	c := retrievaltest.Catalog()
	if _, err := Build(ctx, c, embed.Dev{}, Limits{MaxTools: 9}); !errors.Is(err, ErrLimit) {
		t.Fatalf("max tools: %v", err)
	}
	if _, err := Build(ctx, c, embed.Dev{}, Limits{MaxTools: 10}); err != nil {
		t.Fatalf("at max tools: %v", err)
	}
	if _, err := Build(ctx, c, embed.Dev{}, Limits{MaxSchemaBytes: 40}); !errors.Is(err, ErrLimit) {
		t.Fatalf("max schema bytes: %v", err)
	}
	if _, err := Build(ctx, c, embed.Dev{}, Limits{MaxDims: 255}); !errors.Is(err, ErrLimit) {
		t.Fatalf("max dims: %v", err)
	}
	if _, err := Build(ctx, c, embed.Dev{}, Limits{MaxDims: 256}); err != nil {
		t.Fatalf("at max dims: %v", err)
	}
	if _, err := Build(ctx, c, fixed{dim: 5000, cfg: strings.Repeat("a", 64)}, Limits{}); !errors.Is(err, ErrLimit) {
		t.Fatalf("default max dims: %v", err)
	}
}

// fixed is a test embedder returning preset vectors keyed by tool document
// prefix (the tool ID line); unknown texts get vec.
type fixed struct {
	dim  int
	cfg  string
	by   map[string][]float64
	vec  []float64
	bad  bool
	fail bool
}

func (f fixed) Identity() embed.Identity {
	d := f.dim
	if d == 0 {
		d = embed.DevDimension
	}
	return embed.Identity{ModelID: "test-fixed", Version: "1", Dimension: d, Normalization: "l2", ConfigSHA256: f.cfg}
}

func (f fixed) Embed(ctx context.Context, texts []string) ([][]float64, error) {
	if f.fail {
		return nil, embed.ErrEmbed
	}
	if f.by == nil {
		return embed.Dev{}.Embed(ctx, texts)
	}
	out := [][]float64{}
	for _, s := range texts {
		out = append(out, f.by[strings.SplitN(s, "\n", 2)[0]])
	}
	if f.bad {
		out = out[:len(out)-1]
	}
	return out, nil
}

func mustBuild(t *testing.T, c retrieval.Catalog, e embed.Embedder) *Index {
	t.Helper()
	idx, err := Build(ctx, c, e, Limits{})
	if err != nil {
		t.Fatal(err)
	}
	return idx
}

// fixture: documents (tokens) are
//
//	alpha: alpha red apple apple          (dl 4)
//	beta:  beta red apple banana x        (dl 5)
//	gamma: gamma blue cherry              (dl 3)
//
// N = 3, avgdl = 4, df(apple) = df(red) = 2, df(banana) = 1.
func fixture() retrieval.Catalog {
	h := strings.Repeat("c", 64)
	empty := []byte(`{"type":"object","properties":{}}`)
	return retrieval.Catalog{ID: "fixture", Version: "1", Hash: h, Tools: []retrieval.Tool{
		{ID: "gamma", Domain: "blue", Description: "cherry", Permission: "p", InputSchema: empty},
		{ID: "alpha", Domain: "red", Description: "apple apple", Permission: "p", InputSchema: empty},
		{ID: "beta", Domain: "red", Description: "apple banana", Permission: "p",
			InputSchema: []byte(`{"type":"object","properties":{"x":{"type":"string"}}}`)},
	}}
}

func TestBM25HandComputed(t *testing.T) {
	c := fixture()
	idx := mustBuild(t, c, embed.Dev{})
	// idf(df) = ln(1 + (3 - df + 0.5)/(df + 0.5)); term = idf*tf*2.2/(tf + 1.2*(0.25 + 0.75*dl/4))
	// alpha = idf(2)*2*2.2/(2+1.2) + idf(2)*1*2.2/(1+1.2)              = ln(1.6)*(1.375 + 1)
	// beta  = 2*idf(2)*2.2/(1+1.2*1.1875) + idf(8/3 form)*2.2/2.425
	want := map[string]float64{"alpha": 1.116258619458622, "beta": 1.7426145671369215, "gamma": 0}
	if got := math.Log(1.6) * 2.375; math.Abs(got-want["alpha"]) > 1e-12 {
		t.Fatalf("hand formula %v", got)
	}
	got, err := idx.BM25Scores("Apple, RED; banana!", c.Tools)
	if err != nil {
		t.Fatal(err)
	}
	for i, tool := range c.Tools {
		if math.Abs(got[i]-want[tool.ID]) > 1e-12 {
			t.Errorf("%s: got %.17g want %.17g", tool.ID, got[i], want[tool.ID])
		}
	}
	// Query terms count with multiplicity.
	dup, _ := idx.BM25Scores("apple apple", c.Tools[1:2])
	if math.Abs(dup[0]-1.2925099804257727) > 1e-12 {
		t.Errorf("duplicate terms: %.17g", dup[0])
	}
	// Statistics come from the full catalog even when one candidate is scored.
	one, _ := idx.BM25Scores("apple red banana", c.Tools[2:3])
	if math.Abs(one[0]-want["beta"]) > 1e-12 {
		t.Errorf("candidate subset changed stats: %v", one)
	}
	none, _ := idx.BM25Scores("zzz", c.Tools)
	for _, s := range none {
		if s != 0 {
			t.Fatal("unmatched query scored")
		}
	}
}

func TestCosineHandComputed(t *testing.T) {
	c := fixture()
	e := fixed{dim: 3, cfg: strings.Repeat("d", 64), by: map[string][]float64{
		"alpha": {1, 0, 0}, "beta": {0.6, 0.8, 0}, "gamma": {0, 0, 0}}}
	idx := mustBuild(t, c, e)
	got, err := idx.CosineScores([]float64{0.6, 0.8, 0}, c.Tools)
	if err != nil {
		t.Fatal(err)
	}
	want := []float64{0, 0.6, 1} // gamma (zero vector), alpha, beta
	for i := range want {
		if math.Abs(got[i]-want[i]) > 1e-15 {
			t.Fatalf("got %v want %v", got, want)
		}
	}
	ranked, scores := retrieval.Rank(c.Tools, got)
	if ranked[0].ID != "beta" || ranked[2].ID != "gamma" || scores[0] != got[2] {
		t.Fatalf("rank %v", scores)
	}
	for _, q := range [][]float64{{1, 0}, {1, 1, 0}, {math.NaN(), 0, 0}} {
		if _, err := idx.CosineScores(q, c.Tools); !errors.Is(err, ErrInvalid) {
			t.Fatalf("bad query %v accepted", q)
		}
	}
	// Non-normalized, missing or failing embedder output fails the build.
	for _, bad := range []fixed{
		{dim: 3, cfg: e.cfg, by: map[string][]float64{"alpha": {2, 0, 0}, "beta": {0, 1, 0}, "gamma": {0, 0, 1}}},
		{dim: 3, cfg: e.cfg, by: e.by, bad: true},
		{dim: 3, cfg: e.cfg, by: map[string][]float64{"alpha": {1, 0}, "beta": {0, 1, 0}, "gamma": {0, 0, 1}}},
		{dim: 3, cfg: e.cfg, fail: true},
		{dim: 3, cfg: "short", by: e.by},
	} {
		if _, err := Build(ctx, c, bad, Limits{}); !errors.Is(err, ErrInvalid) {
			t.Errorf("bad embedder accepted: %v", err)
		}
	}
}

func TestSnapshotRoundTrip(t *testing.T) {
	c := retrievaltest.Catalog()
	s := Snapshot{CatalogID: c.ID, CatalogSHA256: c.Hash, CatalogVersion: c.Version, Kind: SnapshotKind,
		SchemaSHA256: strings.Repeat("e", 64), SchemaVersion: 1}
	for _, tool := range c.Tools {
		s.Tools = append(s.Tools, SnapshotTool{ID: tool.ID, Domain: tool.Domain, Description: tool.Description,
			Permission: tool.Permission, InputSchema: tool.InputSchema})
	}
	raw, err := EncodeSnapshot(s)
	if err != nil {
		t.Fatal(err)
	}
	_, got, err := ParseSnapshot(raw, Limits{})
	if err != nil || len(got.Tools) != 10 || got.Hash != c.Hash {
		t.Fatalf("parse: %v", err)
	}
	if build(t, got).ToolsSHA256() == "" {
		t.Fatal("no tools hash")
	}
	bad := bytes.Replace(raw, []byte(`"type": "string"`), []byte(`"type": "strng"`), 1)
	if _, _, err := ParseSnapshot(bad, Limits{}); !errors.Is(err, ErrInvalid) {
		t.Fatalf("tampered snapshot accepted: %v", err)
	}
	if _, _, err := ParseSnapshot(raw, Limits{MaxTools: 3}); !errors.Is(err, ErrLimit) {
		t.Fatalf("snapshot limit: %v", err)
	}
}
