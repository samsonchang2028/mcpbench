// Package openrouter implements a serial, non-streaming, fixed-route hosted adapter.
package openrouter

import (
	"bytes"
	"context"
	"crypto/rand"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"mcpbench/internal/agent"
	"mcpbench/internal/hosted"
	"mcpbench/observability"
	"net/http"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"time"
	"unicode/utf8"
)

const Endpoint = "https://openrouter.ai/api/v1/chat/completions"
const KeyPath = "/run/secrets/openrouter-api-key"

var errCall = errors.New("hosted request failed")

// Identity must originate from authenticated generation/endpoint metadata tied
// to this generation and model. A display name is never a provider slug.
type Identity struct{ GenerationID, ModelID, ProviderSlug, Version, EvidenceHash, EndpointID string }
type IdentityCollector func(context.Context, string) (Identity, error)

// Options are code-level dependency seams. No endpoint or key path override is
// accepted by the command or invocation. Tests supply fictional credentials.
type Options struct {
	Transport http.RoundTripper
	Identity  IdentityCollector
	Now       func() time.Time
	StartedAt time.Time
	// Diagnostics receives one line per non-200 reply (default os.Stderr).
	Diagnostics io.Writer
}
type Client struct {
	diag                io.Writer
	retries             int
	invocation          hosted.Object
	config              hosted.Object
	profile             hosted.Profile
	key                 string
	secrets             []string
	http                *http.Client
	identity            IdentityCollector
	now                 func() time.Time
	started             time.Time
	stream, agentStream string
	trace, calls        *os.File
	usage               []hosted.Object
	records, callRows   []hosted.Object
	priorPayload        []byte
	privateMessages     map[int]hosted.Object
	previousRequest     string
	stopped, broken     bool
}

func uuid() string {
	var b [16]byte
	if _, e := rand.Read(b[:]); e != nil {
		return ""
	}
	b[6] = (b[6] & 15) | 64
	b[8] = (b[8] & 63) | 128
	return fmt.Sprintf("%x-%x-%x-%x-%x", b[:4], b[4:6], b[6:8], b[8:10], b[10:])
}
func New(inv hosted.Object, key, output, agentStream string, secrets []string, opt Options) (*Client, error) {
	now := opt.Now
	if now == nil {
		now = time.Now
	}
	raw, e := hosted.Canonical(inv)
	if e != nil {
		return nil, hosted.ErrInvalid
	}
	validated, e := hosted.ValidateInvocation(raw, now())
	if e != nil {
		return nil, e
	}
	inv = validated
	profile, ok := hosted.ProfileOf(hosted.Obj(inv, "config"))
	if !ok {
		return nil, hosted.ErrInvalid
	}
	if key == "" || len(key) > 4096 || (!utf8.ValidString(key) || strings.ContainsAny(key, "\r\n\x00")) || agentStream == "" {
		return nil, hosted.ErrInvalid
	}
	// Per-call HTTP deadline is the profile's model timeout (P1 120 s, P2 300 s).
	modelTimeout := time.Duration(profile.ModelTimeoutMS) * time.Millisecond
	transport := opt.Transport
	if transport == nil {
		transport = &http.Transport{Proxy: nil, ResponseHeaderTimeout: modelTimeout}
	}
	c := &Client{invocation: inv, config: hosted.Obj(inv, "config"), profile: profile, key: key, secrets: append(append([]string{}, secrets...), key), http: &http.Client{Transport: transport, Timeout: modelTimeout, CheckRedirect: func(*http.Request, []*http.Request) error { return errCall }}, identity: opt.Identity, now: now, started: now(), stream: uuid(), agentStream: agentStream, usage: []hosted.Object{}, records: []hosted.Object{}, callRows: []hosted.Object{}, privateMessages: map[int]hosted.Object{}}
	if !opt.StartedAt.IsZero() {
		c.started = opt.StartedAt
	}
	c.diag = opt.Diagnostics
	if c.diag == nil {
		c.diag = os.Stderr
	}
	if c.stream == "" || c.stream == agentStream {
		return nil, errCall
	}
	c.trace, e = os.OpenFile(filepath.Join(output, "hosted-events.jsonl"), os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0600)
	if e != nil {
		return nil, errCall
	}
	c.calls, e = os.OpenFile(filepath.Join(output, "hosted-calls.jsonl"), os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0600)
	if e != nil {
		c.trace.Close()
		return nil, errCall
	}
	d, e := os.Open(output)
	if e != nil {
		c.Close()
		return nil, errCall
	}
	e = d.Sync()
	d.Close()
	if e != nil {
		c.Close()
		return nil, errCall
	}
	return c, nil
}
func (c *Client) Close() error {
	var e, error2 error
	if c.trace != nil {
		e = c.trace.Close()
		c.trace = nil
	}
	if c.calls != nil {
		error2 = c.calls.Close()
		c.calls = nil
	}
	if e != nil || error2 != nil {
		return errCall
	}
	return nil
}
func (c *Client) elapsed() int64 { return max(0, c.now().Sub(c.started).Milliseconds()) }
func (c *Client) clean(s string) string {
	v, e := observability.Redact(s, c.secrets)
	if e != nil {
		return observability.Redacted
	}
	return v.(string)
}
func (c *Client) base() hosted.Object {
	q := hosted.Obj(c.invocation, "request")
	m := hosted.Object{}
	for _, k := range []string{"run_id", "attempt_id", "config_hash", "grant_id", "admission_hash"} {
		m[k] = q[k]
	}
	return m
}
func (c *Client) write(f *os.File, row hosted.Object) error {
	b, e := hosted.Canonical(row)
	if e != nil || len(b) > 1048576 {
		c.broken = true
		return errCall
	}
	if f == nil {
		c.broken = true
		return errCall
	}
	n, e := f.Write(append(b, '\n'))
	if e != nil || n != len(b)+1 || f.Sync() != nil {
		c.broken = true
		return errCall
	}
	return nil
}
func (c *Client) event(call hosted.Object, phase string, ms int64) error {
	r := c.base()
	for _, k := range []string{"stream_id", "agent_stream_id", "call_id", "request_id"} {
		r[k] = call[k]
	}
	r["sequence"] = len(c.records) + 1
	r["phase"] = phase
	r["elapsed_ms"] = ms
	if e := c.write(c.trace, r); e != nil {
		return e
	}
	c.records = append(c.records, r)
	return nil
}
func (c *Client) payload(call agent.Call) ([]byte, error) {
	messages := []any{}
	for i, m := range call.Messages {
		row := hosted.Object{"role": m.Role, "content": m.Content}
		if m.ToolCallID != "" {
			row["tool_call_id"] = m.ToolCallID
		}
		if len(m.ToolCalls) > 0 {
			t := []any{}
			for _, tc := range m.ToolCalls {
				t = append(t, hosted.Object{"id": tc.ID, "type": "function", "function": hosted.Object{"name": tc.Function.Name, "arguments": string(tc.Function.Arguments)}})
			}
			row["tool_calls"] = t
		}
		if p, ok := c.privateMessages[i]; ok {
			for k, v := range p {
				row[k] = v
			}
		}
		messages = append(messages, row)
	}
	rates := hosted.Obj(c.config, "token_rates_nano_usd_per_million")
	price := func(k string) json.Number {
		return json.Number(fmt.Sprintf("%d.%09d", hosted.Int(rates, k)/1000000000, hosted.Int(rates, k)%1000000000))
	}
	// Model, max_tokens and reasoning effort come from the validated config's
	// profile. temperature and reasoning effort are schema constants for every
	// profile; P1 bytes are unchanged (no transforms key).
	p := hosted.Object{"model": c.profile.ModelID, "messages": messages, "tools": call.Tools, "stream": false, "max_tokens": c.profile.CompletionTokens, "temperature": 0, "reasoning": hosted.Object{"effort": hosted.Str(c.config, "reasoning_effort")}, "usage": hosted.Object{"include": true}, "provider": hosted.Object{"only": []string{hosted.Str(c.config, "provider_slug")}, "allow_fallbacks": false, "require_parameters": true, "zdr": true, "data_collection": "deny", "max_price": hosted.Object{"prompt": price("prompt"), "completion": price("completion")}}}
	if c.profile.EmptyTransforms {
		// Disable OpenRouter prompt transforms (middle-out trimming) explicitly.
		p["transforms"] = []any{}
	}
	raw, e := wireJSON(p)
	if e != nil {
		return nil, e
	}
	for _, secret := range c.secrets {
		if secret != "" && bytes.Contains(raw, []byte(secret)) {
			return nil, errCall
		}
	}
	if c.overflows(len(raw)) {
		return nil, overflowError{}
	}
	return raw, nil
}

// overflows is the profile's pre-dispatch input preflight. P1: one token per
// request byte plus 512 framing bytes must fit the 7168-token input bound. P2
// (provider_context_limit): the request may be at most 1,000,000 bytes; the
// provider enforces its 262144-token context and the reservation already
// bills the full provider context (hosted.CallBound).
func (c *Client) overflows(n int) bool {
	if c.profile.MaxRequestBytes > 0 {
		return n > c.profile.MaxRequestBytes
	}
	return n+c.profile.FramingBytes > int(c.profile.InputBound)
}

// inputBound is the call's recorded input_tokens_upper_bound and its evidence.
func (c *Client) inputBound(payload []byte) (int, hosted.Object) {
	if c.profile.MaxRequestBytes > 0 {
		b := int(c.profile.InputBound)
		return b, hosted.Object{"method": "provider-context-limit", "payload_hash": hosted.Hash(payload), "request_bytes": len(payload), "max_request_bytes": c.profile.MaxRequestBytes, "context_tokens": c.profile.ContextTokens, "completion_tokens": c.profile.CompletionTokens, "bound": b}
	}
	b := len(payload) + c.profile.FramingBytes
	return b, hosted.Object{"method": "one-token-per-byte-plus-wire-framing", "payload_hash": hosted.Hash(payload), "framing_bytes": c.profile.FramingBytes, "bound": b}
}

type chargedError struct{}

func (chargedError) Error() string          { return "hosted charged transient failure" }
func (chargedError) ChargedTransient() bool { return true }

type preflightError struct{}

// overflowError is a proven pre-dispatch refusal: the request exceeds the
// profile's input preflight (P1: the conservative byte bound exceeds the
// 7168-token input limit; P2: the request exceeds 1,000,000 bytes). The loop
// maps it to context_overflow.
type overflowError struct{}

func (overflowError) Error() string         { return "hosted input exceeds the context bound" }
func (overflowError) NotDispatched() bool   { return true }
func (overflowError) ContextOverflow() bool { return true }

func (preflightError) Error() string       { return "hosted request rejected before dispatch" }
func (preflightError) NotDispatched() bool { return true }

func (c *Client) Complete(ctx context.Context, in agent.Call) (agent.Reply, error) {
	var out agent.Reply
	remaining := max(0, c.profile.TaskTimeoutMS-c.elapsed())
	ctx, taskCancel := context.WithTimeout(ctx, time.Duration(remaining)*time.Millisecond)
	defer taskCancel()
	ctx, cancel := context.WithTimeout(ctx, time.Duration(c.profile.ModelTimeoutMS)*time.Millisecond)
	defer cancel()
	if c.stopped || c.broken {
		return out, errCall
	}
	if len(c.usage) >= 8 || c.elapsed() > c.profile.TaskTimeoutMS || ctx.Err() != nil {
		return out, preflightError{}
	}
	payload, e := c.payload(in)
	if e != nil {
		var overflow overflowError
		if errors.As(e, &overflow) {
			return out, overflow
		}
		return out, preflightError{}
	}
	if len(c.usage) > 0 && c.usage[len(c.usage)-1]["error_kind"] == "transient" && !in.Retry {
		c.stopped = true
		return out, preflightError{}
	}
	if in.Retry {
		if c.retries >= 1 {
			return out, preflightError{}
		}
		if len(c.usage) == 0 || c.usage[len(c.usage)-1]["error_kind"] != "transient" || !bytes.Equal(payload, c.priorPayload) {
			return out, preflightError{}
		}
	}
	if in.Retry {
		c.retries++
	}
	c.priorPayload = append([]byte{}, payload...)
	bound, e := hosted.CallBound(c.config)
	if e != nil || int64(len(c.callRows)+1)*bound > hosted.Int(hosted.Obj(c.invocation, "admission"), "grant_nano_usd") {
		return out, preflightError{}
	}
	id := uuid()
	if id == "" {
		return out, preflightError{}
	}
	call := c.base()
	call["schema_version"] = 1
	call["stream_id"] = c.stream
	call["agent_stream_id"] = c.agentStream
	call["call_id"] = in.CallID
	call["request_id"] = id
	call["index"] = len(c.callRows) + 1
	call["retry_of"] = nil
	if in.Retry {
		call["retry_of"] = c.previousRequest
	}
	call["transient_retry"] = in.Retry
	inputBound, boundEvidence := c.inputBound(payload)
	call["input_tokens_upper_bound"] = inputBound
	call["input_bound_method"] = c.profile.InputBoundMethod
	call["input_bound_evidence_hash"] = hosted.CanonicalHash(boundEvidence)
	call["prompt_hash"] = hosted.Hash(payload)
	call["payload_hash"] = hosted.Hash(payload)
	call["reserved_nano_usd"] = bound
	call["reserved_at_ms"] = c.elapsed()
	call["dispatch_at_ms"] = c.elapsed()
	call["requested_context_tokens"] = c.profile.ContextTokens
	call["requested_completion_tokens"] = c.profile.CompletionTokens
	call["requested_model_id"] = c.profile.ModelID
	call["requested_provider_slug"] = c.config["provider_slug"]
	// The complete call intent and both phase records must survive before HTTP.
	if hosted.Shape("HostedCall", call) != nil {
		return out, preflightError{}
	}
	if e = c.write(c.calls, call); e != nil {
		c.stopped, c.broken = true, true
		return out, e
	}
	c.callRows = append(c.callRows, call)
	// From here the intent row is durable. The host treats a journaled intent with
	// no matching outcome as an unknown charge, so any failure before HTTP must
	// stop and break this client: no later request may occur.
	if e = c.event(call, "reserved", call["reserved_at_ms"].(int64)); e != nil {
		c.stopped, c.broken = true, true
		return out, e
	}
	if e = c.event(call, "dispatched", call["dispatch_at_ms"].(int64)); e != nil {
		c.stopped, c.broken = true, true
		return out, e
	}
	c.previousRequest = id
	req, e := http.NewRequestWithContext(ctx, "POST", Endpoint, bytes.NewReader(payload))
	if e != nil {
		c.stopped, c.broken = true, true
		return out, errCall
	}
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("Authorization", "Bearer "+c.key)
	resp, e := c.http.Do(req)
	if e != nil {
		u := c.blank(id, in.CallID, "unknown", "transport_unknown", "response_lost")
		c.usage = append(c.usage, u)
		c.stopped = true
		c.event(call, "unknown", c.elapsed())
		return out, errCall
	}
	body, e := io.ReadAll(io.LimitReader(resp.Body, 1048577))
	resp.Body.Close()
	if e != nil || len(body) > 1048576 {
		u := c.blank(id, in.CallID, "unknown", "transport_unknown", "response_lost")
		c.usage = append(c.usage, u)
		c.stopped = true
		c.event(call, "unknown", c.elapsed())
		return out, errCall
	}
	out, u, private := c.decode(ctx, body, resp.StatusCode, id, in.CallID, inputBound)
	if resp.StatusCode != http.StatusOK {
		fmt.Fprintln(c.diag, c.httpDiagnostic(resp.StatusCode, body))
	}
	c.usage = append(c.usage, u)
	phase := "settled"
	if u["cost_nano_usd"] == nil {
		phase = "unknown"
	}
	if e = c.event(call, phase, c.elapsed()); e != nil {
		c.stopped = true
		return agent.Reply{}, e
	}
	if u["status"] == "success" {
		if private != nil && !in.Standalone {
			c.privateMessages[len(in.Messages)] = private
		}
		return out, nil
	}
	if u["status"] == "failure" && u["error_kind"] == "transient" && u["cost_nano_usd"] != nil {
		return out, chargedError{}
	}
	c.stopped = true
	if c.providerContextOverflow(resp.StatusCode, body) {
		// Measurement only: the usage row, its unknown/failure status and the
		// held settlement are exactly as decoded above.
		return agent.Reply{}, providerOverflowError{}
	}
	return agent.Reply{}, errCall
}

// providerOverflowError is a dispatched P2 request the provider refused for
// exceeding its context length. Unlike overflowError it was sent (the model
// call counts); the agent records failure code context_overflow. Its charge
// evidence is untouched, so settlement stays as decode left it.
type providerOverflowError struct{}

func (providerOverflowError) Error() string {
	return "hosted provider rejected the input as over its context length"
}
func (providerOverflowError) ContextOverflow() bool { return true }

var contextLengthMessage = regexp.MustCompile(`(?i)(maximum context length|context[ _-]length[ _-]exceeded|exceeds? (the )?(model's |maximum )?context (length|window))`)

// providerContextOverflow reports whether a P2 (provider_context_limit) reply
// is HTTP 400 with an OpenRouter error message naming the context length. P1
// has a proven pre-dispatch byte bound, so it never takes this path.
func (c *Client) providerContextOverflow(status int, body []byte) bool {
	if c.profile.MaxRequestBytes == 0 || status != http.StatusBadRequest {
		return false
	}
	var doc struct {
		Error struct {
			Message string `json:"message"`
		} `json:"error"`
	}
	return json.Unmarshal(body, &doc) == nil && len(doc.Error.Message) <= 4096 && contextLengthMessage.MatchString(doc.Error.Message)
}

// httpDiagnostic is a one-line operator triage note for a non-200 reply: the
// status plus OpenRouter's error code/message, redacted of registered secrets,
// restricted to a conservative character set and bounded. It never carries the
// request, the key or response content beyond the provider's error text.
func (c *Client) httpDiagnostic(status int, body []byte) string {
	var doc struct {
		Error struct {
			Code    any    `json:"code"`
			Message string `json:"message"`
		} `json:"error"`
	}
	code, message := "", ""
	if json.Unmarshal(body, &doc) == nil {
		code, message = fmt.Sprint(doc.Error.Code), doc.Error.Message
	}
	safe := func(v string, n int) string {
		v = c.clean(v)
		b := strings.Builder{}
		for _, r := range v {
			if r < 128 && (r == ' ' || r == '.' || r == ',' || r == ':' || r == '_' || r == '/' || r == '-' || r == '(' || r == ')' || r >= '0' && r <= '9' || r >= 'A' && r <= 'Z' || r >= 'a' && r <= 'z') {
				b.WriteRune(r)
			}
			if b.Len() >= n {
				break
			}
		}
		return b.String()
	}
	return fmt.Sprintf("mcpbench: hosted http_status=%d code=%s message=%s", status, safe(code, 32), safe(message, 300))
}
func (c *Client) blank(id, call, status, kind, reason string) hosted.Object {
	u := hosted.Object{"schema_version": 1, "currency": "USD", "cost_unit": "nanoUSD", "error_kind": kind, "request_id": id, "call_id": call, "status": status, "invalid_response": nil}
	for f, r := range map[string]string{"generation_id": "generation_missing_reason", "model_id": "model_missing_reason", "provider_slug": "provider_missing_reason", "upstream_version": "version_missing_reason", "identity_evidence_hash": "identity_missing_reason", "usage_evidence_hash": "usage_missing_reason", "cost_nano_usd": "cost_missing_reason"} {
		u[f] = nil
		u[r] = reason
	}
	u["cost_decimal_usd"] = nil
	for _, k := range tokenFields {
		u[k] = nil
		u[k+"_missing_reason"] = reason
	}
	return u
}

var tokenFields = []string{"prompt_tokens", "completion_tokens", "total_tokens", "reasoning_tokens", "cache_read_tokens", "cache_write_tokens"}

func (c *Client) Result(result agent.AgentResult) hosted.Object {
	m := c.base()
	m["schema_version"] = 1
	m["agent_result"] = result
	m["usage"] = c.usage
	m["task_elapsed_ms"] = c.elapsed()
	m["trace_complete"] = !c.broken
	// A run that made no model request has no settled usage and is never a
	// valid comparison (for example the MCP-connect-failure path).
	valid := !c.broken && !c.stopped && len(c.usage) > 0
	for i, u := range c.usage {
		if u["cost_nano_usd"] == nil || (u["identity_evidence_hash"] == nil && u["identity_missing_reason"] != "identity_pending") || u["status"] == "invalid_response" || u["status"] == "unknown" {
			valid = false
		}
		if u["status"] == "failure" {
			if u["error_kind"] != "transient" || i+1 >= len(c.usage) || c.usage[i+1]["status"] != "success" || c.callRows[i+1]["retry_of"] != u["request_id"] {
				valid = false
			}
		}
	}
	m["comparison_valid"] = valid
	return m
}

func wireJSON(v any) ([]byte, error) {
	var b bytes.Buffer
	e := json.NewEncoder(&b)
	e.SetEscapeHTML(false)
	if err := e.Encode(v); err != nil {
		return nil, errCall
	}
	return bytes.TrimSuffix(b.Bytes(), []byte("\n")), nil
}
