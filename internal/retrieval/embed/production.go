package embed

import (
	"bytes"
	"context"
	"crypto/sha256"
	_ "embed"
	"encoding/base64"
	"encoding/binary"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"math"
	"regexp"

	"mcpbench/internal/retrieval"
)

// productionJSON pins the production embedder (user decision 2026-11-20):
// sentence-transformers/all-MiniLM-L6-v2 at an exact revision and file hashes,
// run offline by tools/embedder. The Go side never computes these vectors; it
// only looks up vectors precomputed by that single pinned build step.
//
//go:embed production.json
var productionJSON []byte

type productionFile struct {
	Config   json.RawMessage `json:"config"`
	Identity Identity        `json:"identity"`
}

type pinned struct {
	config map[string]any
	id     Identity
}

var production = decodeProduction()

func decodeProduction() pinned {
	var f productionFile
	dec := json.NewDecoder(bytes.NewReader(productionJSON))
	dec.DisallowUnknownFields()
	if err := dec.Decode(&f); err != nil {
		panic(err)
	}
	var cfg map[string]any
	cd := json.NewDecoder(bytes.NewReader(f.Config))
	cd.UseNumber()
	if err := cd.Decode(&cfg); err != nil {
		panic(err)
	}
	h, err := ConfigHash(cfg)
	if err != nil || h != f.Identity.ConfigSHA256 {
		panic("embed: production.json config_sha256 does not match its config")
	}
	return pinned{cfg, f.Identity}
}

// Production is the pinned production embedder identity.
func Production() Identity { return production.id }

// ProductionConfig returns a fresh copy of the pinned production configuration
// whose ConfigHash is Production().ConfigSHA256.
func ProductionConfig() map[string]any { return decodeProduction().config }

// ErrUnseenText reports a text with no precomputed vector. It is a stale
// index (errors.Is(err, retrieval.ErrStaleIndex)): there is never a fallback.
var ErrUnseenText = fmt.Errorf("%w: text has no precomputed vector", retrieval.ErrStaleIndex)

// ErrVectors reports a precomputed vector set or vectors file that is not
// exactly what the pinned build step writes; it is a stale index.
var ErrVectors = fmt.Errorf("%w: invalid precomputed vectors", retrieval.ErrStaleIndex)

const normTolerance = 1e-9

var hexSHA = regexp.MustCompile(`^[0-9a-f]{64}$`)

// TextKey is the lookup key of a text: hex SHA-256 of its UTF-8 bytes.
func TextKey(text string) string {
	s := sha256.Sum256([]byte(text))
	return hex.EncodeToString(s[:])
}

// Precomputed is a lookup-only Embedder over vectors precomputed offline by the
// pinned build step, keyed by TextKey. It never computes a vector: any text
// without a stored vector fails with ErrUnseenText.
type Precomputed struct {
	id   Identity
	vecs map[string][]float64
}

// NewPrecomputed validates vectors (hex SHA-256 keys, Dimension values each,
// L2-normalized) and copies them.
func NewPrecomputed(id Identity, vectors map[string][]float64) (*Precomputed, error) {
	if id.ModelID == "" || id.Version == "" || id.Dimension <= 0 || id.Normalization != "l2" || !hexSHA.MatchString(id.ConfigSHA256) {
		return nil, fmt.Errorf("%w: identity", ErrVectors)
	}
	p := &Precomputed{id: id, vecs: make(map[string][]float64, len(vectors))}
	for k, v := range vectors {
		if !hexSHA.MatchString(k) || !normalized(v, id.Dimension) {
			return nil, fmt.Errorf("%w: vector %s", ErrVectors, k)
		}
		p.vecs[k] = append([]float64(nil), v...)
	}
	return p, nil
}

func (p *Precomputed) Identity() Identity { return p.id }

// Len is the number of stored vectors.
func (p *Precomputed) Len() int { return len(p.vecs) }

func (p *Precomputed) Embed(ctx context.Context, texts []string) ([][]float64, error) {
	if ctx.Err() != nil {
		return nil, ErrEmbed
	}
	out := make([][]float64, len(texts))
	for i, t := range texts {
		k := TextKey(t)
		v, ok := p.vecs[k]
		if !ok {
			return nil, fmt.Errorf("%w (text sha256 %s, embedder %s@%s)", ErrUnseenText, k, p.id.ModelID, p.id.Version)
		}
		out[i] = append([]float64(nil), v...)
	}
	return out, nil
}

func normalized(v []float64, dim int) bool {
	if len(v) != dim {
		return false
	}
	var n float64
	for _, x := range v {
		if math.IsNaN(x) || math.IsInf(x, 0) {
			return false
		}
		n += x * x
	}
	return n == 0 || math.Abs(math.Sqrt(n)-1) <= normTolerance
}

// VectorsFormat identifies a vectors file written by tools/embedder.
const VectorsFormat = "mcpbench-embedding-vectors-v1"

// VectorFile is a decoded vectors file: document (tool) and query vectors keyed
// by TextKey, the embedder identity and the SHA-256 of the exact inputs file
// bytes (cmd/catalog-build embed-inputs) they were computed from.
type VectorFile struct {
	Identity     Identity
	InputsSHA256 string
	Documents    map[string][]float64
	Queries      map[string][]float64
}

type vectorFileJSON struct {
	ContentSHA256 string           `json:"content_sha256"`
	Documents    map[string]string `json:"documents"`
	Format       string            `json:"format"`
	Identity     identityJSON      `json:"identity"`
	InputsSHA256 string            `json:"inputs_sha256"`
	Queries      map[string]string `json:"queries"`
}

type identityJSON struct {
	ConfigSHA256  string `json:"config_sha256"`
	Dimension     int    `json:"dimension"`
	ModelID       string `json:"model_id"`
	Normalization string `json:"normalization"`
	Version       string `json:"version"`
}

// ParseVectorFile accepts only the canonical bytes (sorted-key compact JSON
// plus one newline) of a vectors file for identity want, with every vector
// float64 little-endian base64 of want.Dimension L2-normalized values and
// content_sha256 the SHA-256 of canonical {"documents":...,"queries":...}.
func ParseVectorFile(raw []byte, want Identity) (VectorFile, error) {
	var j vectorFileJSON
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.DisallowUnknownFields()
	if dec.Decode(&j) != nil || dec.More() || j.Format != VectorsFormat || !hexSHA.MatchString(j.InputsSHA256) {
		return VectorFile{}, fmt.Errorf("%w: vectors file header", ErrVectors)
	}
	id := Identity{ModelID: j.Identity.ModelID, Version: j.Identity.Version, Dimension: j.Identity.Dimension,
		Normalization: j.Identity.Normalization, ConfigSHA256: j.Identity.ConfigSHA256}
	if id != want {
		return VectorFile{}, fmt.Errorf("%w: vectors file identity differs from the pinned embedder", retrieval.ErrStaleIndex)
	}
	vf := VectorFile{Identity: id, InputsSHA256: j.InputsSHA256, Documents: map[string][]float64{}, Queries: map[string][]float64{}}
	for _, part := range []struct {
		in  map[string]string
		out map[string][]float64
	}{{j.Documents, vf.Documents}, {j.Queries, vf.Queries}} {
		for k, s := range part.in {
			v, err := DecodeVector(s, id.Dimension)
			if err != nil || !hexSHA.MatchString(k) {
				return VectorFile{}, fmt.Errorf("%w: vector %s", ErrVectors, k)
			}
			part.out[k] = v
		}
	}
	canon, err := EncodeVectorFile(vf)
	if err != nil || !bytes.Equal(canon, raw) {
		return VectorFile{}, fmt.Errorf("%w: vectors file is not canonical", ErrVectors)
	}
	return vf, nil
}

// EncodeVectorFile is the canonical vectors file encoding.
func EncodeVectorFile(vf VectorFile) ([]byte, error) {
	j := vectorFileJSON{Documents: map[string]string{}, Format: VectorsFormat, InputsSHA256: vf.InputsSHA256,
		Identity: identityJSON{vf.Identity.ConfigSHA256, vf.Identity.Dimension, vf.Identity.ModelID,
			vf.Identity.Normalization, vf.Identity.Version}, Queries: map[string]string{}}
	for k, v := range vf.Documents {
		j.Documents[k] = EncodeVector(v)
	}
	for k, v := range vf.Queries {
		j.Queries[k] = EncodeVector(v)
	}
	content, err := json.Marshal(struct {
		Documents map[string]string `json:"documents"`
		Queries   map[string]string `json:"queries"`
	}{j.Documents, j.Queries})
	if err != nil {
		return nil, err
	}
	s := sha256.Sum256(content)
	j.ContentSHA256 = hex.EncodeToString(s[:])
	var buf bytes.Buffer
	enc := json.NewEncoder(&buf)
	enc.SetEscapeHTML(false)
	if err := enc.Encode(j); err != nil {
		return nil, err
	}
	return buf.Bytes(), nil
}

// EncodeVector is little-endian IEEE-754 float64, standard padded base64.
func EncodeVector(v []float64) string {
	b := make([]byte, 8*len(v))
	for i, x := range v {
		binary.LittleEndian.PutUint64(b[8*i:], math.Float64bits(x))
	}
	return base64.StdEncoding.EncodeToString(b)
}

// DecodeVector reverses EncodeVector and requires dim L2-normalized values.
func DecodeVector(s string, dim int) ([]float64, error) {
	b, err := base64.StdEncoding.Strict().DecodeString(s)
	if err != nil || len(b) != 8*dim {
		return nil, ErrVectors
	}
	v := make([]float64, dim)
	for i := range v {
		v[i] = math.Float64frombits(binary.LittleEndian.Uint64(b[8*i:]))
	}
	if !normalized(v, dim) {
		return nil, ErrVectors
	}
	return v, nil
}
