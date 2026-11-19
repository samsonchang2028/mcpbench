package openrouter

import (
	"context"
	"io"
	"mcpbench/internal/hosted"
	"mcpbench/observability"
	"net/http"
	"net/url"
	"regexp"
	"time"
)

const GenerationEndpoint = "https://openrouter.ai/api/v1/generation"

var endpointSlug = regexp.MustCompile(`^[a-z0-9][a-z0-9._-]*/[a-z0-9][a-z0-9._/-]*$`)

// GenerationIdentityCollector collects authenticated generation metadata using
// only the fixed HTTPS endpoint. The documented provider_name is a display label
// and is deliberately insufficient. An exact provider_endpoint_slug observation
// must be supplied by the generation metadata itself; that optional upstream
// field's actual availability/semantics remain UNVERIFIED until T044. If absent,
// mismatched, malformed, or unavailable, collection fails closed. We never derive
// an endpoint from a display name or fill it from the requested configuration.
// Transport injection is a code-only test seam and cannot select a URL.
func GenerationIdentityCollector(key string, secrets []string, transport http.RoundTripper) IdentityCollector {
	if transport == nil {
		transport = &http.Transport{Proxy: nil, ResponseHeaderTimeout: 120 * time.Second}
	}
	client := &http.Client{Transport: transport, Timeout: 120 * time.Second, CheckRedirect: func(*http.Request, []*http.Request) error { return errCall }}
	registered := append(append([]string{}, secrets...), key)
	return func(ctx context.Context, generation string) (Identity, error) {
		var out Identity
		if generation == "" || len(generation) > 128 {
			return out, errCall
		}
		req, e := http.NewRequestWithContext(ctx, "GET", GenerationEndpoint+"?id="+url.QueryEscape(generation), nil)
		if e != nil {
			return out, errCall
		}
		req.Header.Set("Authorization", "Bearer "+key)
		req.Header.Set("Accept", "application/json")
		resp, e := client.Do(req)
		if e != nil {
			return out, errCall
		}
		defer resp.Body.Close()
		if resp.StatusCode != 200 {
			return out, errCall
		}
		b, e := io.ReadAll(io.LimitReader(resp.Body, 1048577))
		if e != nil || len(b) > 1048576 {
			return out, errCall
		}
		v, e := hosted.Parse(b, false)
		if e != nil {
			return out, errCall
		}
		m, ok := v.(map[string]any)
		if !ok {
			return out, errCall
		}
		data := hosted.Obj(m, "data")
		if data == nil || hosted.Str(data, "id") != generation {
			return out, errCall
		}
		model, slug := hosted.Str(data, "model"), hosted.Str(data, "provider_endpoint_slug")
		if model == "" || len(model) > 128 || len(slug) > 128 || !endpointSlug.MatchString(slug) || data["is_byok"] != false {
			return out, errCall
		}
		version := hosted.Str(data, "upstream_version")
		if len(version) > 128 {
			return out, errCall
		}
		// Hash only a closed sanitized proof projection; arbitrary metadata, prompts,
		// and provider exceptions are never emitted or hashed before redaction.
		proof := hosted.Object{"source": GenerationEndpoint, "generation_id": generation, "model_id": model, "provider_endpoint_slug": slug, "upstream_version": version, "is_byok": false}
		redacted, e := observability.Redact(proof, registered)
		if e != nil {
			return out, errCall
		}
		safe := redacted.(map[string]any)
		if safe["generation_id"] != generation || safe["model_id"] != model || safe["provider_endpoint_slug"] != slug || safe["upstream_version"] != version {
			return out, errCall
		}
		hash := hosted.CanonicalHash(safe)
		if !evidenceHash(hash, registered) {
			return out, errCall
		}
		return Identity{GenerationID: generation, ModelID: model, ProviderSlug: slug, Version: version, EvidenceHash: hash}, nil
	}
}
