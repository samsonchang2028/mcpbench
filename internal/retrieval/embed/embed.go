// Package embed defines the pinned embedder identity used by retrieval
// strategies and the frozen offline development embedder (T026 protocol
// mcpbench-retrieval-v1). The development embedder is for tests and
// development only. The production embedder (production.go) is lookup-only:
// its vectors are precomputed offline by tools/embedder.
package embed

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"hash/fnv"
	"math"
	"strings"
	"unicode"
)

// Identity pins an embedder configuration. ConfigSHA256 is the SHA-256 of the
// canonical (sorted-key, compact) JSON of the full frozen configuration; an
// index built under one identity is stale under any other.
type Identity struct {
	ModelID       string `json:"model_id"`
	Version       string `json:"version"`
	Dimension     int    `json:"dimension"`
	Normalization string `json:"normalization"`
	ConfigSHA256  string `json:"config_sha256"`
}

// Embedder returns one L2-normalized vector of Identity().Dimension per text.
type Embedder interface {
	Identity() Identity
	Embed(ctx context.Context, texts []string) ([][]float64, error)
}

// Tokenize implements frozen tokenizer mcpbench-lex-v1: Unicode simple
// lowercase, tokens are maximal runs of Unicode letters or digits, no stopwords
// and no stemming. It is shared by BM25 and the development embedder.
func Tokenize(s string) []string {
	return strings.FieldsFunc(strings.Map(unicode.ToLower, s), func(r rune) bool {
		return !unicode.IsLetter(r) && !unicode.IsDigit(r)
	})
}

// DevConfig is the exact frozen development embedder configuration, matching
// embedders.development.identity in contracts/retrieval/v1/protocol.json.
func DevConfig() map[string]any {
	return map[string]any{
		"model_id":      "mcpbench-dev-hash",
		"version":       "1",
		"dimension":     DevDimension,
		"normalization": "l2",
		"features":      []string{"word_unigram", "char_trigram_padded"},
		"feature_hash":  "fnv1a_64",
		"bucket":        "hash_mod_dimension",
		"sign":          "hash_bit_63",
		"weighting":     "raw_count",
		"tokenizer":     "mcpbench-lex-v1",
	}
}

// DevDimension is the frozen development vector dimension.
const DevDimension = 256

// ConfigHash hashes an ASCII configuration the same way as the Python
// contracts' canonical_hash (sorted keys, compact separators).
func ConfigHash(config map[string]any) (string, error) {
	b, err := json.Marshal(config)
	if err != nil {
		return "", err
	}
	sum := sha256.Sum256(b)
	return hex.EncodeToString(sum[:]), nil
}

// Dev is the deterministic stdlib-only feature-hashed embedder.
type Dev struct{}

var devIdentity = func() Identity {
	h, err := ConfigHash(DevConfig())
	if err != nil {
		panic(err)
	}
	return Identity{"mcpbench-dev-hash", "1", DevDimension, "l2", h}
}()

func (Dev) Identity() Identity { return devIdentity }

// ErrEmbed reports a cancelled or invalid embedding request.
var ErrEmbed = errors.New("embed: request failed")

func (Dev) Embed(ctx context.Context, texts []string) ([][]float64, error) {
	if ctx.Err() != nil {
		return nil, ErrEmbed
	}
	out := make([][]float64, len(texts))
	for i, text := range texts {
		out[i] = devVector(text)
	}
	return out, nil
}

func devVector(text string) []float64 {
	v := make([]float64, DevDimension)
	add := func(feature string) {
		h := fnv.New64a()
		h.Write([]byte(feature))
		sum := h.Sum64()
		sign := 1.0
		if sum>>63 == 1 {
			sign = -1
		}
		v[sum%DevDimension] += sign
	}
	for _, tok := range Tokenize(text) {
		add("w:" + tok)
		r := []rune("^" + tok + "$")
		for j := 0; j+3 <= len(r); j++ {
			add("c:" + string(r[j:j+3]))
		}
	}
	var norm float64
	for _, x := range v {
		norm += x * x
	}
	if norm == 0 {
		return v // zero vector: cosine score 0 by protocol
	}
	norm = math.Sqrt(norm)
	for j := range v {
		v[j] /= norm
	}
	return v
}

// Cosine is the dot product of two L2-normalized vectors of equal length.
func Cosine(a, b []float64) float64 {
	if len(a) != len(b) {
		return 0
	}
	var s float64
	for i := range a {
		s += a[i] * b[i]
	}
	return s
}
