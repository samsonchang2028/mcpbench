// Package hybrid is the frozen "hybrid" strategy of protocol
// mcpbench-retrieval-v1 (T030): the shared authorization/metadata prefilter
// (retrieval.Prepare; v1 freezes no query-derived metadata heuristic), then
// Reciprocal Rank Fusion of a BM25 keyword list and a cosine vector list from
// the in-process index, exposing the top k.
//
// Frozen rules applied here (contracts/retrieval/v1/protocol.json):
//   - Ranks are 1-based and computed over the authorized candidates only, each
//     list ordered by retrieval.Rank (score desc, then tool ID bytewise asc).
//   - The BM25 list omits candidates whose BM25 score is 0 ("zero_score":
//     "omit_from_keyword_list"); such a candidate contributes no keyword term.
//     The vector list includes every candidate.
//   - fused = 1/(60 + bm25_rank) + 1/(60 + vector_rank), equal weights, summed
//     in that order (bm25 term first, omitted when absent).
//   - The fused list is ordered by retrieval.Rank and cut to k in {3, 5, 10};
//     when k >= candidates every candidate is exposed, still ranked.
//
// A missing index, a stale index or a failed embedding is an explicit error;
// there is never a full-context fallback. Selection never authorizes a call.
package hybrid

import (
	"context"
	"errors"
	"fmt"
	"time"

	"mcpbench/internal/retrieval"
	"mcpbench/internal/retrieval/embed"
	"mcpbench/internal/retrieval/index"
)

// Frozen fusion and k parameters of mcpbench-retrieval-v1.
const (
	RRFConstant = 60
	PrimaryK    = 5
)

// KGrid is the frozen k grid shared by the three ranked strategies.
var KGrid = []int{3, 5, 10}

// ErrConfig reports an invalid selector configuration.
var ErrConfig = errors.New("hybrid: invalid configuration")

// Config selects the exposure size; K must be in KGrid (primary PrimaryK).
type Config struct {
	K int
}

// DefaultConfig is the primary k = 5 configuration.
func DefaultConfig() Config { return Config{K: PrimaryK} }

// Selector is the hybrid retrieval.Selector. It is safe for concurrent use:
// the index is immutable and no state is mutated by Select.
type Selector struct {
	idx *index.Index
	emb embed.Embedder
	k   int
}

// New returns a hybrid selector over idx using embedder e for query vectors.
// idx may be nil (for example index.Load of an absent file); Select then fails
// with retrieval.ErrMissingIndex. e must be the pinned embedder the index was
// built with; a mismatch is reported per selection as retrieval.ErrStaleIndex.
func New(idx *index.Index, e embed.Embedder, cfg Config) (*Selector, error) {
	if e == nil {
		return nil, fmt.Errorf("%w: nil embedder", ErrConfig)
	}
	ok := false
	for _, k := range KGrid {
		ok = ok || cfg.K == k
	}
	if !ok {
		return nil, fmt.Errorf("%w: k=%d not in grid %v", ErrConfig, cfg.K, KGrid)
	}
	return &Selector{idx: idx, emb: e, k: cfg.K}, nil
}

func (*Selector) Strategy() string { return retrieval.Hybrid }

// K is the configured exposure size.
func (s *Selector) K() int { return s.k }

// Candidate is one authorized candidate's per-list evidence. A BM25Rank of 0
// means the candidate was omitted from the keyword list (BM25 score 0).
type Candidate struct {
	ToolID      string  `json:"tool_id"`
	BM25Score   float64 `json:"bm25_score"`
	BM25Rank    int     `json:"bm25_rank"`
	CosineScore float64 `json:"cosine_score"`
	VectorRank  int     `json:"vector_rank"`
	FusedScore  float64 `json:"fused_score"`
	FusedRank   int     `json:"fused_rank"`
}

// Detail is the hybrid-specific part of the cost trace, complementing
// retrieval.CostTrace (which carries the shared identity, exposure, fused
// scores of exposed tools, index/embedder hashes, embedding calls and total
// duration). Candidates are in fused-rank order and cover every authorized
// candidate; denied tools never appear and never take a rank.
type Detail struct {
	K              int            `json:"k"`
	RRFConstant    int            `json:"rrf_constant"`
	IndexSHA256    string         `json:"index_sha256"`
	Embedder       embed.Identity `json:"embedder"`
	Candidates     []Candidate    `json:"candidates"`
	KeywordListLen int            `json:"keyword_list_len"`
	VectorListLen  int            `json:"vector_list_len"`
	EmbeddingCalls int            `json:"embedding_calls"`
	PrefilterUS    int64          `json:"prefilter_us"`
	IndexCheckUS   int64          `json:"index_check_us"`
	BM25US         int64          `json:"bm25_us"`
	EmbeddingUS    int64          `json:"embedding_us"`
	CosineUS       int64          `json:"cosine_us"`
	FusionUS       int64          `json:"fusion_us"`
	DurationUS     int64          `json:"duration_us"`
}

func (s *Selector) Select(ctx context.Context, req retrieval.Request) (retrieval.Selection, error) {
	sel, _, err := s.SelectDetail(ctx, req)
	return sel, err
}

// SelectDetail is Select plus the hybrid trace detail. On error the Selection
// exposes no tools; Detail holds whatever costs were incurred before failing.
func (s *Selector) SelectDetail(ctx context.Context, req retrieval.Request) (retrieval.Selection, Detail, error) {
	start := time.Now()
	d := Detail{K: s.k, RRFConstant: RRFConstant, Embedder: s.emb.Identity(), Candidates: []Candidate{}}
	since := func(t time.Time) int64 { return time.Since(t).Microseconds() }
	fail := func(err error) (retrieval.Selection, Detail, error) {
		d.DurationUS = since(start)
		return retrieval.Selection{}, d, err
	}
	if ctx.Err() != nil {
		return fail(retrieval.ErrBudget)
	}
	// A missing index fails before anything else, whatever the request.
	if s.idx == nil {
		return fail(retrieval.ErrMissingIndex)
	}
	d.IndexSHA256 = s.idx.SHA256()

	// Authorization/metadata prefilter: validation and trusted grants, before
	// any scoring. Denied tools are gone from here on.
	t := time.Now()
	candidates, denied, err := retrieval.Prepare(req)
	d.PrefilterUS = since(t)
	if err != nil {
		return fail(err)
	}
	// Catalog snapshot match (and embedder identity) before any scoring.
	t = time.Now()
	err = s.idx.Check(req.Catalog, s.emb.Identity())
	d.IndexCheckUS = since(t)
	if err != nil {
		return fail(err)
	}
	trace := retrieval.NewTrace(retrieval.Hybrid, req, candidates, denied)
	trace.IndexSHA256 = d.IndexSHA256
	trace.EmbedderConfigSHA256 = d.Embedder.ConfigSHA256

	t = time.Now()
	kw, err := s.idx.BM25Scores(req.Query, candidates)
	d.BM25US = since(t)
	if err != nil {
		return fail(err)
	}

	// One query embedding per selection (charged even with no candidates).
	t = time.Now()
	vecs, err := s.emb.Embed(ctx, []string{req.Query})
	d.EmbeddingUS = since(t)
	d.EmbeddingCalls = 1
	if err != nil {
		return fail(fmt.Errorf("%w: hybrid query embedding: %w", errEmbed, err))
	}
	if len(vecs) != 1 {
		return fail(fmt.Errorf("%w: hybrid query embedding returned %d vectors", errEmbed, len(vecs)))
	}
	t = time.Now()
	cos, err := s.idx.CosineScores(vecs[0], candidates)
	d.CosineUS = since(t)
	if err != nil {
		return fail(err)
	}

	t = time.Now()
	cands, fusedTools, fused := fuse(candidates, kw, cos)
	d.FusionUS = since(t)
	d.Candidates = cands
	d.VectorListLen = len(candidates)
	for _, c := range cands {
		if c.BM25Rank > 0 {
			d.KeywordListLen++
		}
	}

	n := min(s.k, len(fusedTools))
	tools := append([]retrieval.Tool{}, fusedTools[:n]...)
	scores := append([]float64{}, fused[:n]...)
	ids := make([]string, n)
	for i, tool := range tools {
		ids[i] = tool.ID
	}
	trace.ExposedIDs = ids
	trace.Scores = append([]float64{}, scores...)
	trace.EmbeddingCalls = d.EmbeddingCalls
	d.DurationUS = since(start)
	trace.DurationUS = d.DurationUS
	return retrieval.Selection{Tools: tools, Scores: scores, Trace: trace}, d, nil
}

// errEmbed is an unavailable embedder: FailureCode "retrieval_unavailable",
// unless the wrapped cause is a stale index (an unseen precomputed query).
var errEmbed = errors.New("hybrid: embedder unavailable")

// fuse ranks candidates (already authorized) in the keyword and vector lists
// and returns per-candidate evidence plus the fused ordering.
func fuse(candidates []retrieval.Tool, kw, cos []float64) ([]Candidate, []retrieval.Tool, []float64) {
	pos := make(map[string]int, len(candidates))
	ev := make([]Candidate, len(candidates))
	for i, c := range candidates {
		pos[c.ID] = i
		ev[i] = Candidate{ToolID: c.ID, BM25Score: kw[i], CosineScore: cos[i]}
	}
	var kwTools []retrieval.Tool
	var kwScores []float64
	for i, c := range candidates {
		if kw[i] != 0 { // frozen: zero BM25 scores are omitted from the list
			kwTools = append(kwTools, c)
			kwScores = append(kwScores, kw[i])
		}
	}
	ranked, _ := retrieval.Rank(kwTools, kwScores)
	for r, tool := range ranked {
		ev[pos[tool.ID]].BM25Rank = r + 1
	}
	ranked, _ = retrieval.Rank(candidates, cos)
	for r, tool := range ranked {
		ev[pos[tool.ID]].VectorRank = r + 1
	}
	fused := make([]float64, len(candidates))
	for i := range ev {
		var f float64
		if ev[i].BM25Rank > 0 {
			f += 1 / float64(RRFConstant+ev[i].BM25Rank)
		}
		f += 1 / float64(RRFConstant+ev[i].VectorRank)
		ev[i].FusedScore, fused[i] = f, f
	}
	tools, scores := retrieval.Rank(candidates, fused)
	out := make([]Candidate, len(tools))
	for r, tool := range tools {
		out[r] = ev[pos[tool.ID]]
		out[r].FusedRank = r + 1
	}
	return out, tools, scores
}
