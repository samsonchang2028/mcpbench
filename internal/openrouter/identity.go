package openrouter

import (
	"context"
	"encoding/json"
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

// Pin is the trusted endpoint pin from the hosted config: the exact
// provider.only slug and the provider display name its endpoint listing reports.
type Pin struct{ Slug, ProviderName string }

var endpointID = regexp.MustCompile(`^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$`)

// GenerationIdentityCollector collects authenticated generation metadata using
// only the fixed HTTPS endpoint. If the record carries an explicit
// provider_endpoint_slug, that observation is used. T044 observed (2026-11-22)
// that OpenRouter generation records carry no endpoint slug, only
// provider_name and provider_responses[].endpoint_id. Under the operator-approved
// rule the record is then accepted only when provider_name equals the pinned
// endpoint's listed provider name, the final provider response succeeded with a
// well-formed endpoint_id, and the key is not BYOK; the slug is the request's
// provider.only pin (allow_fallbacks=false), never a display-name mapping. The
// host additionally requires one endpoint_id across all settled runs. Records
// can lag the completion, so 404 is retried briefly within the call context.
// Transport injection is a code-only test seam and cannot select a URL.
func GenerationIdentityCollector(key string, secrets []string, transport http.RoundTripper, pin Pin) IdentityCollector {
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
		var b []byte
		for attempt := 0; ; attempt++ {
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
			b, e = io.ReadAll(io.LimitReader(resp.Body, 1048577))
			resp.Body.Close()
			if resp.StatusCode == 404 && attempt < identityRetries {
				select {
				case <-ctx.Done():
					return out, errCall
				case <-time.After(identityDelay):
				}
				continue
			}
			if resp.StatusCode != 200 || e != nil || len(b) > 1048576 {
				return out, errCall
			}
			break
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
		if model == "" || len(model) > 128 || len(slug) > 128 || data["is_byok"] != false {
			return out, errCall
		}
		basis, provider, endpoint := "provider_endpoint_slug", "", ""
		if slug == "" {
			provider, endpoint = hosted.Str(data, "provider_name"), finalEndpoint(data)
			if pin.ProviderName == "" || provider != pin.ProviderName || endpoint == "" {
				return out, errCall
			}
			basis, slug = "provider_name_and_request_pin", pin.Slug
		}
		if !endpointSlug.MatchString(slug) {
			return out, errCall
		}
		version := hosted.Str(data, "upstream_version")
		if len(version) > 128 {
			return out, errCall
		}
		// Hash only a closed sanitized proof projection; arbitrary metadata, prompts,
		// and provider exceptions are never emitted or hashed before redaction.
		proof := hosted.Object{"source": GenerationEndpoint, "generation_id": generation, "model_id": model, "provider_endpoint_slug": slug, "upstream_version": version, "is_byok": false, "basis": basis, "provider_name": provider, "endpoint_id": endpoint}
		redacted, e := observability.Redact(proof, registered)
		if e != nil {
			return out, errCall
		}
		safe := redacted.(map[string]any)
		if safe["generation_id"] != generation || safe["model_id"] != model || safe["provider_endpoint_slug"] != slug || safe["upstream_version"] != version || safe["provider_name"] != provider || safe["endpoint_id"] != endpoint {
			return out, errCall
		}
		hash := hosted.CanonicalHash(safe)
		if !evidenceHash(hash, registered) {
			return out, errCall
		}
		return Identity{GenerationID: generation, ModelID: model, ProviderSlug: slug, Version: version, EvidenceHash: hash, EndpointID: endpoint}, nil
	}
}

// Brief wait only: a still-unpublished record becomes identity_pending (BUG-063).
var identityRetries, identityDelay = 5, time.Second

// finalEndpoint returns the endpoint_id of the last provider response when it
// succeeded, was not BYOK, and is a well-formed UUID; otherwise "".
func finalEndpoint(data map[string]any) string {
	rows, ok := data["provider_responses"].([]any)
	if !ok || len(rows) == 0 || len(rows) > 16 {
		return ""
	}
	last, ok := rows[len(rows)-1].(map[string]any)
	if !ok || last["is_byok"] != false || hosted.Str(last, "provider_name") != hosted.Str(data, "provider_name") {
		return ""
	}
	if n, ok := last["status"].(json.Number); !ok || n.String() != "200" {
		return ""
	}
	id := hosted.Str(last, "endpoint_id")
	if !endpointID.MatchString(id) {
		return ""
	}
	return id
}
