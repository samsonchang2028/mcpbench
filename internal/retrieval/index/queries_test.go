package index

import (
	"bytes"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"mcpbench/internal/retrieval"
	"mcpbench/internal/retrieval/embed"
	"mcpbench/internal/retrieval/retrievaltest"
)

func withQueries(t *testing.T, qs ...string) *Index {
	t.Helper()
	idx, err := BuildWithQueries(ctx, retrievaltest.Catalog(), embed.Dev{}, qs, Limits{})
	if err != nil {
		t.Fatal(err)
	}
	return idx
}

func TestQueryVectorsStoredAndHashed(t *testing.T) {
	plain := build(t, retrievaltest.Catalog())
	a := withQueries(t, "list customers", "create a draft invoice", "list customers")
	b := withQueries(t, "create a draft invoice", "list customers")
	if !bytes.Equal(a.Bytes(), b.Bytes()) || a.SHA256() != b.SHA256() {
		t.Fatal("query order/duplicates change the index")
	}
	if a.Format() != FormatQueries || plain.Format() != Format || a.SHA256() == plain.SHA256() {
		t.Fatal("format/hash do not reflect query vectors")
	}
	if bytes.Contains(plain.Bytes(), []byte("query_vectors")) || !bytes.Contains(a.Bytes(), []byte(`"query_vectors":[{"query_sha256":"`)) {
		t.Fatal("query_vectors presence")
	}
	if bytes.Contains(a.Bytes(), []byte("draft invoice")) {
		t.Fatal("query text stored; only its hash may be")
	}
	if c := withQueries(t, "create a draft invoice"); c.SHA256() == a.SHA256() {
		t.Fatal("query set not covered by index_sha256")
	}
	// Tool part is identical to the plain index.
	if a.ToolsSHA256() != plain.ToolsSHA256() || len(a.QueryVectors()) != 2 || len(plain.QueryVectors()) != 0 {
		t.Fatal("tool/query accessors")
	}

	p := filepath.Join(t.TempDir(), "q.json")
	if err := a.Write(p); err != nil {
		t.Fatal(err)
	}
	got, err := Load(p, retrievaltest.CatalogHash, embed.Dev{}.Identity())
	if err != nil || !bytes.Equal(got.Bytes(), a.Bytes()) {
		t.Fatalf("load: %v", err)
	}
	qe, err := got.QueryEmbedder()
	if err != nil || qe.Identity() != got.Embedder() {
		t.Fatal(err)
	}
	want, _ := embed.Dev{}.Embed(ctx, []string{"list customers"})
	v, err := qe.Embed(ctx, []string{"list customers"})
	if err != nil || embed.Cosine(v[0], want[0]) < 1-1e-12 {
		t.Fatalf("stored vector differs: %v", err)
	}
	if _, err := qe.Embed(ctx, []string{"list customer"}); retrieval.FailureCode(err) != "index_stale" {
		t.Fatalf("unseen query: %v", err)
	}
	if _, err := plain.QueryEmbedder(); !errors.Is(err, retrieval.ErrStaleIndex) {
		t.Fatalf("plain index query embedder: %v", err)
	}
	var none *Index
	if _, err := none.QueryEmbedder(); !errors.Is(err, retrieval.ErrMissingIndex) {
		t.Fatal(err)
	}
}

func TestQueryVectorsInvalidInputs(t *testing.T) {
	c := retrievaltest.Catalog()
	for name, qs := range map[string][]string{"none": nil, "blank": {" \n"}, "long": {strings.Repeat("a", retrieval.MaxQueryBytes+1)},
		"utf8": {"\xff"}} {
		if _, err := BuildWithQueries(ctx, c, embed.Dev{}, qs, Limits{}); !errors.Is(err, ErrInvalid) {
			t.Errorf("%s: %v", name, err)
		}
	}
	if _, err := BuildWithQueries(ctx, c, embed.Dev{}, []string{"a", "b"}, Limits{MaxQueries: 1}); !errors.Is(err, ErrLimit) {
		t.Error(err)
	}
	// A lookup embedder without the query fails the build as index_stale.
	docs := map[string][]float64{}
	for _, tl := range c.Tools {
		d, _ := retrieval.ToolDocument(tl)
		v, _ := embed.Dev{}.Embed(ctx, []string{d})
		docs[embed.TextKey(d)] = v[0]
	}
	pre, err := embed.NewPrecomputed(embed.Dev{}.Identity(), docs)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := Build(ctx, c, pre, Limits{}); err != nil {
		t.Fatalf("lookup build: %v", err)
	}
	if _, err := BuildWithQueries(ctx, c, pre, []string{"unseen"}, Limits{}); !errors.Is(err, retrieval.ErrStaleIndex) {
		t.Fatalf("unseen query at build: %v", err)
	}
}

func TestQueryVectorsTamper(t *testing.T) {
	a := withQueries(t, "list customers")
	raw := a.Bytes()
	dir := t.TempDir()
	load := func(b []byte) error {
		p := filepath.Join(dir, "x.json")
		if err := os.WriteFile(p, b, 0o644); err != nil {
			t.Fatal(err)
		}
		_, err := Load(p, retrievaltest.CatalogHash, embed.Dev{}.Identity())
		return err
	}
	i := bytes.Index(raw, []byte(`"query_vectors"`))
	j := bytes.Index(raw[i:], []byte(`"vector":"`)) + i + len(`"vector":"`) + 10
	flipped := append([]byte(nil), raw...)
	flipped[j] ^= 0x01
	cases := map[string][]byte{
		"vector byte":    flipped,
		"plain format":   bytes.Replace(raw, []byte(`"format":"`+FormatQueries+`"`), []byte(`"format":"`+Format+`"`), 1),
		"queries format": bytes.Replace(build(t, retrievaltest.Catalog()).Bytes(), []byte(`"format":"`+Format+`"`), []byte(`"format":"`+FormatQueries+`"`), 1),
		"empty list":     bytes.Replace(build(t, retrievaltest.Catalog()).Bytes(), []byte(`"protocol_id"`), []byte(`"query_vectors":[],"protocol_id"`), 1),
	}
	for name, b := range cases {
		if bytes.Equal(b, raw) {
			t.Fatalf("%s: replacement did not apply", name)
		}
		if err := load(b); !errors.Is(err, retrieval.ErrStaleIndex) {
			t.Errorf("%s: %v", name, err)
		}
	}
}
