package agent

import (
	"bytes"
	"context"
	_ "embed"
	"encoding/json"
	"errors"
	"fmt"
	"mcpbench/internal/catalog/scaled"
	"mcpbench/internal/catalog/served"
	"mcpbench/internal/ollama"
	"mcpbench/internal/retrieval"
	"mcpbench/internal/retrieval/embed"
	"mcpbench/internal/retrieval/hierarchical"
	"mcpbench/internal/retrieval/index"
	"os"
	"time"
)

// Exposure cohort identities. The choice is trusted launch configuration
// (code option or cmd/agent flag), never model output. The frozen AgentRequest
// v1 has no field for it: carrying it in the request needs a contract version.
const (
	// ExposureSmoke3 is the default: the three smoke tools in MCP list order,
	// byte-identical to the pre-seam exposure.
	ExposureSmoke3 = "smoke3"
	// ExposureFullContextTen is retrieval.FullContextSelector over the ten-tool
	// catalog in tool-ID order. It is a distinct cohort from ExposureSmoke3.
	ExposureFullContextTen = "full_context_ten"
)

//go:embed catalog.json
var catalogBytes []byte

//go:embed ten-tool.snapshot.json
var snapshotBytes []byte

// snapshotCatalog is the trusted ten-tool snapshot the indexes were built from.
func snapshotCatalog() (retrieval.Catalog, error) {
	_, c, e := index.ParseSnapshot(snapshotBytes, index.DefaultLimits())
	if e != nil || c.Hash != CatalogSHA256() {
		return retrieval.Catalog{}, invalid
	}
	return c, nil
}

// Exposure configures how tools are selected once before the first model turn.
type Exposure struct {
	Name     string
	Selector retrieval.Selector
	// Grants is the trusted principal -> permission mapping used by the
	// selector prefilter. The MCP server ACL still applies independently.
	Grants map[string][]string
	// Trace, when set, receives the selection's cost trace (SelectionTrace).
	Trace func(retrieval.CostTrace) error

	// Pinned exposures (see PinnedExposure) carry their loaded index state.
	pinned   bool
	index    *index.Index
	embedder embed.Embedder
	indexErr error
	// catalogSize is the served catalog the loaded index binds.
	catalogSize int
	// protocol is the trusted run protocol ("" is mcpbench-retrieval-v1) and
	// family the served catalog family it implies ("" is family 1). Both are
	// launch configuration (PinnedExposureProtocol), never request or model input.
	protocol, family string
}

// DefaultGrants is the trusted run mapping for the two frozen principals.
func DefaultGrants() map[string][]string {
	return map[string][]string{"billing-reader": {"billing:read"}, "billing-drafter": {"billing:read", "billing:draft"}}
}

// V2Grants is the protocol-v2 (T049) trusted run mapping: both principals are
// also granted workspace:read for the breadth tools of catalog family 2.
func V2Grants() map[string][]string {
	g := DefaultGrants()
	for k := range g {
		g[k] = append(g[k], scaled.PermWorkspaceRead)
	}
	return g
}

// Protocol is the exposure's run protocol ID.
func (x Exposure) Protocol() string {
	if x.protocol == "" {
		return retrieval.ProtocolID
	}
	return x.protocol
}

// catalogFamily is the served catalog family of the exposure.
func (x Exposure) catalogFamily() string {
	if x.family == "" {
		return served.FamilyV1
	}
	return x.family
}

// LegacySmoke3 preserves the original three-tool exposure exactly.
func LegacySmoke3() Exposure { return Exposure{Name: ExposureSmoke3, Selector: smoke3Selector{}} }

// FullContextTen exposes every authorized catalog schema, untruncated.
func FullContextTen() Exposure {
	return Exposure{Name: ExposureFullContextTen, Selector: retrieval.FullContextSelector{}, Grants: DefaultGrants()}
}

// ExposureByName resolves a trusted launch-configuration name.
func ExposureByName(name string) (Exposure, error) {
	switch name {
	case "", ExposureSmoke3:
		return LegacySmoke3(), nil
	case ExposureFullContextTen:
		return FullContextTen(), nil
	case ExposureFullContext:
		return PinnedExposure(ExposureFullContext, nil, nil, nil)
	}
	return Exposure{}, invalid
}

func (x Exposure) legacy() bool { return x.Name == ExposureSmoke3 }

// Pinned reports whether the exposure requires a request retrieval pin and
// emits Event v3.
func (x Exposure) Pinned() bool { return x.pinned }

func (x Exposure) strategy() string {
	if x.pinned {
		return x.Name
	}
	return x.Selector.Strategy()
}

// smoke3Selector keeps the already validated MCP list order (it does not sort
// by tool ID) so that default exposure bytes and hashes are unchanged.
type smoke3Selector struct{}

func (smoke3Selector) Strategy() string { return retrieval.FullContext }
func (smoke3Selector) Select(ctx context.Context, req retrieval.Request) (retrieval.Selection, error) {
	if len(req.History) != 0 {
		return retrieval.Selection{}, retrieval.ErrHistoryNotAllowed
	}
	tr := retrieval.NewTrace(retrieval.FullContext, req, req.Catalog.Tools, 0)
	tr.ExposedIDs = append([]string{}, tr.CandidateIDs...)
	tr.Scores = make([]float64, len(req.Catalog.Tools))
	return retrieval.Selection{Tools: req.Catalog.Tools, Scores: make([]float64, len(req.Catalog.Tools)), Trace: tr}, nil
}

type catalogEntry struct {
	Name, Description, Domain, Permission string
}

func tenCatalog() (map[string]catalogEntry, error) {
	var c struct {
		Tools []catalogEntry `json:"tools"`
	}
	if json.Unmarshal(catalogBytes, &c) != nil || len(c.Tools) != 10 {
		return nil, invalid
	}
	out := map[string]catalogEntry{}
	for _, t := range c.Tools {
		out[t.Name] = t
	}
	return out, nil
}

func permittedMocks(catalog map[string]catalogEntry, permitted, mock func(string) bool) int {
	n := 0
	for id := range catalog {
		if permitted(id) && mock(id) {
			n++
		}
	}
	return n
}

// servedCatalog is the trusted catalog of one served size.
type servedCatalog struct {
	entries  map[string]catalogEntry
	snapshot func() (retrieval.Catalog, error)
	// requestHash is the request catalog_hash; hash the identity indexes bind.
	requestHash, hash string
	// id is the required request catalog_id ("" leaves it unchecked).
	id   string
	mock func(string) bool
}

func catalogFor(family string, size int) (servedCatalog, error) {
	if family == served.FamilyV1 && size == DefaultCatalogSize {
		entries, e := tenCatalog()
		return servedCatalog{entries: entries, snapshot: snapshotCatalog, requestHash: catalogCanonicalHash(), hash: CatalogSHA256(),
			mock: func(string) bool { return false }}, e
	}
	c, e := served.LoadFamily(family, size)
	if e != nil {
		return servedCatalog{}, e
	}
	entries := map[string]catalogEntry{}
	for _, t := range c.Catalog.Tools {
		entries[t.ID] = catalogEntry{Name: t.ID, Description: t.Description, Domain: t.Domain, Permission: t.Permission}
	}
	snapshot := func() (retrieval.Catalog, error) {
		cc := c.Catalog
		cc.Tools = append([]retrieval.Tool(nil), c.Catalog.Tools...)
		return cc, nil
	}
	return servedCatalog{entries: entries, snapshot: snapshot, requestHash: c.SHA256, hash: c.SHA256, id: c.ID, mock: c.Mocks.Has}, nil
}

// selected is the outcome of the once-per-attempt selection step.
type selected struct {
	tools      []ModelTool
	authorized []string
	ids        map[string]bool
	known      func(string) bool
	allowed    func(string) bool
	// mock reports a scaled-catalog distractor (served by a safe mock).
	mock        func(string) bool
	trace       retrieval.CostTrace
	pinned      pinnedDetail
	duration    float64
	code, stage string
}

var errSelection = errors.New("selection rejected")

// selectTools runs the configured selector over the listed tools. A non-empty
// code is a terminal failure; selector errors never fall back to full context.
func selectTools(ctx context.Context, x Exposure, q AgentRequest, listed []Tool, router hierarchical.Router) selected {
	byName := map[string]Tool{}
	if x.legacy() {
		tools := []retrieval.Tool{}
		for _, t := range listed {
			if !known(t.Name) || !allowed(t.Name, q.PrincipalID) || byName[t.Name].Name != "" || !safeSchema(t.InputSchema) {
				return selected{code: "protocol_error", stage: "agent"}
			}
			byName[t.Name] = t
			tools = append(tools, retrieval.Tool{ID: t.Name})
		}
		required := 2
		if q.PrincipalID == "billing-drafter" {
			required = 3
		}
		if len(tools) != required {
			return selected{code: "required_tool_missing", stage: "agent"}
		}
		s, e := x.Selector.Select(ctx, retrieval.Request{Query: q.Prompt, Catalog: retrieval.Catalog{ID: q.CatalogID, Hash: q.CatalogHash, Tools: tools}, Principal: retrieval.Principal{ID: q.PrincipalID}})
		if e != nil || len(s.Tools) != len(tools) {
			return selected{code: "protocol_error", stage: "agent"}
		}
		out := selected{ids: map[string]bool{}, known: known, allowed: func(n string) bool { return allowed(n, q.PrincipalID) }, trace: s.Trace}
		for _, t := range s.Tools {
			l := byName[t.ID]
			out.tools = append(out.tools, ModelTool{Type: "function", Function: ollamaFunction(l.Name, l.Description, l.InputSchema)})
			out.authorized = append(out.authorized, t.ID)
			out.ids[t.ID] = true
		}
		return out
	}
	size := DefaultCatalogSize
	if x.pinned {
		size = q.Retrieval.CatalogSize
	}
	cat, e := catalogFor(x.catalogFamily(), size)
	if e != nil || (x.Selector == nil && !x.pinned) {
		return selected{code: "protocol_error", stage: "agent"}
	}
	catalog := cat.entries
	catalogHash := q.CatalogHash
	if x.indexErr != nil {
		return selected{code: retrieval.FailureCode(x.indexErr), stage: "retrieval"}
	}
	if x.pinned {
		// The request names the catalog by canonical hash; indexes bind its file
		// hash. Both must identify the served catalog of the pinned size.
		if q.CatalogHash != cat.requestHash || (cat.id != "" && q.CatalogID != cat.id) {
			if x.Name == ExposureFullContext {
				return selected{code: "protocol_error", stage: "agent"}
			}
			return selected{code: "index_stale", stage: "retrieval"}
		}
		catalogHash = cat.hash
	}
	grants := map[string]bool{}
	for _, g := range x.Grants[q.PrincipalID] {
		grants[g] = true
	}
	permitted := func(n string) bool { c, ok := catalog[n]; return ok && grants[c.Permission] }
	ranked := x.pinned && x.Name != ExposureFullContext
	// Family 2 serves every size, 10 included, from its hash-pinned catalog.
	scaled := x.pinned && (size != DefaultCatalogSize || x.catalogFamily() != served.FamilyV1)
	// A scaled listing that is not the pinned snapshot (for example a server
	// launched with another --catalog-size) is a catalog mismatch: index_stale
	// for ranked exposures, protocol_error for full context (no index).
	mismatch := selected{code: "protocol_error", stage: "agent"}
	if ranked {
		mismatch = selected{code: "index_stale", stage: "retrieval"}
	}
	tools := []retrieval.Tool{}
	for _, t := range listed {
		c, ok := catalog[t.Name]
		if scaled && (!ok || t.Description != c.Description) {
			return mismatch
		}
		if !ok || byName[t.Name].Name != "" || t.Description != c.Description || !safeSchema(t.InputSchema) {
			return selected{code: "protocol_error", stage: "agent"}
		}
		raw, e := json.Marshal(t.InputSchema)
		if e != nil {
			return selected{code: "protocol_error", stage: "agent"}
		}
		byName[t.Name] = t
		tools = append(tools, retrieval.Tool{ID: t.Name, Domain: c.Domain, Description: c.Description, Permission: c.Permission, InputSchema: raw})
	}
	want := 0
	for n := range catalog {
		if permitted(n) {
			want++
		}
	}
	if ranked || scaled {
		// Ranked selectors rank the whole trusted snapshot, which the index binds,
		// and prefilter it by grants. The listing must be exactly the permitted
		// snapshot tools, byte-identical, or the index no longer describes it.
		// Scaled full context checks the same, without an index to be stale.
		snap, e := cat.snapshot()
		if e != nil {
			return selected{code: "protocol_error", stage: "agent"}
		}
		bySnap := map[string]retrieval.Tool{}
		for _, t := range snap.Tools {
			bySnap[t.ID] = t
		}
		listedPermitted, listedMocks := 0, 0
		for _, t := range tools {
			st := bySnap[t.ID]
			canon, e := index.Canonical(t.InputSchema)
			if e != nil || st.ID == "" || st.Description != t.Description || st.Domain != t.Domain || !bytes.Equal(canon, st.InputSchema) {
				return mismatch
			}
			if permitted(t.ID) {
				listedPermitted++
				if cat.mock(t.ID) {
					listedMocks++
				}
			}
		}
		if scaled && listedMocks != permittedMocks(catalog, permitted, cat.mock) {
			return mismatch
		}
		if len(tools) != want || listedPermitted != want {
			return selected{code: "required_tool_missing", stage: "agent"}
		}
		if ranked {
			tools = snap.Tools
		}
	}
	budget := retrieval.Budget{ModelTurns: q.Budgets.ModelTurns, ContextTokens: q.Budgets.ContextTokens, OutputTokens: q.Budgets.OutputTokens}
	start := time.Now()
	req := retrieval.Request{Query: q.Prompt, Catalog: retrieval.Catalog{ID: q.CatalogID, Version: "1", Hash: catalogHash, Tools: tools}, Principal: retrieval.Principal{ID: q.PrincipalID, Grants: x.Grants[q.PrincipalID]}, Budget: budget, Protocol: x.protocol}
	var s retrieval.Selection
	var detail pinnedDetail
	if x.pinned {
		s, detail, e = selectPinned(ctx, x, q, req, router)
	} else {
		s, e = x.Selector.Select(ctx, req)
	}
	duration := float64(time.Since(start).Microseconds()) / 1000
	if e != nil {
		// Operator triage only: the closed parser reason code (never reply text)
		// on stderr, e.g. text_answer / no_call (T033 hierarchical finding).
		var rejected *hierarchical.SelectionError
		if errors.As(e, &rejected) {
			fmt.Fprintln(os.Stderr, "mcpbench: hierarchical routing rejected reason="+rejected.Reason+" shape="+rejected.Shape)
		}
		// The trace is kept so that a dispatched routing call is still charged.
		return selected{code: retrieval.FailureCode(e), stage: "retrieval", trace: s.Trace}
	}
	if validSelection(s, x.strategy(), permitted) != nil {
		return selected{code: "retrieval_unavailable", stage: "retrieval", trace: s.Trace}
	}
	if len(s.Trace.CandidateIDs) != want {
		// The server listing narrower than the trusted grants would silently
		// shrink the cohort; fail like the legacy required-tool check.
		return selected{code: "required_tool_missing", stage: "agent"}
	}
	out := selected{ids: map[string]bool{}, known: func(n string) bool { _, ok := catalog[n]; return ok }, allowed: permitted, mock: cat.mock,
		trace: s.Trace, pinned: detail, duration: duration, authorized: append([]string{}, s.Trace.CandidateIDs...)}
	for _, t := range s.Tools {
		l := byName[t.ID]
		// The selector's schema bytes are exposed unchanged, never truncated.
		out.tools = append(out.tools, ModelTool{Type: "function", Function: ollamaFunction(l.Name, l.Description, json.RawMessage(t.InputSchema))})
		out.ids[t.ID] = true
	}
	return out
}

// validSelection is defense in depth: whatever a selector returns, only
// granted, listed, unique tools with a consistent trace are ever exposed.
func validSelection(s retrieval.Selection, strategy string, permitted func(string) bool) error {
	t := s.Trace
	if t.Strategy != strategy || len(s.Scores) != len(s.Tools) || len(t.ExposedIDs) != len(s.Tools) || len(t.Scores) != len(s.Tools) ||
		t.ModelCalls < 0 || t.PromptTokens < 0 || t.CompletionTokens < 0 || t.EmbeddingCalls < 0 || t.DurationUS < 0 ||
		(t.ModelCalls == 0 && t.PromptTokens+t.CompletionTokens != 0) {
		return errSelection
	}
	candidates := map[string]bool{}
	for _, id := range t.CandidateIDs {
		if !permitted(id) || candidates[id] {
			return errSelection
		}
		candidates[id] = true
	}
	seen := map[string]bool{}
	for i, tool := range s.Tools {
		if !candidates[tool.ID] || seen[tool.ID] || t.ExposedIDs[i] != tool.ID || t.Scores[i] != s.Scores[i] {
			return errSelection
		}
		seen[tool.ID] = true
	}
	return nil
}

func ollamaFunction(name, description string, schema any) ollama.Function {
	return ollama.Function{Name: name, Description: description, Parameters: schema}
}
