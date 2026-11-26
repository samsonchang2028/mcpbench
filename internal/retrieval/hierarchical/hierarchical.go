// Package hierarchical is the frozen "hierarchical" strategy of protocol
// mcpbench-retrieval-v1: authorized prefilter, then ONE routing model call (no
// retry) that picks 1–2 authorized domains (protocol v2, T049: 1–3 of the core
// plus breadth domains; Config.Protocol), then the top k authorized tools
// within those domains by index cosine score and retrieval.Rank.
//
// Implementation readings (recorded here; the protocol JSON wins on conflict):
//   - The routing system message is the frozen system prompt, a blank line,
//     then one "{domain_id}: {description}" line per offered domain in
//     ascending ID order; the user message is the query unchanged.
//   - select_domains takes {"domain_ids": [...]} and nothing else. Any
//     non-whitespace text next to the call is a text answer and is invalid.
//   - Request validation (retrieval.Prepare) precedes index.Check; both precede
//     routing and embedding, so a missing or stale index costs no model call.
//   - A principal with no authorized domain gets an empty selection without a
//     routing call (nothing could be offered).
//   - Routing precedes the query embedding, so invalid routing costs no embedding.
package hierarchical

import (
	"context"
	"errors"
	"fmt"
	"sort"
	"time"

	"mcpbench/internal/retrieval"
	"mcpbench/internal/retrieval/embed"
	"mcpbench/internal/retrieval/index"
)

// KGrid is the frozen k grid; PrimaryK the primary k.
var KGrid = []int{3, 5, 10}

const PrimaryK = 5

// Routing outcomes recorded in Routing.Outcome.
const (
	OutcomeRouted        = "routed"
	OutcomeInvalid       = "domain_selection_invalid"
	OutcomeRouterError   = "router_error"
	OutcomeBudget        = "budget_exhausted"
	OutcomeNoDomains     = "no_authorized_domains"
	OutcomeNotAttempted  = "not_attempted"
	OutcomeEmbeddingFail = "embedding_failed"
)

// Routing is the hierarchy-specific trace kept beside retrieval.CostTrace
// (whose contract shape is closed). It makes missing or wrong domain decisions
// observable: compare ChosenDomains with the required tools' domains.
type Routing struct {
	OfferedDomains   []string `json:"offered_domains"`
	ChosenDomains    []string `json:"chosen_domains"`
	Outcome          string   `json:"outcome"`
	Detail           string   `json:"detail"`
	RequestSHA256    string   `json:"request_sha256"`
	ModelCalls       int      `json:"model_calls"`
	PromptTokens     int      `json:"prompt_tokens"`
	CompletionTokens int      `json:"completion_tokens"`
	DurationUS       int64    `json:"duration_us"`
	CostNanoUSD      int64    `json:"cost_nano_usd"`
	CostKnown        bool     `json:"cost_known"`
}

// Config builds a Selector. Index may be nil (every Select then fails with
// ErrMissingIndex). Protocol is the frozen protocol ID ("" is v1); Domains
// defaults to that protocol's domains (v1: CoreDomains(); v2: V2Domains()).
// Every request must carry the same protocol.
type Config struct {
	Index    *index.Index
	Embedder embed.Embedder
	Router   Router
	K        int
	Domains  []Domain
	Protocol string
}

type Selector struct {
	idx     *index.Index
	emb     embed.Embedder
	router  Router
	k       int
	proto   Protocol
	domains map[string]Domain
	known   []string
}

// New validates cfg: k in {3,5,10}, non-nil embedder and router, valid domains.
func New(cfg Config) (*Selector, error) {
	okK := false
	for _, k := range KGrid {
		okK = okK || cfg.K == k
	}
	proto, okP := ProtocolByID(cfg.Protocol)
	if !okK || !okP || cfg.Embedder == nil || cfg.Router == nil {
		return nil, retrieval.ErrInvalidRequest
	}
	ds := cfg.Domains
	if ds == nil {
		ds = proto.Domains
	}
	if err := validDomains(ds); err != nil {
		return nil, err
	}
	s := &Selector{idx: cfg.Index, emb: cfg.Embedder, router: cfg.Router, k: cfg.K, proto: proto, domains: map[string]Domain{}}
	for _, d := range ds {
		s.domains[d.ID] = d
		s.known = append(s.known, d.ID)
	}
	if cfg.Index != nil {
		s.known = append(s.known, cfg.Index.Domains()...)
	}
	return s, nil
}

// ErrQueryEmbedding is a failed query embedding (retrieval_unavailable).
var ErrQueryEmbedding = errors.New("retrieval: query embedding failed")

func (*Selector) Strategy() string { return retrieval.Hierarchical }

func (s *Selector) Select(ctx context.Context, req retrieval.Request) (retrieval.Selection, error) {
	sel, _, err := s.SelectRouted(ctx, req)
	return sel, err
}

// SelectRouted is Select plus the routing trace. On a failure after the
// routing call, the returned Selection has no tools but its Trace (and the
// Routing trace) still carries the consumed usage so the caller can charge it.
func (s *Selector) SelectRouted(ctx context.Context, req retrieval.Request) (retrieval.Selection, Routing, error) {
	start := time.Now()
	rt := Routing{OfferedDomains: []string{}, ChosenDomains: []string{}, Outcome: OutcomeNotAttempted}
	if ctx.Err() != nil {
		return retrieval.Selection{}, rt, retrieval.ErrBudget
	}
	candidates, denied, err := retrieval.Prepare(req)
	if err != nil {
		return retrieval.Selection{}, rt, err
	}
	if req.RunProtocol() != s.proto.ID {
		return retrieval.Selection{}, rt, fmt.Errorf("%w: request protocol %q, selector %q", retrieval.ErrInvalidRequest, req.RunProtocol(), s.proto.ID)
	}
	if err := s.idx.Check(req.Catalog, s.emb.Identity()); err != nil {
		return retrieval.Selection{}, rt, err
	}
	if s.idx.ProtocolID() != s.proto.ID {
		return retrieval.Selection{}, rt, fmt.Errorf("%w: index protocol %q, selector %q", retrieval.ErrStaleIndex, s.idx.ProtocolID(), s.proto.ID)
	}
	trace := retrieval.NewTrace(retrieval.Hierarchical, req, candidates, denied)
	trace.EmbedderConfigSHA256 = s.emb.Identity().ConfigSHA256
	trace.IndexSHA256 = s.idx.SHA256()
	finish := func(err error) (retrieval.Selection, Routing, error) {
		trace.ModelCalls, trace.PromptTokens, trace.CompletionTokens = rt.ModelCalls, rt.PromptTokens, rt.CompletionTokens
		trace.DurationUS = max(time.Since(start).Microseconds(), rt.DurationUS)
		return retrieval.Selection{Trace: trace}, rt, err
	}

	// Offer only domains holding at least one authorized tool.
	byDomain := map[string][]retrieval.Tool{}
	for _, t := range candidates {
		byDomain[t.Domain] = append(byDomain[t.Domain], t)
	}
	offered := make([]Domain, 0, len(byDomain))
	for id := range byDomain {
		d, ok := s.domains[id]
		if !ok {
			return finish(fmt.Errorf("%w: domain %q has no description", retrieval.ErrInvalidRequest, id))
		}
		offered = append(offered, d)
	}
	sort.Slice(offered, func(i, j int) bool { return offered[i].ID < offered[j].ID })
	for _, d := range offered {
		rt.OfferedDomains = append(rt.OfferedDomains, d.ID)
	}
	if len(offered) == 0 {
		rt.Outcome = OutcomeNoDomains
		sel, rt, _ := finish(nil)
		sel.Tools, sel.Scores = []retrieval.Tool{}, []float64{}
		return sel, rt, nil
	}
	if req.Budget.ModelTurns < 1 || req.Budget.OutputTokens < 1 || req.Budget.ContextTokens < 1 {
		rt.Outcome = OutcomeBudget
		return finish(retrieval.ErrBudget)
	}

	rreq := BuildRouteRequestFor(s.proto, req.Query, offered, req.Budget.OutputTokens)
	rt.RequestSHA256 = rreq.SHA256()
	resp, rerr := s.router.Route(ctx, rreq)
	u := resp.Usage
	rt.ModelCalls, rt.PromptTokens, rt.CompletionTokens = max(u.ModelCalls, 0), max(u.PromptTokens, 0), max(u.CompletionTokens, 0)
	rt.DurationUS, rt.CostNanoUSD, rt.CostKnown = max(u.DurationUS, 0), max(u.CostNanoUSD, 0), u.CostKnown
	switch {
	case rerr != nil && ctx.Err() != nil:
		rt.Outcome, rt.Detail = OutcomeBudget, "context_done"
		return finish(fmt.Errorf("%w: %w", retrieval.ErrBudget, rerr))
	case rerr != nil:
		rt.Outcome, rt.Detail = OutcomeRouterError, rerr.Error()
		return finish(fmt.Errorf("%w: %w", ErrRouting, rerr))
	case u.ModelCalls != 1 || u.PromptTokens < 0 || u.CompletionTokens < 0 || u.DurationUS < 0 || u.CostNanoUSD < 0:
		rt.Outcome, rt.Detail = OutcomeInvalid, ReasonUsage
		return finish(reject(ReasonUsage))
	case u.PromptTokens > req.Budget.ContextTokens || u.CompletionTokens > req.Budget.OutputTokens:
		rt.Outcome = OutcomeBudget
		return finish(retrieval.ErrBudget)
	}
	chosen, perr := ParseRouteFor(s.proto, resp, offered, s.known)
	if perr != nil {
		rt.Outcome = OutcomeInvalid
		var se *SelectionError
		if errors.As(perr, &se) {
			rt.Detail = se.Reason
		}
		return finish(perr)
	}
	rt.ChosenDomains = append([]string{}, chosen...)
	sort.Strings(rt.ChosenDomains)
	rt.Outcome = OutcomeRouted

	var pool []retrieval.Tool
	for _, id := range rt.ChosenDomains {
		pool = append(pool, byDomain[id]...)
	}
	sort.Slice(pool, func(i, j int) bool { return pool[i].ID < pool[j].ID })
	vecs, err := s.emb.Embed(ctx, []string{req.Query})
	trace.EmbeddingCalls = 1
	if err != nil || len(vecs) != 1 {
		rt.Outcome, rt.Detail = OutcomeEmbeddingFail, "query_embedding"
		if err == nil {
			err = embed.ErrEmbed
		}
		return finish(fmt.Errorf("%w: %w", ErrQueryEmbedding, err))
	}
	scores, err := s.idx.CosineScores(vecs[0], pool)
	if err != nil {
		rt.Outcome, rt.Detail = OutcomeEmbeddingFail, "cosine"
		return finish(err)
	}
	tools, ranked := retrieval.Rank(pool, scores)
	if len(tools) > s.k {
		tools, ranked = tools[:s.k], ranked[:s.k]
	}
	sel, rt, _ := finish(nil)
	sel.Tools, sel.Scores = tools, ranked
	sel.Trace.Scores = append([]float64{}, ranked...)
	for _, t := range tools {
		sel.Trace.ExposedIDs = append(sel.Trace.ExposedIDs, t.ID)
	}
	return sel, rt, nil
}
