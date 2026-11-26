package agent

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"mcpbench/internal/catalog/served"
	"mcpbench/internal/hosted"
	"mcpbench/internal/ollama"
	"mcpbench/internal/retrieval"
	"mcpbench/internal/retrieval/embed"
	"mcpbench/internal/retrieval/hierarchical"
	"mcpbench/internal/retrieval/hybrid"
	"mcpbench/internal/retrieval/index"
	"mcpbench/internal/retrieval/semantic"
	"mcpbench/observability"
	"os"
	"time"
)

// Pinned exposures (contracts/v3 Exposure). Each requires a request retrieval
// pin naming the same exposure (hosted request v2 or AgentRequest v3); ranked
// exposures also bind k, the loaded index and the embedder configuration.
// They emit Event v3 retrieval.completed and never fall back to full context.
const (
	ExposureFullContext  = retrieval.FullContext
	ExposureSemantic     = retrieval.SemanticTopK
	ExposureHybrid       = retrieval.Hybrid
	ExposureHierarchical = retrieval.Hierarchical
	// DefaultCatalogSize is the frozen ten-tool catalog. Pinned exposures also
	// serve the hash-pinned scaled sizes (internal/catalog/served), whose MCP
	// server must be launched with the same --catalog-size.
	DefaultCatalogSize = served.DefaultSize
)

// servedCatalogSize reports whether n is a catalog size the agent serves.
func servedCatalogSize(n int) bool {
	if n == DefaultCatalogSize {
		return true
	}
	for _, s := range served.Sizes() {
		if n == s {
			return true
		}
	}
	return false
}

// catalogSizeOf returns the size of the family's served catalog whose catalog
// hash (snapshot catalog_sha256, the identity indexes bind) is h, or 0.
func catalogSizeOf(family, h string) int {
	if family == served.FamilyV1 && h == CatalogSHA256() {
		return DefaultCatalogSize
	}
	for _, n := range served.SizesFamily(family) {
		if c, e := served.LoadFamily(family, n); e == nil && c.SHA256 == h {
			return n
		}
	}
	return 0
}

// catalogOfHash finds the served scaled catalog (any family) whose hash is h.
func catalogOfHash(h string) *served.Catalog {
	for _, f := range served.Families() {
		for _, n := range served.SizesFamily(f) {
			if c, e := served.LoadFamily(f, n); e == nil && c.SHA256 == h {
				return c
			}
		}
	}
	return nil
}

// RetrievalPin is contracts/v3 RetrievalPin (also hosted/v2 HostedRetrievalPin).
type RetrievalPin struct {
	Exposure             string  `json:"exposure"`
	CatalogSize          int     `json:"catalog_size"`
	K                    *int    `json:"k"`
	IndexSHA256          *string `json:"index_sha256"`
	EmbedderConfigSHA256 *string `json:"embedder_config_sha256"`
}

// CatalogSHA256 is the file hash of the embedded ten-tool catalog: the
// catalog identity recorded by snapshots and indexes.
func CatalogSHA256() string { return hash(catalogBytes) }

// catalogCanonicalHash is the request catalog_hash of the embedded catalog.
func catalogCanonicalHash() string {
	v, e := hosted.Parse(catalogBytes, true)
	if e != nil {
		return ""
	}
	return hosted.CanonicalHash(v)
}

// PinnedExposure configures a pinned exposure. full_context takes no index.
// For ranked exposures, loadErr is the outcome of loading the trusted index: a
// missing or stale index is the run's recorded retrieval failure
// (retrieval_unavailable or index_stale), never a fallback.
func PinnedExposure(name string, idx *index.Index, emb embed.Embedder, loadErr error) (Exposure, error) {
	return PinnedExposureProtocol(retrieval.ProtocolID, name, idx, emb, loadErr)
}

// PinnedExposureProtocol is PinnedExposure under a trusted run protocol:
// mcpbench-retrieval-v1 (exactly PinnedExposure: catalog family 1, default
// grants) or mcpbench-retrieval-v2 (T049: catalog family 2 at sizes
// 10/100/1000, whose real tools carry the v2 description overlay, V2Grants,
// v2 hierarchy domains and max_domains, protocol_id v2 in traces and events).
// A ranked exposure's index must record the same protocol.
func PinnedExposureProtocol(protocol, name string, idx *index.Index, emb embed.Embedder, loadErr error) (Exposure, error) {
	x := Exposure{Name: name, Grants: DefaultGrants(), pinned: true}
	switch protocol {
	case retrieval.ProtocolID:
	case retrieval.ProtocolV2ID:
		x.Grants, x.protocol, x.family = V2Grants(), retrieval.ProtocolV2ID, served.FamilyV2
	default:
		return Exposure{}, invalid
	}
	switch name {
	case ExposureFullContext:
		if idx != nil || emb != nil || loadErr != nil {
			return Exposure{}, invalid
		}
		x.Selector = retrieval.FullContextSelector{}
		return x, nil
	case ExposureSemantic, ExposureHybrid, ExposureHierarchical:
	default:
		return Exposure{}, invalid
	}
	if (idx == nil) == (loadErr == nil) || (loadErr == nil && emb == nil) {
		return Exposure{}, invalid
	}
	if idx != nil {
		if idx.ProtocolID() != x.Protocol() {
			return Exposure{}, invalid
		}
		if x.catalogSize = catalogSizeOf(x.catalogFamily(), idx.CatalogHash()); x.catalogSize == 0 {
			return Exposure{}, invalid
		}
	}
	x.index, x.embedder, x.indexErr = idx, emb, loadErr
	return x, nil
}

// LoadIndex loads a ranked-exposure index bound to one served catalog (the
// embedded ten-tool catalog or a hash-pinned scaled catalog, chosen by the
// catalog hash the index records): a production index, whose stored query
// vectors are served lookup-only (an unseen query is index_stale), or a
// development index, whose results are never semantic findings.
func LoadIndex(path string) (*index.Index, embed.Embedder, error) {
	catalog := CatalogSHA256()
	if c := catalogOfHash(indexCatalogHash(path)); c != nil {
		catalog = c.SHA256
	}
	idx, e := index.Load(path, catalog, embed.Production())
	if e == nil {
		q, e := idx.QueryEmbedder()
		if e != nil {
			return nil, nil, e
		}
		return idx, q, nil
	}
	if !errors.Is(e, retrieval.ErrStaleIndex) {
		return nil, nil, e
	}
	dev := embed.Dev{}
	if idx, e = index.Load(path, catalog, dev.Identity()); e != nil {
		return nil, nil, e
	}
	return idx, dev, nil
}

// indexCatalogHash peeks at the catalog hash an index file records; index.Load
// still verifies every byte against it. Unreadable input gives "".
func indexCatalogHash(path string) string {
	f, e := os.Open(path)
	if e != nil {
		return ""
	}
	defer f.Close()
	var env struct {
		Body struct {
			CatalogHash string `json:"catalog_hash"`
		} `json:"body"`
	}
	if json.NewDecoder(io.LimitReader(f, index.DefaultLimits().MaxIndexBytes)).Decode(&env) != nil {
		return ""
	}
	return env.Body.CatalogHash
}

// developmentEmbedder is true for every embedder except the registered
// production one, so only production results can be semantic findings.
func developmentEmbedder(id embed.Identity) bool { return id != embed.Production() }

// CheckPin rejects a request whose contract version or retrieval pin does not
// match the trusted exposure, before any connection or model call.
func CheckPin(x Exposure, q AgentRequest, isHosted bool) error { return checkPin(x, q, isHosted) }

// checkPin binds the request contract version and retrieval pin to the trusted
// exposure. Unpinned exposures accept only unpinned v1 requests.
func checkPin(x Exposure, q AgentRequest, isHosted bool) error {
	if !x.pinned {
		if q.Retrieval != nil || q.SchemaVersion != 1 || q.Strategy != retrieval.FullContext {
			return invalid
		}
		return nil
	}
	p := q.Retrieval
	version := 3
	if isHosted {
		version = 2
	}
	if p == nil || q.SchemaVersion != version || p.Exposure != x.Name || q.Strategy != x.Name || !servedCatalogSize(p.CatalogSize) {
		return invalid
	}
	if x.Name == ExposureFullContext {
		// AgentRequest v3 excludes full_context from the native budget.
		if !isHosted || p.K != nil || p.IndexSHA256 != nil || p.EmbedderConfigSHA256 != nil {
			return invalid
		}
		return nil
	}
	if p.K == nil || p.IndexSHA256 == nil || p.EmbedderConfigSHA256 == nil || (*p.K != 3 && *p.K != 5 && *p.K != 10) {
		return invalid
	}
	// A failed load has no hashes to compare; the load error is recorded instead.
	if x.indexErr == nil && (*p.EmbedderConfigSHA256 != x.embedder.Identity().ConfigSHA256 || *p.IndexSHA256 != x.index.SHA256() || p.CatalogSize != x.catalogSize) {
		return invalid
	}
	return nil
}

// pinnedDetail is the strategy-specific part of Event v3 retrieval.completed.
type pinnedDetail struct {
	detail          map[string]any
	embeddingTokens any
}

// selectPinned runs the pinned exposure's selector once.
func selectPinned(ctx context.Context, x Exposure, q AgentRequest, req retrieval.Request, router hierarchical.Router) (retrieval.Selection, pinnedDetail, error) {
	none := pinnedDetail{detail: map[string]any{"kind": "none"}}
	if x.Name == ExposureFullContext {
		s, e := retrieval.FullContextSelector{}.Select(ctx, req)
		return s, none, e
	}
	if x.indexErr != nil {
		return retrieval.Selection{}, none, x.indexErr
	}
	// A query without a precomputed vector cannot succeed: fail before any
	// (possibly paid) routing call.
	if p, ok := x.embedder.(*embed.Precomputed); ok {
		if _, e := p.Embed(ctx, []string{req.Query}); e != nil {
			return retrieval.Selection{}, none, e
		}
	}
	k := *q.Retrieval.K
	switch x.Name {
	case ExposureSemantic:
		sel, e := semantic.New(x.index, x.embedder, semantic.Config{K: k})
		if e != nil {
			return retrieval.Selection{}, none, fmt.Errorf("%w: %w", retrieval.ErrInvalidRequest, e)
		}
		s, u, e := sel.SelectWithUsage(ctx, req)
		d := pinnedDetail{detail: map[string]any{"kind": "semantic"}}
		if u.TokensReported {
			d.embeddingTokens = u.EmbeddingTokens
		}
		return s, d, e
	case ExposureHybrid:
		sel, e := hybrid.New(x.index, x.embedder, hybrid.Config{K: k})
		if e != nil {
			return retrieval.Selection{}, none, fmt.Errorf("%w: %w", retrieval.ErrInvalidRequest, e)
		}
		s, h, e := sel.SelectDetail(ctx, req)
		candidates := make([]any, len(h.Candidates))
		for i, c := range h.Candidates {
			candidates[i] = map[string]any{"tool_id": c.ToolID, "bm25_score": c.BM25Score, "bm25_rank": c.BM25Rank, "cosine_score": c.CosineScore,
				"vector_rank": c.VectorRank, "fused_score": c.FusedScore, "fused_rank": c.FusedRank}
		}
		return s, pinnedDetail{detail: map[string]any{"kind": "hybrid", "hybrid": map[string]any{
			"rrf_constant": h.RRFConstant, "keyword_list_len": h.KeywordListLen, "vector_list_len": h.VectorListLen, "candidates": candidates,
			"stages_us": map[string]any{"prefilter_us": h.PrefilterUS, "index_check_us": h.IndexCheckUS, "bm25_us": h.BM25US,
				"embedding_us": h.EmbeddingUS, "cosine_us": h.CosineUS, "fusion_us": h.FusionUS},
		}}}, e
	default:
		sel, e := hierarchical.New(hierarchical.Config{Index: x.index, Embedder: x.embedder, Router: router, K: k, Protocol: x.protocol})
		if e != nil {
			return retrieval.Selection{}, none, fmt.Errorf("%w: %w", retrieval.ErrInvalidRequest, e)
		}
		s, rt, e := sel.SelectRouted(ctx, req)
		var cost any
		if rt.CostKnown {
			cost = rt.CostNanoUSD
		}
		return s, pinnedDetail{detail: map[string]any{"kind": "hierarchical", "routing": map[string]any{
			"offered_domains": stringsOrEmpty(rt.OfferedDomains), "chosen_domains": stringsOrEmpty(rt.ChosenDomains), "outcome": rt.Outcome,
			"request_sha256": rt.RequestSHA256, "model_calls": rt.ModelCalls, "prompt_tokens": rt.PromptTokens,
			"completion_tokens": rt.CompletionTokens, "duration_us": rt.DurationUS, "cost_nano_usd": cost,
		}}}, e
	}
}

func stringsOrEmpty(s []string) []any {
	out := make([]any, len(s))
	for i, v := range s {
		out[i] = v
	}
	return out
}

// pinnedEventData adds the Event v3 retrieval.completed fields to the v2 data.
func pinnedEventData(data map[string]any, x Exposure, q AgentRequest, sel selected) {
	p := q.Retrieval
	var k, idx, cfg, label any
	findings := false
	if p.K != nil {
		k, idx, cfg = *p.K, *p.IndexSHA256, *p.EmbedderConfigSHA256
		id := x.embedder.Identity()
		dev := developmentEmbedder(id)
		label = map[string]any{"model_id": id.ModelID, "version": id.Version, "dimension": id.Dimension,
			"normalization": id.Normalization, "config_sha256": id.ConfigSHA256, "development_only": dev}
		findings = !dev
	}
	scored := make([]any, len(sel.trace.ExposedIDs))
	for i, id := range sel.trace.ExposedIDs {
		scored[i] = map[string]any{"tool_id": id, "score": sel.trace.Scores[i]}
	}
	t := sel.trace
	data["protocol_id"] = x.Protocol()
	data["strategy"], data["exposure"], data["catalog_size"], data["k"] = x.Name, x.Name, p.CatalogSize, k
	data["denied_count"], data["selected"] = t.DeniedCount, scored
	data["index_sha256"], data["embedder_config_sha256"], data["embedder"], data["semantic_findings"] = idx, cfg, label, findings
	data["cost"] = map[string]any{"embedding_calls": t.EmbeddingCalls, "embedding_tokens": sel.pinned.embeddingTokens, "model_calls": t.ModelCalls,
		"routing_prompt_tokens": t.PromptTokens, "routing_completion_tokens": t.CompletionTokens, "duration_us": t.DurationUS}
	data["detail"] = sel.pinned.detail
}

var errRoutingUsage = errors.New("routing reply without token counts")

// callerRouter makes the hierarchical routing call through the cohort's model
// caller: the hosted client (same journal, grant and per-call reservation) or
// the native adapter. It is model call 1 of the attempt and is never retried.
type callerRouter struct {
	caller Caller
	q      AgentRequest
	hosted bool
	events *observability.Writer
}

func (c callerRouter) Route(ctx context.Context, r hierarchical.RouteRequest) (hierarchical.RouteResponse, error) {
	var out hierarchical.RouteResponse
	const call = "model-1"
	ph := r.SHA256()
	if !c.hosted {
		if e := emit(c.events, "model.started", "agent", "ok", call, map[string]any{"model_digest": c.q.Model.Digest, "prompt_hash": ph}); e != nil {
			return out, e
		}
	}
	messages := []Message{{Role: "system", Content: r.System}, {Role: "user", Content: r.User}}
	tools := []ModelTool{{Type: "function", Function: ollama.Function{Name: r.Tool.Name, Description: r.Tool.Description, Parameters: r.Tool.InputSchema}}}
	start := time.Now()
	mctx, cancel := context.WithTimeout(ctx, time.Duration(c.q.Budgets.ModelTimeoutMS)*time.Millisecond)
	resp, e := c.caller.Complete(mctx, Call{Messages: messages, Tools: tools, CallID: call, Standalone: true})
	modelErr := mctx.Err()
	cancel()
	out.Usage.DurationUS = time.Since(start).Microseconds()
	var refused NotDispatched
	if !(errors.As(e, &refused) && refused.NotDispatched()) {
		out.Usage.ModelCalls = 1
	}
	if e == nil && modelErr != nil {
		e = modelErr
	}
	if e == nil && (resp.PromptEvalCount == nil || resp.EvalCount == nil) {
		e = errRoutingUsage
	}
	if resp.PromptEvalCount != nil {
		out.Usage.PromptTokens = *resp.PromptEvalCount
	}
	if resp.EvalCount != nil {
		out.Usage.CompletionTokens = *resp.EvalCount
	}
	duration := float64(out.Usage.DurationUS) / 1000
	if e != nil {
		if !c.hosted {
			code := "protocol_error"
			if errors.Is(modelErr, context.DeadlineExceeded) {
				code = "model_timeout"
			}
			var pt, ot any
			reason := "missing_response"
			if resp.PromptEvalCount != nil && resp.EvalCount != nil {
				pt, ot, reason = *resp.PromptEvalCount, *resp.EvalCount, ""
			}
			data := map[string]any{"duration_ms": duration, "failure": tree(failure(code, "agent", call, "terminal")), "prompt_tokens": pt, "output_tokens": ot, "counts_unavailable_reason": reason}
			if reason == "" {
				data["counts_unavailable_reason"] = nil
			}
			if errors.Is(e, errRoutingUsage) {
				data["counts_unavailable_reason"] = "unsupported"
			}
			if ee := emit(c.events, "model.failed", "agent", "error", call, data); ee != nil {
				return out, ee
			}
		}
		return out, e
	}
	if !c.hosted {
		if e := emit(c.events, "model.completed", "agent", "ok", call, map[string]any{"model_digest": c.q.Model.Digest, "prompt_hash": ph, "duration_ms": duration,
			"prompt_tokens": out.Usage.PromptTokens, "output_tokens": out.Usage.CompletionTokens, "counts_unavailable_reason": nil}); e != nil {
			return out, e
		}
	}
	out.Text = resp.Message.Content
	for _, tc := range resp.Message.ToolCalls {
		out.Calls = append(out.Calls, hierarchical.ToolCall{Name: tc.Function.Name, Arguments: tc.Function.Arguments})
	}
	return out, nil
}
