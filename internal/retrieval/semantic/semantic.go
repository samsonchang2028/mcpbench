// Package semantic is the semantic top-k strategy of protocol
// mcpbench-retrieval-v1 (T029). Per selection it validates the request and
// removes ungranted tools (retrieval.Prepare, before any ranking), verifies the
// in-process index against the request catalog and the pinned embedder
// (index.Check), embeds the query once with that embedder, scores the
// authorized candidates by cosine (index.CosineScores), orders them by score
// descending then tool ID (retrieval.Rank) and exposes the first k. When k is
// not below the number of candidates, all candidates are exposed in ranked
// order. A missing or stale index is an explicit error; there is no
// full-context fallback. Selection never authorizes a call.
package semantic

import (
	"context"
	"errors"
	"fmt"
	"time"

	"mcpbench/internal/retrieval"
	"mcpbench/internal/retrieval/embed"
	"mcpbench/internal/retrieval/index"
)

// PrimaryK is the frozen primary k; KGrid is the frozen k grid
// (contracts/retrieval/v1/protocol.json "k").
const PrimaryK = 5

var KGrid = [...]int{3, 5, 10}

// ErrConfig reports an invalid selector configuration.
var ErrConfig = errors.New("semantic: invalid config")

// Config is the strategy configuration. K must be a value of KGrid.
type Config struct {
	K int
}

// UsageEmbedder is optionally implemented by embedders that report the token
// count of an embedding request. Embedders that do not implement it are
// recorded as not reporting tokens.
type UsageEmbedder interface {
	embed.Embedder
	EmbedWithUsage(ctx context.Context, texts []string) ([][]float64, int, error)
}

// Usage is query-embedding cost that retrieval.CostTrace has no field for.
type Usage struct {
	EmbeddingTokens int  `json:"embedding_tokens"`
	TokensReported  bool `json:"embedding_tokens_reported"`
}

// Selector is the semantic_top_k retrieval.Selector.
type Selector struct {
	idx *index.Index
	emb embed.Embedder
	k   int
}

// New returns a semantic top-k selector over idx using emb, which must be the
// embedder the index was built with. idx may be nil: every Select then fails
// with retrieval.ErrMissingIndex.
func New(idx *index.Index, emb embed.Embedder, cfg Config) (*Selector, error) {
	if emb == nil {
		return nil, fmt.Errorf("%w: nil embedder", ErrConfig)
	}
	if !validK(cfg.K) {
		return nil, fmt.Errorf("%w: k=%d not in protocol grid %v", ErrConfig, cfg.K, KGrid)
	}
	return &Selector{idx: idx, emb: emb, k: cfg.K}, nil
}

func validK(k int) bool {
	for _, g := range KGrid {
		if k == g {
			return true
		}
	}
	return false
}

func (*Selector) Strategy() string { return retrieval.SemanticTopK }

// K returns the configured exposure limit.
func (s *Selector) K() int { return s.k }

func (s *Selector) Select(ctx context.Context, req retrieval.Request) (retrieval.Selection, error) {
	sel, _, err := s.SelectWithUsage(ctx, req)
	return sel, err
}

// SelectWithUsage is Select plus the embedding token usage, when reported.
func (s *Selector) SelectWithUsage(ctx context.Context, req retrieval.Request) (retrieval.Selection, Usage, error) {
	start := time.Now()
	if ctx.Err() != nil {
		return retrieval.Selection{}, Usage{}, retrieval.ErrBudget
	}
	candidates, denied, err := retrieval.Prepare(req)
	if err != nil {
		return retrieval.Selection{}, Usage{}, err
	}
	id := s.emb.Identity()
	if err := s.idx.Check(req.Catalog, id); err != nil {
		return retrieval.Selection{}, Usage{}, fmt.Errorf("semantic: %w", err)
	}
	trace := retrieval.NewTrace(retrieval.SemanticTopK, req, candidates, denied)
	trace.EmbedderConfigSHA256 = id.ConfigSHA256
	trace.IndexSHA256 = s.idx.SHA256()
	var usage Usage
	if len(candidates) == 0 { // nothing authorized to rank: no embedding call
		trace.DurationUS = time.Since(start).Microseconds()
		return retrieval.Selection{Tools: []retrieval.Tool{}, Scores: []float64{}, Trace: trace}, usage, nil
	}

	var vecs [][]float64
	if ue, ok := s.emb.(UsageEmbedder); ok {
		var tokens int
		vecs, tokens, err = ue.EmbedWithUsage(ctx, []string{req.Query})
		usage = Usage{EmbeddingTokens: tokens, TokensReported: err == nil}
	} else {
		vecs, err = s.emb.Embed(ctx, []string{req.Query})
	}
	trace.EmbeddingCalls = 1
	if err != nil {
		if ctx.Err() != nil {
			return retrieval.Selection{}, Usage{}, fmt.Errorf("%w: query embedding: %v", retrieval.ErrBudget, err)
		}
		return retrieval.Selection{}, Usage{}, fmt.Errorf("semantic: query embedding: %w", err)
	}
	if len(vecs) != 1 || usage.EmbeddingTokens < 0 {
		return retrieval.Selection{}, Usage{}, errors.New("semantic: query embedding: malformed embedder output")
	}
	scores, err := s.idx.CosineScores(vecs[0], candidates)
	if err != nil {
		return retrieval.Selection{}, Usage{}, fmt.Errorf("semantic: score: %w", err)
	}
	tools, scores := retrieval.Rank(candidates, scores)
	n := min(s.k, len(tools))
	tools, scores = tools[:n:n], scores[:n:n]
	for _, t := range tools {
		trace.ExposedIDs = append(trace.ExposedIDs, t.ID)
	}
	trace.Scores = append([]float64{}, scores...)
	trace.DurationUS = time.Since(start).Microseconds()
	return retrieval.Selection{Tools: tools, Scores: scores, Trace: trace}, usage, nil
}
