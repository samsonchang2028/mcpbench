// Package scaled deterministically generates the T033 scaled catalogs (10, 100
// and 1000 tools) as strict supersets of the frozen ten-tool snapshot, together
// with their typed safe mocks, lexical development-embedder indexes and
// manifests. It is offline: no network, database, model or container.
//
// The size-10 catalog is the real ten-tool snapshot byte for byte. Larger sizes
// add fictional distractors, spread round-robin over the five core domains
// (snapshot format v1 cannot declare extra domains, so none are added), each
// backed by a read-only mock (internal/mcp/mocktools). Catalogs nest:
// the distractors of size 100 are the first 90 of size 1000.
package scaled

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"sort"
	"strings"

	"mcpbench/internal/mcp/mocktools"
	"mcpbench/internal/retrieval"
	"mcpbench/internal/retrieval/embed"
	"mcpbench/internal/retrieval/index"
)

const (
	Generator        = "mcpbench-catalog-gen"
	GeneratorVersion = "1"
	// DefaultSeed is the frozen generation seed recorded in every manifest.
	DefaultSeed uint64 = 20261120
	ManifestKind       = "mcpbench.scaled-catalog-manifest"
	RealCount          = 10
	// EmbedderLabel names the only embedder available offline.
	EmbedderLabel = "mcpbench-dev-hash v1 (lexical development embedder; not semantic)"
	// PermRead and PermDraft are the catalog permissions of the ACL model.
	PermRead  = "billing:read"
	PermDraft = "billing:draft"
)

// MaxDistractors is the longest sequence (size 1000); every size takes a prefix.
const MaxDistractors = 1000 - RealCount

const perDomainCap = (MaxDistractors + 4) / 5

// Sizes are the frozen catalog sizes.
var Sizes = []int{10, 100, 1000}

// ErrInvalid reports an invalid real snapshot or size.
var ErrInvalid = errors.New("scaled: invalid input")

// Output is every artifact of one catalog size.
type Output struct {
	Size     int
	Snapshot []byte
	Mocks    []byte
	Index    []byte
	Manifest []byte
	Catalog  retrieval.Catalog
}

// Paths returns the repository-relative file names of size n under dir.
func Paths(dir string, n int) (snapshot, mocks, idx, manifest string) {
	p := fmt.Sprintf("%s/%d.", strings.TrimSuffix(dir, "/"), n)
	return p + "snapshot.json", p + "mocks.json", p + "dev-index.json", p + "manifest.json"
}

// RealSubset parses the real snapshot and returns it with the SHA-256 of the
// canonical JSON of its tools (sorted by ID, canonical schemas).
func RealSubset(realRaw []byte) (index.Snapshot, string, error) {
	s, _, err := index.ParseSnapshot(realRaw, index.DefaultLimits())
	if err != nil || len(s.Tools) != RealCount {
		return index.Snapshot{}, "", fmt.Errorf("%w: real snapshot: %v", ErrInvalid, err)
	}
	return s, toolsSHA(s.Tools), nil
}

// ToolsSHA256 is the real_subset_sha256 rule applied to tools: the SHA-256 of
// their canonical JSON sorted by ID.
func ToolsSHA256(tools []index.SnapshotTool) string { return toolsSHA(tools) }

func toolsSHA(tools []index.SnapshotTool) string {
	ts := append([]index.SnapshotTool(nil), tools...)
	sort.Slice(ts, func(i, j int) bool { return ts[i].ID < ts[j].ID })
	b, _ := json.Marshal(ts)
	c, _ := index.Canonical(b)
	return sum(c)
}

// Distractor is one generated tool and its mock.
type Distractor struct {
	Tool index.SnapshotTool
	Mock mocktools.Spec
}

// Distractors returns the deterministic ordered sequence of n distractors for
// seed. Any prefix of a longer sequence equals the shorter sequence. IDs never
// collide with real.
func Distractors(seed uint64, n int, real map[string]bool) ([]Distractor, error) {
	if n < 0 || n > MaxDistractors {
		return nil, fmt.Errorf("%w: %d distractors", ErrInvalid, n)
	}
	pools := make([][]Distractor, len(domains))
	r := newRNG(seed)
	for di, d := range domains {
		var cur, pool []Distractor
		seen := map[string]bool{}
		for _, c := range d.curated {
			seen[c.id] = true
			cur = append(cur, makeTool(r, d, c.id, c.desc, c.verb))
		}
		var cands []struct{ id, desc, verb string }
		for _, p := range prefixes {
			for _, v := range readVerbs {
				for _, nn := range d.nouns {
					for _, q := range qualifiers {
						cands = append(cands, cand(p.slug, p.text, v, nn, q.slug, q.text))
					}
				}
			}
			if d.id == "invoices" {
				for _, v := range draftVerbs {
					for _, nn := range []noun{d.nouns[0], d.nouns[2]} { // invoice, draft invoice
						for _, q := range qualifiers[:3] {
							cands = append(cands, cand(p.slug, p.text, v, nn, q.slug, q.text))
						}
					}
				}
			}
		}
		r.shuffle(len(cands), func(i, j int) { cands[i], cands[j] = cands[j], cands[i] })
		for _, c := range cands {
			if seen[c.id] || real[c.id] || len(c.id) > 64 {
				continue
			}
			seen[c.id] = true
			pool = append(pool, makeTool(r, d, c.id, c.desc, c.verb))
			if len(cur)+len(pool) >= perDomainCap { // fixed cap: rng use never depends on n
				break
			}
		}
		pools[di] = append(cur, pool...)
	}
	out := make([]Distractor, 0, n)
	for i := 0; len(out) < n; i++ {
		p := pools[i%len(pools)]
		k := i / len(pools)
		if k >= len(p) {
			return nil, fmt.Errorf("%w: vocabulary exhausted", ErrInvalid)
		}
		if real[p[k].Tool.ID] {
			return nil, fmt.Errorf("%w: distractor collides with real tool %q", ErrInvalid, p[k].Tool.ID)
		}
		out = append(out, p[k])
	}
	return out, nil
}

func cand(pslug, ptext string, v verb, n noun, qslug, qtext string) struct{ id, desc, verb string } {
	id := pslug + "_" + v.slug + "_" + n.slug
	if qslug != "" {
		id += "_" + qslug
	}
	return struct{ id, desc, verb string }{id, fmt.Sprintf(v.tmpl, n.text, qtext+ptext), v.slug}
}

func isDraftVerb(v string) bool { return v == "prepare" || v == "stage" || v == "validate" }

// makeTool builds a distractor's schema and mock. Draft verbs get billing:draft
// and a mock_tool error; get-like verbs a mock_tool error; others a fixed result.
func makeTool(r *rng, d domainVocab, id, desc, v string) Distractor {
	props := map[string]any{}
	required := []string{}
	add := func(name string, s any, req bool) {
		props[name] = s
		if req {
			required = append(required, name)
		}
	}
	perm, mode := PermRead, mocktools.ModeFixedResult
	var result any
	switch {
	case isDraftVerb(v):
		perm, mode = PermDraft, mocktools.ModeMockError
		add("customer_id", businessID(), true)
		add("invoice_date", dateProp(), r.intn(2) == 0)
		if r.intn(2) == 0 {
			add("memo", map[string]any{"type": "string", "minLength": 1, "maxLength": 256}, false)
		}
	case v == "get" || v == "lookup" || v == "fetch" || v == "describe":
		mode = mocktools.ModeMockError
		add(d.idProp, businessID(), true)
		if r.intn(3) == 0 {
			add("include_archived", map[string]any{"type": "boolean"}, false)
		}
	case v == "search" || v == "find":
		add("query", map[string]any{"type": "string", "minLength": 1, "maxLength": 128}, true)
		add("limit", limitProp(), false)
		result = map[string]any{"next_cursor": nil, "records": []any{}}
	case v == "count":
		if r.intn(2) == 0 {
			add("customer_id", businessID(), false)
		}
		add("date_from", dateProp(), false)
		add("date_to", dateProp(), false)
		result = map[string]any{"count": 0}
	case v == "export":
		add("format", map[string]any{"enum": []any{"csv", "json"}}, true)
		add("date_from", dateProp(), false)
		add("date_to", dateProp(), false)
		result = map[string]any{"records": []any{}, "summary": "No fictional records match."}
	default: // list, browse, preview, summarize
		add("cursor", cursorProp(), false)
		add("limit", limitProp(), false)
		if r.intn(2) == 0 {
			add("customer_id", businessID(), false)
		}
		if r.intn(2) == 0 {
			add("date_from", dateProp(), false)
			add("date_to", dateProp(), false)
		}
		if r.intn(3) == 0 {
			add("status", map[string]any{"enum": []any{"active", "inactive"}}, false)
		}
		if v == "summarize" || v == "preview" {
			result = map[string]any{"records": []any{}, "summary": "No fictional records match."}
		} else {
			result = map[string]any{"next_cursor": nil, "records": []any{}}
		}
	}
	sort.Strings(required)
	schema, _ := json.Marshal(map[string]any{"additionalProperties": false, "properties": props,
		"required": required, "type": "object"})
	schema, _ = index.Canonical(schema)
	m := mocktools.Spec{ID: id, Mode: mode, Permission: perm, ReadOnly: true, SideEffects: mocktools.SideEffectsNone}
	if result != nil {
		m.Result, _ = json.Marshal(result)
	}
	return Distractor{
		Tool: index.SnapshotTool{Description: desc, Domain: d.id, ID: id, InputSchema: schema,
			InputSchemaSHA256: sum(schema), Permission: perm},
		Mock: m,
	}
}

func businessID() map[string]any {
	return map[string]any{"type": "string", "minLength": 1, "maxLength": 64, "pattern": "^[A-Z][A-Z0-9_-]{0,63}$"}
}
func dateProp() map[string]any {
	return map[string]any{"type": "string", "format": "date", "pattern": "^[0-9]{4}-[0-9]{2}-[0-9]{2}$"}
}
func limitProp() map[string]any { return map[string]any{"type": "integer", "minimum": 1, "maximum": 100} }
func cursorProp() map[string]any {
	return map[string]any{"anyOf": []any{map[string]any{"type": "string", "minLength": 1, "maxLength": 128,
		"pattern": "^[A-Za-z0-9_-]{1,128}$"}, map[string]any{"type": "null"}}}
}

// Generate builds every artifact of catalog size n from the real snapshot
// bytes. realPath and dir are the repository-relative labels written into the
// snapshot source and manifest. Equal inputs give equal bytes.
func Generate(ctx context.Context, realRaw []byte, realPath, dir string, seed uint64, n int) (Output, error) {
	if n < RealCount || n > index.DefaultLimits().MaxTools {
		return Output{}, fmt.Errorf("%w: size %d", ErrInvalid, n)
	}
	real, realSHA, err := RealSubset(realRaw)
	if err != nil {
		return Output{}, err
	}
	realIDs := map[string]bool{}
	for _, t := range real.Tools {
		realIDs[t.ID] = true
	}
	ds, err := Distractors(seed, n-RealCount, realIDs)
	if err != nil {
		return Output{}, err
	}
	snapPath, mocksPath, idxPath, _ := Paths(dir, n)
	snap := real
	if n > RealCount {
		snap.Tools = append([]index.SnapshotTool(nil), real.Tools...)
		var gen []index.SnapshotTool
		for _, d := range ds {
			gen = append(gen, d.Tool)
		}
		snap.Tools = append(snap.Tools, gen...)
		snap.CatalogID = fmt.Sprintf("billing-scaled-%d", n)
		snap.CatalogVersion = "1"
		snap.CatalogSHA256 = catalogSHA(GeneratorVersion, seed, n, realSHA, snap.Tools)
		snap.Source = index.SnapshotSource{
			CatalogFile: fmt.Sprintf("generated:%s/%s?seed=%d&size=%d&real=%s", Generator, GeneratorVersion, seed, n, realPath),
			SchemaFile:  real.Source.SchemaFile,
		}
	}
	snapRaw, err := index.EncodeSnapshot(snap)
	if err != nil {
		return Output{}, err
	}
	if n == RealCount && !bytes.Equal(snapRaw, realRaw) {
		return Output{}, fmt.Errorf("%w: real snapshot is not canonical", ErrInvalid)
	}
	parsed, cat, err := index.ParseSnapshot(snapRaw, index.DefaultLimits())
	if err != nil {
		return Output{}, err
	}
	mf := mocktools.File{CatalogID: parsed.CatalogID, CatalogSHA256: parsed.CatalogSHA256, Kind: mocktools.Kind,
		SchemaVersion: mocktools.SchemaVersion}
	for _, d := range ds {
		mf.Tools = append(mf.Tools, d.Mock)
	}
	mocksRaw, err := mocktools.Encode(mf)
	if err != nil {
		return Output{}, err
	}
	if _, err := mocktools.New(mf, MockTools(cat), realIDs); err != nil {
		return Output{}, err
	}
	e := embed.Dev{}
	idx, err := index.Build(ctx, cat, e, index.DefaultLimits())
	if err != nil {
		return Output{}, err
	}
	m := manifest{
		BuildCommand: fmt.Sprintf("go run ./cmd/catalog-gen generate --real %s --out-dir %s --seed %d --sizes %d",
			realPath, dir, seed, n),
		CatalogID: parsed.CatalogID, CatalogSHA256: parsed.CatalogSHA256, CatalogVersion: parsed.CatalogVersion,
		Domains: idx.Domains(), DomainPolicy: "core_five_only: snapshot format v1 has no domain declarations; no extra domains generated",
		Embedder: idx.Embedder(), EmbedderLabel: EmbedderLabel, EmbedderUse: "tests_and_development_only",
		GeneratedToolCount: len(ds), Generator: Generator, GeneratorVersion: GeneratorVersion,
		IndexFile: idxPath, IndexFormat: index.Format, IndexSHA256: idx.SHA256(), IndexToolsSHA256: idx.ToolsSHA256(),
		Kind: ManifestKind, MemoryMeasurement: "UNRUN: index memory after fresh T007 admission not measured",
		MocksFile: mocksPath, MocksSHA256: sum(mocksRaw), Nested: "generated tools are the first (size - 10) entries of one seeded sequence: 10 ⊂ 100 ⊂ 1000",
		RealSource: realPath, RealSourceSHA256: sum(realRaw), RealSubsetSHA256: realSHA, RealToolCount: RealCount,
		SchemaVersion: 1, Seed: seed, SemanticFindings: false, Size: n, SnapshotFile: snapPath, SnapshotSHA256: sum(snapRaw),
		Tokenizer: index.Tokenizer,
	}
	if n > RealCount {
		m.CatalogSHA256Rule = "sha256(canonical{generator,generator_version,real_subset_sha256,seed,size,tools:[{description,domain,id,input_schema_sha256,permission}] by id})"
	} else {
		m.CatalogSHA256Rule = "real ten-tool snapshot catalog_sha256 (contracts manifest hash)"
	}
	manRaw, err := encodeIndented(m)
	if err != nil {
		return Output{}, err
	}
	return Output{Size: n, Snapshot: snapRaw, Mocks: mocksRaw, Index: idx.Bytes(), Manifest: manRaw, Catalog: cat}, nil
}

// MockTools adapts a catalog for mocktools.New.
func MockTools(c retrieval.Catalog) []mocktools.Tool {
	out := make([]mocktools.Tool, len(c.Tools))
	for i, t := range c.Tools {
		out[i] = mocktools.Tool{ID: t.ID, Permission: t.Permission, InputSchema: t.InputSchema}
	}
	return out
}

func catalogSHA(version string, seed uint64, n int, realSHA string, tools []index.SnapshotTool) string {
	type rec struct {
		Description       string `json:"description"`
		Domain            string `json:"domain"`
		ID                string `json:"id"`
		InputSchemaSHA256 string `json:"input_schema_sha256"`
		Permission        string `json:"permission"`
	}
	rs := make([]rec, len(tools))
	for i, t := range tools {
		c, _ := index.Canonical(t.InputSchema)
		rs[i] = rec{t.Description, t.Domain, t.ID, sum(c), t.Permission}
	}
	sort.Slice(rs, func(i, j int) bool { return rs[i].ID < rs[j].ID })
	b, _ := json.Marshal(map[string]any{"generator": Generator, "generator_version": version,
		"real_subset_sha256": realSHA, "seed": seed, "size": n, "tools": rs})
	c, _ := index.Canonical(b)
	return sum(c)
}

type manifest struct {
	BuildCommand       string         `json:"build_command"`
	CatalogID          string         `json:"catalog_id"`
	CatalogSHA256      string         `json:"catalog_sha256"`
	CatalogSHA256Rule  string         `json:"catalog_sha256_rule"`
	CatalogVersion     string         `json:"catalog_version"`
	DomainPolicy       string         `json:"domain_policy"`
	Domains            []string       `json:"domains"`
	Embedder           embed.Identity `json:"embedder"`
	EmbedderLabel      string         `json:"embedder_label"`
	EmbedderUse        string         `json:"embedder_use"`
	GeneratedToolCount int            `json:"generated_tool_count"`
	Generator          string         `json:"generator"`
	GeneratorVersion   string         `json:"generator_version"`
	IndexFile          string         `json:"index_file"`
	IndexFormat        string         `json:"index_format"`
	IndexSHA256        string         `json:"index_sha256"`
	IndexToolsSHA256   string         `json:"index_tools_sha256"`
	Kind               string         `json:"kind"`
	MemoryMeasurement  string         `json:"memory_measurement"`
	MocksFile          string         `json:"mocks_file"`
	MocksSHA256        string         `json:"mocks_sha256"`
	Nested             string         `json:"nested"`
	RealSource         string         `json:"real_source"`
	RealSourceSHA256   string         `json:"real_source_sha256"`
	RealSubsetSHA256   string         `json:"real_subset_sha256"`
	RealToolCount      int            `json:"real_tool_count"`
	SchemaVersion      int            `json:"schema_version"`
	Seed               uint64         `json:"seed"`
	SemanticFindings   bool           `json:"semantic_findings"`
	Size               int            `json:"size"`
	SnapshotFile       string         `json:"snapshot_file"`
	SnapshotSHA256     string         `json:"snapshot_sha256"`
	Tokenizer          string         `json:"tokenizer"`
}

func encodeIndented(v any) ([]byte, error) {
	b, err := json.Marshal(v)
	if err != nil {
		return nil, err
	}
	c, err := index.Canonical(b)
	if err != nil {
		return nil, err
	}
	var buf bytes.Buffer
	if err := json.Indent(&buf, c, "", "  "); err != nil {
		return nil, err
	}
	buf.WriteByte('\n')
	return buf.Bytes(), nil
}

// FullContextBytes is the compact JSON size of the model "tools" array a
// full_context exposure sends for the tools granted by grants, in tool-ID
// order, in the same shape as internal/agent (ollama.Tool: type "function",
// function {name, description, parameters}) with HTML escaping off.
func FullContextBytes(c retrieval.Catalog, grants []string) (bytesLen, tools int) {
	type fn struct {
		Name        string          `json:"name"`
		Description string          `json:"description,omitempty"`
		Parameters  json.RawMessage `json:"parameters,omitempty"`
	}
	type tool struct {
		Type     string `json:"type"`
		Function fn     `json:"function"`
	}
	ok := map[string]bool{}
	for _, g := range grants {
		ok[g] = true
	}
	ts := append([]retrieval.Tool(nil), c.Tools...)
	sort.Slice(ts, func(i, j int) bool { return ts[i].ID < ts[j].ID })
	var arr []tool
	for _, t := range ts {
		if ok[t.Permission] {
			arr = append(arr, tool{"function", fn{t.ID, t.Description, t.InputSchema}})
		}
	}
	var buf bytes.Buffer
	enc := json.NewEncoder(&buf)
	enc.SetEscapeHTML(false)
	_ = enc.Encode(arr)
	return buf.Len() - 1, len(arr)
}

func sum(b []byte) string {
	s := sha256.Sum256(b)
	return hex.EncodeToString(s[:])
}

// rng is splitmix64: a fixed, documented algorithm so sequences never depend
// on the Go version's math/rand implementation.
type rng struct{ s uint64 }

func newRNG(seed uint64) *rng { return &rng{seed} }

func (r *rng) next() uint64 {
	r.s += 0x9e3779b97f4a7c15
	z := r.s
	z = (z ^ (z >> 30)) * 0xbf58476d1ce4e5b9
	z = (z ^ (z >> 27)) * 0x94d049bb133111eb
	return z ^ (z >> 31)
}

// intn returns a uniform value in [0, n) by rejection sampling.
func (r *rng) intn(n int) int {
	un := uint64(n)
	limit := ^uint64(0) - (^uint64(0) % un)
	for {
		if v := r.next(); v < limit {
			return int(v % un)
		}
	}
}

func (r *rng) shuffle(n int, swap func(i, j int)) {
	for i := n - 1; i > 0; i-- {
		swap(i, r.intn(i+1))
	}
}
