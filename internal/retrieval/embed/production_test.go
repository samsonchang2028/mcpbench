package embed

import (
	"context"
	"errors"
	"math"
	"strings"
	"testing"

	"mcpbench/internal/retrieval"
)

const pinnedConfigSHA256 = "bfefeccb7abaadf81c859321491b344c269e3739f62abfe400481a2fc5afaba5"

func TestProductionIdentityPinned(t *testing.T) {
	id := Production()
	h, err := ConfigHash(ProductionConfig())
	if err != nil {
		t.Fatal(err)
	}
	if h != pinnedConfigSHA256 || id.ConfigSHA256 != pinnedConfigSHA256 {
		t.Fatalf("config_sha256 %s / identity %s, want %s", h, id.ConfigSHA256, pinnedConfigSHA256)
	}
	want := Identity{ModelID: "sentence-transformers/all-MiniLM-L6-v2", Version: "1110a243fdf4706b3f48f1d95db1a4f5529b4d41",
		Dimension: 384, Normalization: "l2", ConfigSHA256: pinnedConfigSHA256}
	if id != want {
		t.Fatalf("identity %+v", id)
	}
	cfg := ProductionConfig()
	if cfg["revision"] != id.Version || cfg["model_id"] != id.ModelID || cfg["max_seq_length"].(interface{ String() string }).String() != "256" {
		t.Fatalf("config/identity mismatch: %v", cfg)
	}
	files := cfg["files"].(map[string]any)
	for _, f := range []string{"onnx/model.onnx", "tokenizer.json", "config.json", "tokenizer_config.json", "modules.json",
		"sentence_bert_config.json", "1_Pooling/config.json"} {
		if e, ok := files[f].(map[string]any); !ok || !hexSHA.MatchString(e["sha256"].(string)) {
			t.Fatalf("file %s not pinned", f)
		}
	}
	rt := cfg["runtime"].(map[string]any)
	if rt["onnxruntime"] != "1.32.0" || rt["tokenizers"] != "0.23.3" || rt["numpy"] != "2.5.5" ||
		rt["intra_op_num_threads"].(interface{ String() string }).String() != "1" ||
		rt["inter_op_num_threads"].(interface{ String() string }).String() != "1" {
		t.Fatalf("runtime %v", rt)
	}
	// A copy: callers cannot alter the pinned config.
	cfg["revision"] = "x"
	if ProductionConfig()["revision"] == "x" {
		t.Fatal("ProductionConfig is not a copy")
	}
}

func unit(dim, hot int) []float64 {
	v := make([]float64, dim)
	v[hot] = 1
	return v
}

func TestPrecomputedLookupOnly(t *testing.T) {
	id := Production()
	p, err := NewPrecomputed(id, map[string][]float64{TextKey("known"): unit(384, 3)})
	if err != nil {
		t.Fatal(err)
	}
	got, err := p.Embed(context.Background(), []string{"known"})
	if err != nil || len(got) != 1 || got[0][3] != 1 {
		t.Fatalf("%v %v", got, err)
	}
	got[0][3] = 7 // copies only
	if again, _ := p.Embed(context.Background(), []string{"known"}); again[0][3] != 1 {
		t.Fatal("stored vector mutated through result")
	}
	for _, q := range []string{"unknown", "known ", "Known"} {
		_, err := p.Embed(context.Background(), []string{"known", q})
		if !errors.Is(err, ErrUnseenText) || !errors.Is(err, retrieval.ErrStaleIndex) || retrieval.FailureCode(err) != "index_stale" {
			t.Fatalf("%q: %v", q, err)
		}
		if strings.Contains(err.Error(), q+" ") {
			t.Fatal("error leaks text")
		}
	}
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	if _, err := p.Embed(ctx, []string{"known"}); !errors.Is(err, ErrEmbed) {
		t.Fatal(err)
	}
	if p.Identity() != id || p.Len() != 1 {
		t.Fatal("identity/len")
	}
}

func TestPrecomputedRejectsBadVectors(t *testing.T) {
	id := Production()
	half := unit(384, 0)
	half[0] = 0.5
	nan := unit(384, 0)
	nan[1] = math.NaN()
	for name, m := range map[string]map[string][]float64{
		"dim":     {TextKey("a"): unit(10, 0)},
		"norm":    {TextKey("a"): half},
		"nan":     {TextKey("a"): nan},
		"bad key": {"A": unit(384, 0)},
	} {
		if _, err := NewPrecomputed(id, m); !errors.Is(err, ErrVectors) {
			t.Errorf("%s: %v", name, err)
		}
	}
	bad := id
	bad.ConfigSHA256 = "nope"
	if _, err := NewPrecomputed(bad, nil); !errors.Is(err, ErrVectors) {
		t.Error(err)
	}
}

func TestVectorFileCanonicalRoundTrip(t *testing.T) {
	id := Production()
	vf := VectorFile{Identity: id, InputsSHA256: strings.Repeat("a", 64),
		Documents: map[string][]float64{TextKey("d2"): unit(384, 2), TextKey("d1"): unit(384, 1)},
		Queries:   map[string][]float64{TextKey("q"): unit(384, 5)}}
	raw, err := EncodeVectorFile(vf)
	if err != nil {
		t.Fatal(err)
	}
	got, err := ParseVectorFile(raw, id)
	if err != nil || len(got.Documents) != 2 || len(got.Queries) != 1 || got.InputsSHA256 != vf.InputsSHA256 {
		t.Fatalf("%+v %v", got, err)
	}
	for name, b := range map[string][]byte{
		"no newline": raw[:len(raw)-1],
		"indented":   []byte(strings.Replace(string(raw), `{"content_sha256"`, `{ "content_sha256"`, 1)),
		"flipped":    []byte(strings.Replace(string(raw), `"format":"`+VectorsFormat, `"format":"x`, 1)),
		"extra":      []byte(strings.Replace(string(raw), `{"content_sha256"`, `{"x":1,"content_sha256"`, 1)),
		"digest":     flipDigest(raw),
	} {
		if string(b) == string(raw) {
			t.Fatalf("%s: replacement did not apply", name)
		}
		if _, err := ParseVectorFile(b, id); !errors.Is(err, retrieval.ErrStaleIndex) {
			t.Errorf("%s accepted: %v", name, err)
		}
	}
	other := id
	other.ConfigSHA256 = strings.Repeat("b", 64)
	if _, err := ParseVectorFile(raw, other); !errors.Is(err, retrieval.ErrStaleIndex) {
		t.Error("identity mismatch accepted")
	}
	// A non-normalized stored vector is rejected.
	bad := vf
	bad.Queries = map[string][]float64{TextKey("q"): make([]float64, 384)}
	bad.Queries[TextKey("q")][0] = 2
	raw2, _ := EncodeVectorFile(bad)
	if _, err := ParseVectorFile(raw2, id); !errors.Is(err, ErrVectors) {
		t.Error("non-normalized vector accepted")
	}
}

// flipDigest changes the first hex digit of content_sha256, keeping it hex.
func flipDigest(raw []byte) []byte {
	b := append([]byte(nil), raw...)
	i := len(`{"content_sha256":"`)
	if b[i] == '0' {
		b[i] = '1'
	} else {
		b[i] = '0'
	}
	return b
}
