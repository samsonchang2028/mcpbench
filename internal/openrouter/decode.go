package openrouter

import (
	"context"
	"encoding/json"
	"mcpbench/internal/agent"
	"mcpbench/internal/hosted"
	"regexp"
	"strconv"
	"strings"
)

func scalar(v any) (string, bool) {
	switch v.(type) {
	case nil, string, bool, json.Number:
		b, e := wireJSON(v)
		return string(b), e == nil && len(b) <= 128
	}
	return "", false
}
func token(v any) (int, bool) {
	n, ok := v.(json.Number)
	if !ok {
		return 0, false
	}
	i, e := strconv.ParseInt(string(n), 10, 64)
	return int(i), e == nil && i >= 0 && i <= 10000000
}
func (c *Client) decode(ctx context.Context, body []byte, status int, id, call string, inputBound int) (agent.Reply, hosted.Object, hosted.Object) {
	var out agent.Reply
	u := c.blank(id, call, "failure", "permanent", "not_reported")
	// Unparseable data cannot be safely decoded for literal-secret redaction.
	// Hash only a closed failure projection until a parsed sanitized value exists.
	safeHash := hosted.CanonicalHash(hosted.Object{"response": "unparseable", "http_status": status})
	invalid := func(issues []string, lex hosted.Object) {
		u["status"] = "invalid_response"
		u["error_kind"] = "invalid_response"
		u["invalid_response"] = hosted.Object{"issues": issues, "sanitized_response_hash": safeHash, "reported_token_lexemes": lex}
	}
	parsed, e := hosted.Parse(body, false)
	if e != nil {
		invalid([]string{"malformed_response"}, hosted.Object{})
		for _, k := range tokenFields {
			u[k+"_missing_reason"] = "invalid_response"
		}
		return out, u, nil
	}
	m, ok := parsed.(map[string]any)
	if !ok {
		invalid([]string{"malformed_response"}, hosted.Object{})
		for _, k := range tokenFields {
			u[k+"_missing_reason"] = "invalid_response"
		}
		return out, u, nil
	}
	// All strings entering evidence or private conversation are sanitized first.
	var sanitize func(any) any
	sanitize = func(v any) any {
		switch x := v.(type) {
		case string:
			return c.clean(x)
		case json.Number:
			// Numeric token lexemes can contain registered secret values too.
			// Preserve exact numbers only when redaction leaves them unchanged.
			if clean := c.clean(string(x)); clean != string(x) {
				return clean
			}
		case map[string]any:
			for k, v := range x {
				cleanKey := c.clean(k)
				if cleanKey != k {
					delete(x, k)
				}
				x[cleanKey] = sanitize(v)
			}
		case []any:
			for i, v := range x {
				x[i] = sanitize(v)
			}
		}
		return v
	}
	sanitize(m)
	// Decoding before redaction handles JSON-escaped secret values. Do not hash
	// the raw response, where equivalent escape spellings could bypass redaction.
	sanitized, e := wireJSON(m)
	if e != nil {
		invalid([]string{"malformed_response"}, hosted.Object{})
		for _, k := range tokenFields {
			u[k+"_missing_reason"] = "invalid_response"
		}
		return out, u, nil
	}
	safeHash = hosted.Hash(sanitized)
	set := func(field, reason string, v any) {
		if v != nil {
			u[field] = v
			u[reason] = nil
		}
	}
	gen := hosted.Str(m, "id")
	model := hosted.Str(m, "model")
	if len(gen) > 0 && len(gen) <= 128 {
		set("generation_id", "generation_missing_reason", gen)
	}
	if len(model) > 0 && len(model) <= 128 {
		set("model_id", "model_missing_reason", model)
	}
	usage := hosted.Obj(m, "usage")
	if usage != nil {
		set("usage_evidence_hash", "usage_missing_reason", safeHash)
		if n, ok := usage["cost"].(json.Number); ok {
			plain, nano, e := hosted.Decimal(string(n), true)
			if e == nil {
				set("cost_nano_usd", "cost_missing_reason", nano)
				u["cost_decimal_usd"] = plain
			}
		}
	}
	issues := []string{}
	lex := hosted.Object{}
	invalidTokens := false
	malformedTokens := false
	observed := hosted.Object{}
	for _, k := range []string{"prompt_tokens", "completion_tokens", "total_tokens"} {
		if v, ok := usage[k]; ok {
			observed[k] = v
		}
	}
	if details := hosted.Obj(usage, "completion_tokens_details"); details != nil {
		if v, ok := details["reasoning_tokens"]; ok {
			observed["reasoning_tokens"] = v
		}
	}
	if details := hosted.Obj(usage, "prompt_tokens_details"); details != nil {
		for k, target := range map[string]string{"cached_tokens": "cache_read_tokens", "cache_write_tokens": "cache_write_tokens"} {
			if v, ok := details[k]; ok {
				observed[target] = v
			}
		}
	}
	for k, v := range observed {
		n, ok := token(v)
		if !ok {
			invalidTokens = true
			if s, ok := scalar(v); ok {
				lex[k] = s
			} else {
				malformedTokens = true
			}
			continue
		}
		set(k, k+"_missing_reason", n)
	}
	p, pok := u["prompt_tokens"].(int)
	o, ook := u["completion_tokens"].(int)
	t, tok := u["total_tokens"].(int)
	if pok && p > inputBound || ook && int64(o) > c.profile.CompletionTokens || pok && ook && tok && p+o != t {
		invalidTokens = true
	}
	for field, parent := range map[string]int{"reasoning_tokens": o, "cache_read_tokens": p, "cache_write_tokens": p} {
		if n, ok := u[field].(int); ok && n > parent {
			invalidTokens = true
		}
	}
	if r, ok := u["cache_read_tokens"].(int); ok {
		if w, ok := u["cache_write_tokens"].(int); ok && r+w > p {
			invalidTokens = true
		}
	}
	if invalidTokens {
		for k, v := range observed {
			if s, ok := scalar(v); ok {
				lex[k] = s
			} else {
				malformedTokens = true
			}
		}
		for _, k := range tokenFields {
			u[k] = nil
			u[k+"_missing_reason"] = "invalid_response"
		}
		if len(lex) > 0 {
			issues = append(issues, "token_usage_invalid")
		}
		if malformedTokens {
			issues = append(issues, "malformed_response")
		}
	}
	// A collector is deliberately unavailable by default: current public provider
	// display names do not prove an endpoint slug. T044 must verify live metadata.
	if c.identity != nil && u["generation_id"] != nil {
		identity, e := c.identity(ctx, gen)
		if e == nil && identity.GenerationID == gen && identity.ModelID == model && identity.ProviderSlug != "" && len(identity.ProviderSlug) <= 128 && evidenceHash(identity.EvidenceHash, c.secrets) {
			set("provider_slug", "provider_missing_reason", c.clean(identity.ProviderSlug))
			set("identity_evidence_hash", "identity_missing_reason", identity.EvidenceHash)
			if identity.Version != "" && len(identity.Version) <= 128 {
				set("upstream_version", "version_missing_reason", c.clean(identity.Version))
			}
		}
	}
	if u["identity_evidence_hash"] == nil {
		reason := "identity_unavailable"
		// Generation records can be published minutes after the completion
		// (BUG-063). With a collector, a generation ID and the pinned model, the
		// identity is pending: host settlement must verify provider, endpoint pin
		// and exact charge before the attempt can be comparison-valid.
		if c.identity != nil && u["generation_id"] != nil && model == c.profile.ModelID {
			reason = "identity_pending"
		}
		u["identity_missing_reason"] = reason
		u["provider_missing_reason"] = reason
	}
	if model != "" && model != c.profile.ModelID || u["provider_slug"] != nil && u["provider_slug"] != c.config["provider_slug"] {
		issues = append(issues, "route_drift")
	}
	if c.config["upstream_version"] != nil && u["upstream_version"] != c.config["upstream_version"] {
		issues = append(issues, "version_drift")
	}
	for _, prior := range c.usage {
		if u["generation_id"] != nil && prior["generation_id"] == u["generation_id"] {
			issues = append(issues, "malformed_response")
			for _, k := range tokenFields {
				u[k] = nil
				u[k+"_missing_reason"] = "invalid_response"
			}
			break
		}
	}
	if len(issues) > 0 {
		invalid(issues, lex)
		return out, u, nil
	}
	// Unknown charge always ends the attempt, even on a nominal HTTP success.
	if u["cost_nano_usd"] == nil {
		u["status"] = "unknown"
		u["error_kind"] = "transport_unknown"
		return out, u, nil
	}
	bound, _ := hosted.CallBound(c.config)
	if u["cost_nano_usd"].(int64) > bound {
		invalid([]string{"malformed_response"}, hosted.Object{})
		for _, k := range tokenFields {
			u[k] = nil
			u[k+"_missing_reason"] = "invalid_response"
		}
		return out, u, nil
	}
	if (u["identity_evidence_hash"] == nil && u["identity_missing_reason"] != "identity_pending") || !pok || !ook || !tok {
		return out, u, nil
	}
	if status != 200 {
		if status == 429 || status == 502 || status == 503 || status == 504 {
			u["error_kind"] = "transient"
		}
		return out, u, nil
	}
	choices, ok := m["choices"].([]any)
	if !ok || len(choices) != 1 {
		return out, u, nil
	}
	choice, ok := choices[0].(map[string]any)
	if !ok {
		return out, u, nil
	}
	message := hosted.Obj(choice, "message")
	if hosted.Str(message, "role") != "assistant" || message["refusal"] != nil {
		return out, u, nil
	}
	out.Message.Role = "assistant"
	out.Message.Content = hosted.Str(message, "content")
	out.Done = true
	out.PromptEvalCount = &p
	out.EvalCount = &o
	if tc, present := message["tool_calls"]; present && tc != nil {
		calls, ok := tc.([]any)
		if !ok || len(calls) > 12 {
			return agent.Reply{}, u, nil
		}
		seen := map[string]bool{}
		for _, raw := range calls {
			row, ok := raw.(map[string]any)
			if !ok || row["type"] != "function" {
				return agent.Reply{}, u, nil
			}
			rid := hosted.Str(row, "id")
			if rid == "" || len(rid) > 128 || seen[rid] {
				return agent.Reply{}, u, nil
			}
			seen[rid] = true
			function := hosted.Obj(row, "function")
			args, ok := function["arguments"].(string)
			if !ok || len(args) > 32768 {
				return agent.Reply{}, u, nil
			}
			out.Message.ToolCalls = append(out.Message.ToolCalls, toolCall(rid, hosted.Str(function, "name"), args))
		}
	}
	private := hosted.Object{}
	for _, key := range []string{"reasoning", "reasoning_details"} {
		if value, ok := message[key]; ok && value != nil {
			private[key] = value
		}
	}
	// Private reasoning is carried into later turns; its size cap scales with the
	// profile's completion budget (OpenRouter returns the text in both fields):
	// P1 16384 bytes as before, P2 16*4096 = 65536 bytes.
	b, e := wireJSON(private)
	if e != nil || len(b) > max(16384, 16*int(c.profile.CompletionTokens)) {
		return agent.Reply{}, u, nil
	}
	u["status"] = "success"
	u["error_kind"] = "none"
	return out, u, private
}

var hashPattern = regexp.MustCompile(`^[a-f0-9]{64}$`)

func evidenceHash(s string, secrets []string) bool {
	if !hashPattern.MatchString(s) {
		return false
	}
	for _, secret := range secrets {
		if secret != "" && strings.Contains(s, secret) {
			return false
		}
	}
	return true
}
