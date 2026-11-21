// Package mocktools holds the typed SAFE MOCK implementations of the generated
// distractor tools in the T033 scaled catalogs (catalog/scaled/).
//
// A mock is read-only and side-effect-free by construction: this package
// imports no database, network, filesystem, process or billing code, holds no
// mutable state after New, and returns either a fixed canonical JSON result or
// a typed mock_tool error. It never writes billing state.
//
// Authorization follows the existing per-call ACL model: every Call checks the
// caller's trusted grants (never model arguments) against the tool's catalog
// permission before validating arguments against the tool's frozen input schema.
//
// The package does NOT register itself with the MCP server; wiring into
// internal/mcp is a separate, reviewed integration step.
package mocktools

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"regexp"
	"sort"

	"github.com/google/jsonschema-go/jsonschema"
)

// Kind and SchemaVersion identify a mocks file under catalog/scaled/.
const (
	Kind          = "mcpbench.scaled-catalog-mocks"
	SchemaVersion = 1
)

// Modes of a mock.
const (
	ModeFixedResult = "fixed_result"
	ModeMockError   = "mock_error"
)

// ErrorCode is the typed error code returned by ModeMockError mocks.
const ErrorCode = "mock_tool"

// SideEffectsNone is the only accepted Spec.SideEffects value.
const SideEffectsNone = "none"

var (
	// ErrInvalid reports a malformed mocks file or snapshot pairing.
	ErrInvalid = errors.New("mocktools: invalid mocks")
	// ErrUnknownTool reports a call to a tool without a mock.
	ErrUnknownTool = errors.New("mocktools: unknown tool")
)

// Error is a bounded tool error with the same JSON shape as billing.Error.
type Error struct {
	Code      string `json:"code"`
	Message   string `json:"message"`
	Retryable bool   `json:"retryable"`
}

func (e *Error) Error() string { return e.Code + ": " + e.Message }

// Spec is one generated tool's mock. ReadOnly must be true and SideEffects
// "none"; Result is present (a canonical JSON object) only for fixed_result.
type Spec struct {
	ID          string          `json:"id"`
	Mode        string          `json:"mode"`
	Permission  string          `json:"permission"`
	ReadOnly    bool            `json:"read_only"`
	Result      json.RawMessage `json:"result,omitempty"`
	SideEffects string          `json:"side_effects"`
}

// File is the serialized mocks file bound to one catalog snapshot.
type File struct {
	CatalogID     string `json:"catalog_id"`
	CatalogSHA256 string `json:"catalog_sha256"`
	Kind          string `json:"kind"`
	SchemaVersion int    `json:"schema_version"`
	Tools         []Spec `json:"tools"`
}

// Tool is the catalog view of a tool the registry needs (ID, permission and
// frozen input schema bytes).
type Tool struct {
	ID          string
	Permission  string
	InputSchema json.RawMessage
}

var toolID = regexp.MustCompile(`^[a-z][a-z0-9_]{0,63}$`)

type entry struct {
	spec   Spec
	schema *jsonschema.Resolved
}

// Registry is an immutable set of mocks. It is safe for concurrent use.
type Registry struct {
	catalogSHA string
	tools      map[string]entry
}

// Encode returns the canonical two-space-indented encoding of f (tools sorted
// by ID) plus a newline.
func Encode(f File) ([]byte, error) {
	f.Tools = append([]Spec(nil), f.Tools...)
	sort.Slice(f.Tools, func(i, j int) bool { return f.Tools[i].ID < f.Tools[j].ID })
	if f.Tools == nil {
		f.Tools = []Spec{}
	}
	for i := range f.Tools {
		if f.Tools[i].Result != nil {
			c, err := compact(f.Tools[i].Result)
			if err != nil {
				return nil, err
			}
			f.Tools[i].Result = c
		}
	}
	var buf bytes.Buffer
	enc := json.NewEncoder(&buf)
	enc.SetEscapeHTML(false)
	enc.SetIndent("", "  ")
	if err := enc.Encode(f); err != nil {
		return nil, ErrInvalid
	}
	return buf.Bytes(), nil
}

// Parse accepts only the exact Encode bytes of a valid mocks file.
func Parse(raw []byte) (File, error) {
	var f File
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.DisallowUnknownFields()
	if dec.Decode(&f) != nil || dec.More() || f.Kind != Kind || f.SchemaVersion != SchemaVersion {
		return File{}, ErrInvalid
	}
	again, err := Encode(f)
	if err != nil || !bytes.Equal(again, raw) {
		return File{}, ErrInvalid
	}
	return f, nil
}

// New builds a registry for the catalog tools that are mocked. Every spec must
// name a catalog tool with the same permission; real is the set of real tool
// IDs, which must never be mocked; every catalog tool outside real must have a
// mock. Specs must be read-only with no side effects.
func New(f File, catalogTools []Tool, real map[string]bool) (*Registry, error) {
	if f.Kind != Kind || f.SchemaVersion != SchemaVersion || f.CatalogSHA256 == "" {
		return nil, ErrInvalid
	}
	byID := map[string]Tool{}
	for _, t := range catalogTools {
		if _, dup := byID[t.ID]; dup {
			return nil, fmt.Errorf("%w: duplicate catalog tool %q", ErrInvalid, t.ID)
		}
		byID[t.ID] = t
	}
	r := &Registry{catalogSHA: f.CatalogSHA256, tools: map[string]entry{}}
	for _, s := range f.Tools {
		t, ok := byID[s.ID]
		if !ok || real[s.ID] || !toolID.MatchString(s.ID) || s.Permission != t.Permission || s.Permission == "" {
			return nil, fmt.Errorf("%w: tool %q", ErrInvalid, s.ID)
		}
		if _, dup := r.tools[s.ID]; dup || !s.ReadOnly || s.SideEffects != SideEffectsNone {
			return nil, fmt.Errorf("%w: tool %q not read-only/side-effect-free", ErrInvalid, s.ID)
		}
		switch s.Mode {
		case ModeFixedResult:
			var obj map[string]any
			if s.Result == nil || json.Unmarshal(s.Result, &obj) != nil || obj == nil {
				return nil, fmt.Errorf("%w: tool %q result", ErrInvalid, s.ID)
			}
		case ModeMockError:
			if s.Result != nil {
				return nil, fmt.Errorf("%w: tool %q error mock has a result", ErrInvalid, s.ID)
			}
		default:
			return nil, fmt.Errorf("%w: tool %q mode", ErrInvalid, s.ID)
		}
		var js jsonschema.Schema
		if json.Unmarshal(t.InputSchema, &js) != nil {
			return nil, fmt.Errorf("%w: tool %q schema", ErrInvalid, s.ID)
		}
		rs, err := js.Resolve(nil)
		if err != nil {
			return nil, fmt.Errorf("%w: tool %q schema", ErrInvalid, s.ID)
		}
		s.Result = append(json.RawMessage(nil), s.Result...)
		r.tools[s.ID] = entry{spec: s, schema: rs}
	}
	for id := range byID {
		if _, ok := r.tools[id]; !ok && !real[id] {
			return nil, fmt.Errorf("%w: catalog tool %q has no mock", ErrInvalid, id)
		}
	}
	return r, nil
}

// Has reports whether id is a mocked tool.
func (r *Registry) Has(id string) bool { _, ok := r.tools[id]; return ok }

// IDs returns the mocked tool IDs in ascending order.
func (r *Registry) IDs() []string {
	out := make([]string, 0, len(r.tools))
	for id := range r.tools {
		out = append(out, id)
	}
	sort.Strings(out)
	return out
}

// CatalogSHA256 is the catalog snapshot hash the mocks are bound to.
func (r *Registry) CatalogSHA256() string { return r.catalogSHA }

// Call executes one mock. grants are the caller's trusted permissions from the
// run mapping. It returns a fresh copy of the fixed result, or an *Error with
// code authorization_denied, invalid_arguments or mock_tool. It touches no
// state; repeated calls give identical results.
func (r *Registry) Call(grants []string, id string, args json.RawMessage) (json.RawMessage, error) {
	e, ok := r.tools[id]
	if !ok {
		return nil, ErrUnknownTool
	}
	granted := false
	for _, g := range grants {
		if g == e.spec.Permission {
			granted = true
			break
		}
	}
	if !granted {
		return nil, &Error{Code: "authorization_denied", Message: "authorization_denied"}
	}
	dec := json.NewDecoder(bytes.NewReader(args))
	var v any
	if len(args) == 0 || dec.Decode(&v) != nil || dec.More() {
		return nil, &Error{Code: "invalid_arguments", Message: "invalid_arguments"}
	}
	if _, isObj := v.(map[string]any); !isObj || e.schema.Validate(v) != nil {
		return nil, &Error{Code: "invalid_arguments", Message: "invalid_arguments"}
	}
	if e.spec.Mode == ModeMockError {
		return nil, &Error{Code: ErrorCode, Message: ErrorCode}
	}
	return append(json.RawMessage(nil), e.spec.Result...), nil
}

func compact(raw []byte) ([]byte, error) {
	var buf bytes.Buffer
	if err := json.Compact(&buf, raw); err != nil {
		return nil, ErrInvalid
	}
	return buf.Bytes(), nil
}
