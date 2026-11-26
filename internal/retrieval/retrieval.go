// Package retrieval is the selector interface for the four frozen strategies
// of protocol mcpbench-retrieval-v1 (contracts/retrieval/v1/protocol.json,
// docs/benchmark/RETRIEVAL_PROTOCOL.md). Every selector filters by trusted
// grants BEFORE ranking, orders by score then tool ID, reports a cost trace and
// fails explicitly when its index is missing; none falls back to full context.
// Selection never authorizes a call: the MCP server still enforces every call.
package retrieval

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"regexp"
	"sort"
	"strings"
	"unicode/utf8"
)

const (
	ProtocolID = "mcpbench-retrieval-v1"
	// ProtocolV2ID is the T049 breadth-catalog protocol
	// (contracts/retrieval/v2/protocol.json): v1 except the hierarchy domain
	// list and max_domains. Ranking, prefilter, tokenizer, BM25, fusion, k and
	// index format are v1's, so indexes keep the v1 protocol_id (index format).
	ProtocolV2ID  = "mcpbench-retrieval-v2"
	FullContext   = "full_context"
	SemanticTopK  = "semantic_top_k"
	Hybrid        = "hybrid"
	Hierarchical  = "hierarchical"
	MaxQueryBytes = 16384
)

// Tool is one catalog entry. InputSchema bytes are exposed unchanged.
type Tool struct {
	ID          string
	Domain      string
	Description string
	Permission  string
	InputSchema json.RawMessage
}

// Catalog is a frozen snapshot; Hash is its trusted manifest SHA-256.
type Catalog struct {
	ID      string
	Version string
	Hash    string
	Tools   []Tool
}

// Principal carries trusted run-mapping grants, never model or embedding output.
type Principal struct {
	ID     string
	Grants []string
}

// Message is prior conversation; protocol v1 requires it to be empty.
type Message struct {
	Role    string
	Content string
}

// Budget is what remains of the task's shared totals for selection. Routing
// model calls and tokens consumed here are deducted from the same totals.
type Budget struct {
	ModelTurns    int
	ContextTokens int
	OutputTokens  int
}

type Request struct {
	Query     string
	History   []Message
	Catalog   Catalog
	Principal Principal
	Budget    Budget
	// Protocol is the trusted run protocol recorded in the trace: "" or
	// ProtocolID (v1, the default) or ProtocolV2ID. Never model output.
	Protocol string
}

// RunProtocol returns the request's protocol ID ("" is v1).
func (r Request) RunProtocol() string {
	if r.Protocol == "" {
		return ProtocolID
	}
	return r.Protocol
}

// KnownProtocol reports whether id names a frozen retrieval protocol.
func KnownProtocol(id string) bool { return id == ProtocolID || id == ProtocolV2ID }

// CostTrace matches contracts SelectionTrace.
type CostTrace struct {
	Strategy             string    `json:"strategy"`
	ProtocolID           string    `json:"protocol_id"`
	CatalogHash          string    `json:"catalog_hash"`
	QuerySHA256          string    `json:"query_sha256"`
	CandidateIDs         []string  `json:"candidate_ids"`
	DeniedCount          int       `json:"denied_count"`
	ExposedIDs           []string  `json:"exposed_ids"`
	Scores               []float64 `json:"scores"`
	EmbedderConfigSHA256 string    `json:"embedder_config_sha256"`
	IndexSHA256          string    `json:"index_sha256"`
	EmbeddingCalls       int       `json:"embedding_calls"`
	ModelCalls           int       `json:"model_calls"`
	PromptTokens         int       `json:"prompt_tokens"`
	CompletionTokens     int       `json:"completion_tokens"`
	DurationUS           int64     `json:"duration_us"`
}

// Selection is authorized tools in exposure order with parallel scores.
type Selection struct {
	Tools  []Tool
	Scores []float64
	Trace  CostTrace
}

type Selector interface {
	Strategy() string
	Select(ctx context.Context, req Request) (Selection, error)
}

var (
	ErrInvalidRequest    = errors.New("retrieval: invalid request")
	ErrHistoryNotAllowed = errors.New("retrieval: history not allowed by protocol v1")
	ErrMissingIndex      = errors.New("retrieval: index missing")
	ErrStaleIndex        = errors.New("retrieval: index stale")
	ErrBudget            = errors.New("retrieval: budget exhausted")
)

// FailureCode maps selector errors to frozen evaluation failure labels.
func FailureCode(err error) string {
	switch {
	case err == nil:
		return ""
	case errors.Is(err, ErrStaleIndex):
		return "index_stale"
	case errors.Is(err, ErrBudget):
		return "budget_exhausted"
	default:
		return "retrieval_unavailable"
	}
}

var (
	toolID = regexp.MustCompile(`^[a-z][a-z0-9_]{0,63}$`)
	sha    = regexp.MustCompile(`^[0-9a-f]{64}$`)
)

// Prepare validates a request and applies the frozen prefilter: tools whose
// permission is not granted are removed before any ranking. Candidates are
// returned in tool-ID order with the denied count.
func Prepare(req Request) ([]Tool, int, error) {
	if len(req.History) != 0 {
		return nil, 0, ErrHistoryNotAllowed
	}
	if strings.TrimSpace(req.Query) == "" || len(req.Query) > MaxQueryBytes || !utf8.ValidString(req.Query) ||
		!sha.MatchString(req.Catalog.Hash) || req.Principal.ID == "" || !KnownProtocol(req.RunProtocol()) ||
		req.Budget.ModelTurns < 0 || req.Budget.ContextTokens < 0 || req.Budget.OutputTokens < 0 {
		return nil, 0, ErrInvalidRequest
	}
	grants := map[string]bool{}
	for _, g := range req.Principal.Grants {
		grants[g] = true
	}
	seen := map[string]bool{}
	out := []Tool{}
	denied := 0
	for _, t := range req.Catalog.Tools {
		var schema map[string]json.RawMessage
		if !toolID.MatchString(t.ID) || seen[t.ID] || t.Permission == "" || t.Domain == "" ||
			json.Unmarshal(t.InputSchema, &schema) != nil || schema == nil {
			return nil, 0, ErrInvalidRequest
		}
		seen[t.ID] = true
		if grants[t.Permission] {
			out = append(out, t)
		} else {
			denied++
		}
	}
	sort.Slice(out, func(i, j int) bool { return out[i].ID < out[j].ID })
	return out, denied, nil
}

// Rank orders tools by score descending, then tool ID bytewise ascending.
func Rank(tools []Tool, scores []float64) ([]Tool, []float64) {
	idx := make([]int, len(tools))
	for i := range idx {
		idx[i] = i
	}
	sort.SliceStable(idx, func(a, b int) bool {
		x, y := idx[a], idx[b]
		if scores[x] != scores[y] {
			return scores[x] > scores[y]
		}
		return tools[x].ID < tools[y].ID
	})
	t, s := make([]Tool, len(idx)), make([]float64, len(idx))
	for i, j := range idx {
		t[i], s[i] = tools[j], scores[j]
	}
	return t, s
}

// NewTrace fills the fields every strategy reports identically.
func NewTrace(strategy string, req Request, candidates []Tool, denied int) CostTrace {
	sum := sha256.Sum256([]byte(req.Query))
	ids := make([]string, len(candidates))
	for i, t := range candidates {
		ids[i] = t.ID
	}
	return CostTrace{Strategy: strategy, ProtocolID: req.RunProtocol(), CatalogHash: req.Catalog.Hash,
		QuerySHA256: hex.EncodeToString(sum[:]), CandidateIDs: ids, DeniedCount: denied,
		ExposedIDs: []string{}, Scores: []float64{}}
}

// ToolDocument is the frozen text indexed for a tool: name, domain,
// description and bytewise-sorted top-level input property names, joined by
// newlines (property names joined by one space).
func ToolDocument(t Tool) (string, error) {
	var schema struct {
		Properties map[string]json.RawMessage `json:"properties"`
	}
	if json.Unmarshal(t.InputSchema, &schema) != nil {
		return "", ErrInvalidRequest
	}
	names := make([]string, 0, len(schema.Properties))
	for k := range schema.Properties {
		names = append(names, k)
	}
	sort.Strings(names)
	return strings.Join([]string{t.ID, t.Domain, t.Description, strings.Join(names, " ")}, "\n"), nil
}
