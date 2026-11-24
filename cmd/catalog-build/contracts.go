package main

import (
	"bytes"
	"encoding/json"
	"fmt"
	"strings"

	"mcpbench/internal/retrieval"
	"mcpbench/internal/retrieval/embed"
	"mcpbench/internal/retrieval/index"
)

// snapshotFromContracts resolves each catalog tool's input_ref against the
// schema's $defs (local references only, no cycles), mirroring the schemas the
// MCP server advertises. catalog_sha256 is the SHA-256 of the catalog file
// bytes (the contracts/manifest.json catalog_sha256).
func snapshotFromContracts(catRaw, schRaw []byte, catFile, schFile string) (index.Snapshot, error) {
	var cat struct {
		SchemaVersion  int    `json:"schema_version"`
		CatalogID      string `json:"catalog_id"`
		CatalogVersion string `json:"catalog_version"`
		Tools          []struct {
			Name        string `json:"name"`
			Description string `json:"description"`
			Domain      string `json:"domain"`
			Permission  string `json:"permission"`
			InputRef    string `json:"input_ref"`
			OutputRef   string `json:"output_ref"`
		} `json:"tools"`
		SmokeToolIDs []string `json:"smoke_tool_ids"`
	}
	dec := json.NewDecoder(bytes.NewReader(catRaw))
	dec.DisallowUnknownFields()
	if err := dec.Decode(&cat); err != nil || cat.SchemaVersion != 1 {
		return index.Snapshot{}, fmt.Errorf("%w: contract catalog: %v", index.ErrInvalid, err)
	}
	var root struct {
		Defs map[string]any `json:"$defs"`
	}
	sd := json.NewDecoder(bytes.NewReader(schRaw))
	sd.UseNumber()
	if err := sd.Decode(&root); err != nil || root.Defs == nil {
		return index.Snapshot{}, fmt.Errorf("%w: contract schema has no $defs", index.ErrInvalid)
	}
	s := index.Snapshot{CatalogID: cat.CatalogID, CatalogSHA256: sum(catRaw), CatalogVersion: cat.CatalogVersion,
		Kind: index.SnapshotKind, SchemaSHA256: sum(schRaw), SchemaVersion: 1,
		Source: index.SnapshotSource{CatalogFile: catFile, SchemaFile: schFile}}
	for _, t := range cat.Tools {
		v, err := expand(root.Defs, map[string]any{"$ref": t.InputRef}, 0)
		if err != nil {
			return index.Snapshot{}, fmt.Errorf("%w: tool %s: %v", index.ErrInvalid, t.Name, err)
		}
		b, err := json.Marshal(v)
		if err != nil {
			return index.Snapshot{}, err
		}
		s.Tools = append(s.Tools, index.SnapshotTool{ID: t.Name, Domain: t.Domain, Description: t.Description,
			Permission: t.Permission, InputSchema: b})
	}
	return s, nil
}

func expand(defs map[string]any, v any, depth int) (any, error) {
	if depth > 32 {
		return nil, fmt.Errorf("reference depth exceeded")
	}
	switch x := v.(type) {
	case map[string]any:
		if r, ok := x["$ref"].(string); ok {
			if len(x) != 1 || !strings.HasPrefix(r, "#/$defs/") {
				return nil, fmt.Errorf("unsupported $ref %q", r)
			}
			def, ok := defs[strings.TrimPrefix(r, "#/$defs/")]
			if !ok {
				return nil, fmt.Errorf("unknown $ref %q", r)
			}
			return expand(defs, def, depth+1)
		}
		out := map[string]any{}
		for k, c := range x {
			z, err := expand(defs, c, depth+1)
			if err != nil {
				return nil, err
			}
			out[k] = z
		}
		return out, nil
	case []any:
		out := make([]any, len(x))
		for i, c := range x {
			z, err := expand(defs, c, depth+1)
			if err != nil {
				return nil, err
			}
			out[i] = z
		}
		return out, nil
	default:
		return v, nil
	}
}

type toolSchema struct {
	ID                string `json:"id"`
	InputSchemaSHA256 string `json:"input_schema_sha256"`
}

type bm25 struct {
	BMilli  int    `json:"b_milli"`
	IDF     string `json:"idf"`
	K1Milli int    `json:"k1_milli"`
}

type buildLimits struct {
	MaxDims        int `json:"max_dims"`
	MaxSchemaBytes int `json:"max_schema_bytes"`
	MaxTools       int `json:"max_tools"`
}

// manifest records every hash an index depends on. It is deterministic (no
// timestamps or timings) and verified byte-for-byte by `verify --manifest`.
type manifest struct {
	AdmissionArtifact    string          `json:"admission_artifact,omitempty"`
	BM25                 bm25            `json:"bm25"`
	BuildLimits          buildLimits     `json:"build_limits"`
	CatalogID            string          `json:"catalog_id"`
	CatalogSHA256        string          `json:"catalog_sha256"`
	CatalogVersion       string          `json:"catalog_version"`
	Domains              []string        `json:"domains"`
	Embedder             embed.Identity  `json:"embedder"`
	EmbedderConfigSHA256 string          `json:"embedder_config_sha256"`
	EmbedderUse          string          `json:"embedder_use"`
	HeldOutQueries       string          `json:"held_out_queries,omitempty"`
	IndexBytes           int             `json:"index_bytes"`
	IndexFile            string          `json:"index_file"`
	IndexFormat          string          `json:"index_format"`
	IndexSHA256          string          `json:"index_sha256"`
	InputsSHA256         string          `json:"inputs_sha256,omitempty"`
	Kind                 string          `json:"kind"`
	MemoryMeasurement    string          `json:"memory_measurement"`
	Notice               string          `json:"notice"`
	PermissionsInIndex   bool            `json:"permissions_in_index"`
	ProtocolID           string          `json:"protocol_id"`
	Queries              []manifestQuery `json:"queries,omitempty"`
	SchemaSHA256         string          `json:"schema_sha256"`
	SchemaVersion        int             `json:"schema_version"`
	SemanticFindings     bool            `json:"semantic_findings"`
	SnapshotFile         string          `json:"snapshot_file"`
	SnapshotSHA256       string          `json:"snapshot_sha256"`
	Tokenizer            string          `json:"tokenizer"`
	ToolSchemas          []toolSchema    `json:"tool_schemas"`
	ToolsSHA256          string          `json:"tools_sha256"`
	VectorStorage        string          `json:"vector_storage"`
	VectorsFile          string          `json:"vectors_file,omitempty"`
	VectorsSHA256        string          `json:"vectors_sha256,omitempty"`
}

// manifestQuery names the development tasks whose prompt has a stored vector.
type manifestQuery struct {
	QuerySHA256 string   `json:"query_sha256"`
	TaskIDs     []string `json:"task_ids"`
}

func manifestFor(s index.Snapshot, snapRaw []byte, snapFile, indexFile string, idx *index.Index, lim index.Limits, info *prodInfo) manifest {
	id := idx.Embedder()
	m := manifest{
		BM25:        bm25{BMilli: index.BMilli, IDF: index.IDF, K1Milli: index.K1Milli},
		BuildLimits: buildLimits{MaxDims: lim.MaxDims, MaxSchemaBytes: lim.MaxSchemaBytes, MaxTools: lim.MaxTools},
		CatalogID:   s.CatalogID, CatalogSHA256: s.CatalogSHA256, CatalogVersion: s.CatalogVersion,
		Domains: idx.Domains(), Embedder: id, EmbedderConfigSHA256: id.ConfigSHA256,
		EmbedderUse: "unresolved", IndexBytes: len(idx.Bytes()), IndexFile: indexFile, IndexFormat: idx.Format(),
		IndexSHA256: idx.SHA256(), Kind: "mcpbench.index-manifest",
		MemoryMeasurement:  "UNRUN: T028 requires index memory measured after fresh T007 admission",
		PermissionsInIndex: false, ProtocolID: retrieval.ProtocolID, SchemaSHA256: s.SchemaSHA256,
		SchemaVersion: 1, SemanticFindings: false, SnapshotFile: snapFile, SnapshotSHA256: sum(snapRaw),
		Tokenizer: index.Tokenizer, ToolsSHA256: idx.ToolsSHA256(), VectorStorage: "in_process",
	}
	if id == (embed.Dev{}).Identity() {
		m.EmbedderUse = "tests_and_development_only"
		m.Notice = "Built with the lexical DEV embedder mcpbench-dev-hash v1 (feature-hashed word unigrams and character trigrams). " +
			"Vector scores from this index are lexical, not semantic: results must never be reported as semantic-strategy findings."
	}
	if info != nil && id == embed.Production() {
		m.AdmissionArtifact = admissionArtifact
		m.EmbedderUse = "production_precomputed_lookup"
		m.HeldOutQueries = heldOutNoticeText()
		m.InputsSHA256, m.VectorsFile, m.VectorsSHA256 = info.inputsSHA, info.vectorsFile, info.vectorsSHA
		m.Queries = info.queries
		m.SemanticFindings = true
		m.Notice = "Built with the pinned production embedder sentence-transformers/all-MiniLM-L6-v2 (revision and file hashes in " +
			"internal/retrieval/embed/production.json). Tool and query vectors were precomputed offline by tools/embedder; " +
			"the Go agent only looks query vectors up by SHA-256 and any unseen query fails as index_stale with no fallback."
	}
	for _, t := range s.Tools {
		m.ToolSchemas = append(m.ToolSchemas, toolSchema{ID: t.ID, InputSchemaSHA256: t.InputSchemaSHA256})
	}
	return m
}

func manifestBytes(m manifest) ([]byte, error) {
	var buf bytes.Buffer
	enc := json.NewEncoder(&buf)
	enc.SetEscapeHTML(false)
	enc.SetIndent("", "  ")
	if err := enc.Encode(m); err != nil {
		return nil, err
	}
	return buf.Bytes(), nil
}
