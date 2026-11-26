// Package index is the frozen in-process catalog index of protocol
// mcpbench-retrieval-v1 (T028). It holds, per tool, the BM25 statistics of the
// frozen tool document (retrieval.ToolDocument tokenized by embed.Tokenize) and
// the L2-normalized vector produced by one pinned embed.Embedder. It is the only
// building block T029 (semantic), T030 (hybrid) and T031 (hierarchical) use:
//
//	idx, err := index.Build(ctx, catalog, embedder, index.Limits{}) // or index.Load
//	err = idx.Check(req.Catalog, embedder.Identity())  // ErrMissingIndex / ErrStaleIndex
//	cands, denied, err := retrieval.Prepare(req)        // prefilter by trusted grants
//	kw, err := idx.BM25Scores(req.Query, cands)         // parallel to cands
//	vec, err := idx.CosineScores(queryVector, cands)    // parallel to cands
//	tools, scores := retrieval.Rank(cands, vec)
//	idx.Domains()                                       // sorted catalog domains
//
// Scoring: BM25 with k1 = 1.2, b = 0.75 and IDF ln(1 + (N - df + 0.5)/(df + 0.5))
// (computed with math.Log1p); N, df and the average document length come from
// the full catalog snapshot, while only the tools passed in are scored. Query
// terms are summed with multiplicity, in query order. Cosine is the dot product
// of L2-normalized vectors (embed.Cosine); a zero vector scores 0. Scores are
// returned parallel to the given tools; ordering is retrieval.Rank's job.
//
// Permissions are never derived from the index: it stores no permission,
// principal or grant data, and callers must still prefilter with
// retrieval.Prepare. Selection never authorizes a call.
//
// An Index is immutable after Build or Load; every accessor returns a copy.
// Its serialization is canonical JSON (see Bytes) and SHA256 covers the catalog
// hash, the tool schemas/documents, the embedder identity including
// config_sha256, the tokenizer and the BM25 parameters.
//
// BuildWithQueries additionally stores precomputed query vectors keyed by
// embed.TextKey(query) under format FormatQueries; SHA256 then covers them and
// QueryEmbedder serves them lookup-only (an unseen query is index_stale).
// Indexes without query vectors keep format Format and byte-identical bodies.
package index

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/base64"
	"encoding/binary"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"math"
	"regexp"
	"sort"
	"strings"
	"unicode/utf8"

	"mcpbench/internal/retrieval"
	"mcpbench/internal/retrieval/embed"
)

// Frozen identifiers recorded in, and required of, every index.
const (
	Format         = "mcpbench-index-v1"
	FormatQueries  = "mcpbench-index-v1-query-vectors"
	Tokenizer      = "mcpbench-lex-v1"
	K1Milli        = 1200
	BMilli         = 750
	IDF            = "ln_1_plus_n_minus_df_plus_half_over_df_plus_half"
	VectorEncoding = "float64_le_base64"
	normTolerance  = 1e-9
)

var (
	// ErrInvalid reports an invalid catalog, schema, embedder or query vector.
	ErrInvalid = fmt.Errorf("%w: invalid index input", retrieval.ErrInvalidRequest)
	// ErrLimit reports an input over a build/load limit.
	ErrLimit = fmt.Errorf("%w: index input limit exceeded", retrieval.ErrInvalidRequest)
	// ErrCorrupt reports a serialized index that fails its integrity check.
	// It is a stale index: errors.Is(ErrCorrupt, retrieval.ErrStaleIndex).
	ErrCorrupt = fmt.Errorf("%w: integrity check failed", retrieval.ErrStaleIndex)
)

// Limits bounds index inputs. A zero field takes its DefaultLimits value.
type Limits struct {
	MaxTools       int   // tools per catalog
	MaxSchemaBytes int   // bytes per tool input schema
	MaxDims        int   // embedder vector dimension
	MaxIndexBytes  int64 // serialized index bytes accepted by Load
	MaxQueries     int   // precomputed query vectors
}

// DefaultLimits covers the frozen 10/100/1000-tool catalogs.
func DefaultLimits() Limits {
	return Limits{MaxTools: 1000, MaxSchemaBytes: 64 << 10, MaxDims: 4096, MaxIndexBytes: 64 << 20, MaxQueries: 4096}
}

func (l Limits) withDefaults() Limits {
	d := DefaultLimits()
	if l.MaxTools <= 0 {
		l.MaxTools = d.MaxTools
	}
	if l.MaxSchemaBytes <= 0 {
		l.MaxSchemaBytes = d.MaxSchemaBytes
	}
	if l.MaxDims <= 0 {
		l.MaxDims = d.MaxDims
	}
	if l.MaxIndexBytes <= 0 {
		l.MaxIndexBytes = d.MaxIndexBytes
	}
	if l.MaxQueries <= 0 {
		l.MaxQueries = d.MaxQueries
	}
	return l
}

// Serialized layout. Fields are declared in bytewise key order so the encoding
// is sorted-key compact JSON; maps marshal with sorted keys; no floats appear
// except inside base64 vectors (little-endian IEEE-754 float64, Dimension each).
type identity struct {
	ConfigSHA256  string `json:"config_sha256"`
	Dimension     int    `json:"dimension"`
	ModelID       string `json:"model_id"`
	Normalization string `json:"normalization"`
	Version       string `json:"version"`
}

type bm25Params struct {
	BMilli  int    `json:"b_milli"`
	IDF     string `json:"idf"`
	K1Milli int    `json:"k1_milli"`
}

type toolEntry struct {
	DocLen            int            `json:"doc_len"`
	DocumentSHA256    string         `json:"document_sha256"`
	Domain            string         `json:"domain"`
	ID                string         `json:"id"`
	InputSchemaSHA256 string         `json:"input_schema_sha256"`
	TF                map[string]int `json:"tf"`
	Vector            string         `json:"vector"`
}

// queryEntry is one precomputed query vector, keyed by embed.TextKey(query).
type queryEntry struct {
	QuerySHA256 string `json:"query_sha256"`
	Vector      string `json:"vector"`
}

type body struct {
	BM25           bm25Params     `json:"bm25"`
	CatalogHash    string         `json:"catalog_hash"`
	CatalogID      string         `json:"catalog_id"`
	CatalogVersion string         `json:"catalog_version"`
	DF             map[string]int `json:"df"`
	Domains        []string       `json:"domains"`
	Embedder       identity       `json:"embedder"`
	Format         string         `json:"format"`
	N              int            `json:"n"`
	ProtocolID     string         `json:"protocol_id"`
	QueryVectors   []queryEntry   `json:"query_vectors,omitempty"`
	Tokenizer      string         `json:"tokenizer"`
	Tools          []toolEntry    `json:"tools"`
	ToolsSHA256    string         `json:"tools_sha256"`
	TotalDocLen    int            `json:"total_doc_len"`
	VectorEncoding string         `json:"vector_encoding"`
}

type envelope struct {
	Body        body   `json:"body"`
	IndexSHA256 string `json:"index_sha256"`
}

// Index is an immutable in-process catalog index.
type Index struct {
	b     body
	sha   string
	raw   []byte
	pos   map[string]int
	vec   [][]float64
	qvec  map[string][]float64
	avgdl float64
}

var (
	toolID = regexp.MustCompile(`^[a-z][a-z0-9_]{0,63}$`)
	hexSHA = regexp.MustCompile(`^[0-9a-f]{64}$`)
)

// Build indexes every tool of c with e. It is deterministic: equal inputs give
// equal Bytes and SHA256 regardless of catalog tool order.
func Build(ctx context.Context, c retrieval.Catalog, e embed.Embedder, lim Limits) (*Index, error) {
	return buildIndex(ctx, retrieval.ProtocolID, c, e, nil, lim)
}

// BuildFor is Build recording protocol (retrieval.ProtocolID or
// retrieval.ProtocolV2ID, T049) as the index body protocol_id. Only the
// recorded ID differs: v2 inherits every v1 ranking and index rule.
func BuildFor(ctx context.Context, protocol string, c retrieval.Catalog, e embed.Embedder, lim Limits) (*Index, error) {
	return buildIndex(ctx, protocol, c, e, nil, lim)
}

// BuildWithQueriesFor is BuildWithQueries recording protocol (see BuildFor).
func BuildWithQueriesFor(ctx context.Context, protocol string, c retrieval.Catalog, e embed.Embedder, queries []string, lim Limits) (*Index, error) {
	if len(queries) == 0 {
		return nil, ErrInvalid
	}
	return buildIndex(ctx, protocol, c, e, queries, lim)
}

// BuildWithQueries is Build plus one stored vector per distinct query, embedded
// by e and keyed by embed.TextKey. The body then has format FormatQueries and
// its query_vectors are covered by SHA256. queries must be non-empty; each is a
// valid retrieval query (non-blank UTF-8 of at most retrieval.MaxQueryBytes).
// Loading such an index gives a lookup-only query embedder (QueryEmbedder).
func BuildWithQueries(ctx context.Context, c retrieval.Catalog, e embed.Embedder, queries []string, lim Limits) (*Index, error) {
	if len(queries) == 0 {
		return nil, ErrInvalid
	}
	return buildIndex(ctx, retrieval.ProtocolID, c, e, queries, lim)
}

func buildIndex(ctx context.Context, protocol string, c retrieval.Catalog, e embed.Embedder, queries []string, lim Limits) (*Index, error) {
	lim = lim.withDefaults()
	if e == nil || !retrieval.KnownProtocol(protocol) {
		return nil, ErrInvalid
	}
	id := e.Identity()
	if err := checkIdentity(id, lim); err != nil {
		return nil, err
	}
	tools, err := validCatalog(c, lim)
	if err != nil {
		return nil, err
	}
	docs := make([]string, len(tools))
	b := body{
		BM25: bm25Params{BMilli: BMilli, IDF: IDF, K1Milli: K1Milli}, CatalogHash: c.Hash,
		CatalogID: c.ID, CatalogVersion: c.Version, DF: map[string]int{}, Embedder: toIdentity(id),
		Format: Format, N: len(tools), ProtocolID: protocol, Tokenizer: Tokenizer,
		Tools: make([]toolEntry, len(tools)), ToolsSHA256: toolsDigest(tools), VectorEncoding: VectorEncoding,
	}
	domains := map[string]bool{}
	for i, t := range tools {
		doc, err := retrieval.ToolDocument(t)
		if err != nil {
			return nil, ErrInvalid
		}
		docs[i] = doc
		tf := map[string]int{}
		toks := embed.Tokenize(doc)
		for _, tok := range toks {
			tf[tok]++
		}
		for term := range tf {
			b.DF[term]++
		}
		b.TotalDocLen += len(toks)
		domains[t.Domain] = true
		b.Tools[i] = toolEntry{DocLen: len(toks), DocumentSHA256: sum([]byte(doc)), Domain: t.Domain,
			ID: t.ID, InputSchemaSHA256: sum(t.InputSchema), TF: tf}
	}
	for d := range domains {
		b.Domains = append(b.Domains, d)
	}
	sort.Strings(b.Domains)
	vecs, err := e.Embed(ctx, docs)
	if err != nil {
		return nil, fmt.Errorf("%w: embed: %v", ErrInvalid, err)
	}
	if len(vecs) != len(docs) {
		return nil, ErrInvalid
	}
	for i, v := range vecs {
		if !normalized(v, id.Dimension) {
			return nil, ErrInvalid
		}
		b.Tools[i].Vector = encodeVector(v)
	}
	if len(queries) > 0 {
		qs, err := distinctQueries(queries, lim)
		if err != nil {
			return nil, err
		}
		qv, err := e.Embed(ctx, qs)
		if err != nil {
			return nil, fmt.Errorf("%w: embed queries: %w", ErrInvalid, err)
		}
		if len(qv) != len(qs) {
			return nil, ErrInvalid
		}
		b.Format = FormatQueries
		b.QueryVectors = make([]queryEntry, len(qs))
		for i, v := range qv {
			if !normalized(v, id.Dimension) {
				return nil, ErrInvalid
			}
			b.QueryVectors[i] = queryEntry{QuerySHA256: embed.TextKey(qs[i]), Vector: encodeVector(v)}
		}
	}
	return fromBody(b)
}

// distinctQueries validates queries and returns them deduplicated, ordered by
// embed.TextKey.
func distinctQueries(queries []string, lim Limits) ([]string, error) {
	byKey := map[string]string{}
	for _, q := range queries {
		if strings.TrimSpace(q) == "" || len(q) > retrieval.MaxQueryBytes || !utf8.ValidString(q) {
			return nil, ErrInvalid
		}
		byKey[embed.TextKey(q)] = q
	}
	if len(byKey) > lim.MaxQueries {
		return nil, ErrLimit
	}
	keys := make([]string, 0, len(byKey))
	for k := range byKey {
		keys = append(keys, k)
	}
	sort.Strings(keys)
	out := make([]string, len(keys))
	for i, k := range keys {
		out[i] = byKey[k]
	}
	return out, nil
}

func checkIdentity(id embed.Identity, lim Limits) error {
	if id.Dimension > lim.MaxDims {
		return ErrLimit
	}
	if id.ModelID == "" || id.Version == "" || id.Normalization != "l2" || id.Dimension <= 0 ||
		!hexSHA.MatchString(id.ConfigSHA256) {
		return ErrInvalid
	}
	return nil
}

// validCatalog checks the catalog and returns its tools sorted by ID.
func validCatalog(c retrieval.Catalog, lim Limits) ([]retrieval.Tool, error) {
	if len(c.Tools) > lim.MaxTools {
		return nil, ErrLimit
	}
	if len(c.Tools) == 0 || !hexSHA.MatchString(c.Hash) || c.ID == "" || c.Version == "" {
		return nil, ErrInvalid
	}
	tools := append([]retrieval.Tool(nil), c.Tools...)
	sort.Slice(tools, func(i, j int) bool { return tools[i].ID < tools[j].ID })
	for i, t := range tools {
		if !toolID.MatchString(t.ID) || (i > 0 && tools[i-1].ID == t.ID) || t.Domain == "" ||
			t.Permission == "" || t.Description == "" || !utf8.ValidString(t.Domain+t.Description) {
			return nil, ErrInvalid
		}
		if err := ValidateSchema(t.InputSchema, lim.MaxSchemaBytes); err != nil {
			return nil, err
		}
	}
	return tools, nil
}

// toolsDigest hashes what the index derives from each tool (never permission).
func toolsDigest(sorted []retrieval.Tool) string {
	type rec struct {
		Description       string `json:"description"`
		Domain            string `json:"domain"`
		ID                string `json:"id"`
		InputSchemaSHA256 string `json:"input_schema_sha256"`
	}
	rs := make([]rec, len(sorted))
	for i, t := range sorted {
		rs[i] = rec{t.Description, t.Domain, t.ID, sum(t.InputSchema)}
	}
	b, _ := marshal(rs)
	return sum(b)
}

func fromBody(b body) (*Index, error) {
	bb, err := marshal(b)
	if err != nil {
		return nil, ErrInvalid
	}
	idx := &Index{b: b, sha: sum(bb), pos: map[string]int{}, vec: make([][]float64, len(b.Tools))}
	raw, err := marshal(envelope{Body: b, IndexSHA256: idx.sha})
	if err != nil {
		return nil, ErrInvalid
	}
	idx.raw = append(raw, '\n')
	for i, t := range b.Tools {
		idx.pos[t.ID] = i
		if idx.vec[i], err = decodeVector(t.Vector, b.Embedder.Dimension); err != nil {
			return nil, err
		}
	}
	if len(b.QueryVectors) > 0 {
		idx.qvec = make(map[string][]float64, len(b.QueryVectors))
	}
	for i, q := range b.QueryVectors {
		if !hexSHA.MatchString(q.QuerySHA256) || (i > 0 && b.QueryVectors[i-1].QuerySHA256 >= q.QuerySHA256) {
			return nil, ErrCorrupt
		}
		if idx.qvec[q.QuerySHA256], err = decodeVector(q.Vector, b.Embedder.Dimension); err != nil {
			return nil, err
		}
	}
	idx.avgdl = float64(b.TotalDocLen) / float64(b.N)
	return idx, nil
}

// Check reports whether idx may serve catalog c with embedder identity id:
// ErrMissingIndex for a nil index, ErrStaleIndex when the catalog hash, the
// tool documents/schemas or the embedder identity differ. Call it per selection.
func (idx *Index) Check(c retrieval.Catalog, id embed.Identity) error {
	if idx == nil {
		return retrieval.ErrMissingIndex
	}
	if c.Hash != idx.b.CatalogHash || toIdentity(id) != idx.b.Embedder {
		return retrieval.ErrStaleIndex
	}
	tools := append([]retrieval.Tool(nil), c.Tools...)
	sort.Slice(tools, func(i, j int) bool { return tools[i].ID < tools[j].ID })
	if toolsDigest(tools) != idx.b.ToolsSHA256 {
		return retrieval.ErrStaleIndex
	}
	return nil
}

// BM25Scores scores each given tool against query, parallel to tools. A tool
// absent from the index is ErrStaleIndex. A score of 0 means no term matched.
func (idx *Index) BM25Scores(query string, tools []retrieval.Tool) ([]float64, error) {
	if idx == nil {
		return nil, retrieval.ErrMissingIndex
	}
	terms := embed.Tokenize(query)
	idf := map[string]float64{}
	n := float64(idx.b.N)
	for _, t := range terms {
		df := float64(idx.b.DF[t])
		idf[t] = math.Log1p((n - df + 0.5) / (df + 0.5))
	}
	k1, b := float64(K1Milli)/1000, float64(BMilli)/1000
	out := make([]float64, len(tools))
	for i, t := range tools {
		j, ok := idx.pos[t.ID]
		if !ok {
			return nil, retrieval.ErrStaleIndex
		}
		e := idx.b.Tools[j]
		norm := k1 * (1 - b + b*float64(e.DocLen)/idx.avgdl)
		var s float64
		for _, term := range terms {
			if f := float64(e.TF[term]); f > 0 {
				s += idf[term] * f * (k1 + 1) / (f + norm)
			}
		}
		out[i] = s
	}
	return out, nil
}

// CosineScores scores each given tool against an L2-normalized (or zero)
// query vector from the index's embedder, parallel to tools.
func (idx *Index) CosineScores(query []float64, tools []retrieval.Tool) ([]float64, error) {
	if idx == nil {
		return nil, retrieval.ErrMissingIndex
	}
	if !normalized(query, idx.b.Embedder.Dimension) {
		return nil, ErrInvalid
	}
	out := make([]float64, len(tools))
	for i, t := range tools {
		j, ok := idx.pos[t.ID]
		if !ok {
			return nil, retrieval.ErrStaleIndex
		}
		out[i] = embed.Cosine(query, idx.vec[j])
	}
	return out, nil
}

// Domains returns the catalog's distinct tool domains, bytewise ascending.
func (idx *Index) Domains() []string { return append([]string(nil), idx.b.Domains...) }

// ToolIDs returns every indexed tool ID, bytewise ascending.
func (idx *Index) ToolIDs() []string {
	out := make([]string, len(idx.b.Tools))
	for i, t := range idx.b.Tools {
		out[i] = t.ID
	}
	return out
}

// Format is the body format: Format, or FormatQueries when query vectors are stored.
func (idx *Index) Format() string { return idx.b.Format }

// ProtocolID is the retrieval protocol the index was built for.
func (idx *Index) ProtocolID() string { return idx.b.ProtocolID }

// QueryVectors returns a copy of the stored query vectors keyed by
// embed.TextKey(query); it is empty for an index without query vectors.
func (idx *Index) QueryVectors() map[string][]float64 {
	out := make(map[string][]float64, len(idx.qvec))
	for k, v := range idx.qvec {
		out[k] = append([]float64(nil), v...)
	}
	return out
}

// QueryEmbedder is the lookup-only query embedder over the stored query
// vectors, with the index's embedder identity. Any query not stored fails with
// embed.ErrUnseenText (index_stale). An index without query vectors is stale
// for this use (ErrStaleIndex).
func (idx *Index) QueryEmbedder() (*embed.Precomputed, error) {
	if idx == nil {
		return nil, retrieval.ErrMissingIndex
	}
	if len(idx.qvec) == 0 {
		return nil, fmt.Errorf("%w: index has no precomputed query vectors", retrieval.ErrStaleIndex)
	}
	return embed.NewPrecomputed(idx.Embedder(), idx.qvec)
}

// SHA256 is the hex SHA-256 of the canonical index body (CostTrace.IndexSHA256).
func (idx *Index) SHA256() string { return idx.sha }

// ToolsSHA256 hashes every tool's ID, domain, description and input schema bytes.
func (idx *Index) ToolsSHA256() string { return idx.b.ToolsSHA256 }

// CatalogHash is the catalog snapshot hash the index was built from.
func (idx *Index) CatalogHash() string { return idx.b.CatalogHash }

// Embedder is the identity of the embedder the index was built with.
func (idx *Index) Embedder() embed.Identity {
	e := idx.b.Embedder
	return embed.Identity{ModelID: e.ModelID, Version: e.Version, Dimension: e.Dimension,
		Normalization: e.Normalization, ConfigSHA256: e.ConfigSHA256}
}

// Bytes is the canonical serialization: compact sorted-key JSON
// {"body":{...},"index_sha256":"<sha256 of body bytes>"} plus one newline.
func (idx *Index) Bytes() []byte { return append([]byte(nil), idx.raw...) }

func toIdentity(id embed.Identity) identity {
	return identity{id.ConfigSHA256, id.Dimension, id.ModelID, id.Normalization, id.Version}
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

func encodeVector(v []float64) string {
	b := make([]byte, 8*len(v))
	for i, x := range v {
		binary.LittleEndian.PutUint64(b[8*i:], math.Float64bits(x))
	}
	return base64.StdEncoding.EncodeToString(b)
}

func decodeVector(s string, dim int) ([]float64, error) {
	b, err := base64.StdEncoding.Strict().DecodeString(s)
	if err != nil || len(b) != 8*dim {
		return nil, ErrCorrupt
	}
	v := make([]float64, dim)
	for i := range v {
		v[i] = math.Float64frombits(binary.LittleEndian.Uint64(b[8*i:]))
	}
	if !normalized(v, dim) {
		return nil, ErrCorrupt
	}
	return v, nil
}

func marshal(v any) ([]byte, error) {
	var buf bytes.Buffer
	enc := json.NewEncoder(&buf)
	enc.SetEscapeHTML(false)
	if err := enc.Encode(v); err != nil {
		return nil, err
	}
	return bytes.TrimSuffix(buf.Bytes(), []byte("\n")), nil
}

func sum(b []byte) string {
	s := sha256.Sum256(b)
	return hex.EncodeToString(s[:])
}
