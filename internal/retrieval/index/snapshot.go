package index

import (
	"bytes"
	"encoding/json"
	"sort"

	"mcpbench/internal/retrieval"
)

// SnapshotKind identifies a frozen catalog snapshot file under catalog/.
const SnapshotKind = "mcpbench.catalog-snapshot"

// SnapshotTool is one tool with its fully resolved input schema.
type SnapshotTool struct {
	Description       string          `json:"description"`
	Domain            string          `json:"domain"`
	ID                string          `json:"id"`
	InputSchema       json.RawMessage `json:"input_schema"`
	InputSchemaSHA256 string          `json:"input_schema_sha256"`
	Permission        string          `json:"permission"`
}

// SnapshotSource names the contract files a snapshot was resolved from.
type SnapshotSource struct {
	CatalogFile string `json:"catalog_file"`
	SchemaFile  string `json:"schema_file"`
}

// Snapshot is a frozen, self-contained catalog: CatalogSHA256 is the trusted
// manifest hash of the source catalog (retrieval.Catalog.Hash) and
// SchemaSHA256 that of the schema file its input_ref values resolved against.
type Snapshot struct {
	CatalogID      string         `json:"catalog_id"`
	CatalogSHA256  string         `json:"catalog_sha256"`
	CatalogVersion string         `json:"catalog_version"`
	Kind           string         `json:"kind"`
	SchemaSHA256   string         `json:"schema_sha256"`
	SchemaVersion  int            `json:"schema_version"`
	Source         SnapshotSource `json:"source"`
	Tools          []SnapshotTool `json:"tools"`
}

// Canonical re-encodes JSON with sorted keys, compact separators, unescaped
// HTML characters and number literals preserved.
func Canonical(raw []byte) ([]byte, error) {
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.UseNumber()
	var v any
	if err := dec.Decode(&v); err != nil || dec.More() {
		return nil, ErrInvalid
	}
	return marshal(v)
}

// EncodeSnapshot canonicalizes every schema, sets its hash, sorts tools by ID
// and returns the snapshot as two-space-indented JSON plus a newline.
func EncodeSnapshot(s Snapshot) ([]byte, error) {
	s.Tools = append([]SnapshotTool(nil), s.Tools...)
	for i := range s.Tools {
		c, err := Canonical(s.Tools[i].InputSchema)
		if err != nil {
			return nil, err
		}
		s.Tools[i].InputSchema, s.Tools[i].InputSchemaSHA256 = c, sum(c)
	}
	sort.Slice(s.Tools, func(i, j int) bool { return s.Tools[i].ID < s.Tools[j].ID })
	var buf bytes.Buffer
	enc := json.NewEncoder(&buf)
	enc.SetEscapeHTML(false)
	enc.SetIndent("", "  ")
	if err := enc.Encode(s); err != nil {
		return nil, ErrInvalid
	}
	return buf.Bytes(), nil
}

// ParseSnapshot accepts only the exact EncodeSnapshot bytes of a valid
// snapshot and returns it with the retrieval.Catalog it describes. Each tool's
// InputSchema is its canonical schema bytes. Schemas are validated and the
// catalog checked against lim exactly as Build does.
func ParseSnapshot(raw []byte, lim Limits) (Snapshot, retrieval.Catalog, error) {
	lim = lim.withDefaults()
	var s Snapshot
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.DisallowUnknownFields()
	if dec.Decode(&s) != nil || dec.More() || s.Kind != SnapshotKind || s.SchemaVersion != 1 ||
		!hexSHA.MatchString(s.SchemaSHA256) {
		return Snapshot{}, retrieval.Catalog{}, ErrInvalid
	}
	if len(s.Tools) > lim.MaxTools {
		return Snapshot{}, retrieval.Catalog{}, ErrLimit
	}
	c := retrieval.Catalog{ID: s.CatalogID, Version: s.CatalogVersion, Hash: s.CatalogSHA256}
	for i, t := range s.Tools {
		if len(t.InputSchema) > 4*lim.MaxSchemaBytes { // indented form; canonical size checked below
			return Snapshot{}, retrieval.Catalog{}, ErrLimit
		}
		schema, err := Canonical(t.InputSchema)
		if err != nil || sum(schema) != t.InputSchemaSHA256 {
			return Snapshot{}, retrieval.Catalog{}, ErrInvalid
		}
		s.Tools[i].InputSchema = schema
		c.Tools = append(c.Tools, retrieval.Tool{ID: t.ID, Domain: t.Domain, Description: t.Description,
			Permission: t.Permission, InputSchema: schema})
	}
	if _, err := validCatalog(c, lim); err != nil {
		return Snapshot{}, retrieval.Catalog{}, err
	}
	again, err := EncodeSnapshot(s)
	if err != nil || !bytes.Equal(again, raw) {
		return Snapshot{}, retrieval.Catalog{}, ErrInvalid
	}
	return s, c, nil
}
