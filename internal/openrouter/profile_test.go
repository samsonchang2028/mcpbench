package openrouter

import (
	"bufio"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"mcpbench/internal/agent"
	"mcpbench/internal/hosted"
	"mcpbench/internal/ollama"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

// p1PayloadSHA256 is the wire request of fixedCall() under the P1 example
// invocation, recorded from the pre-profile client (commit 1b44538). P1 bytes,
// and therefore P1 payload/prompt hashes, must never change.
const p1PayloadSHA256 = "43cd9d0a0b1d79df9057cd361d3a39418d8990c3e9409c3efa31d03c2d996569"

func fixedCall(t *testing.T) agent.Call {
	t.Helper()
	raw, e := os.ReadFile("../agent/testdata/full-context-history.json")
	if e != nil {
		t.Fatal(e)
	}
	var history ollama.Request
	if json.Unmarshal(raw, &history) != nil {
		t.Fatal("history")
	}
	return agent.Call{Messages: history.Messages, Tools: history.Tools, CallID: "call-golden-1"}
}

// rebind recomputes every hash and the prefunded grant of an edited fictional
// invocation, so that only the edit under test can make it invalid.
func rebind(t *testing.T, m hosted.Object) []byte {
	t.Helper()
	c, q, a, g := hosted.Obj(m, "config"), hosted.Obj(m, "request"), hosted.Obj(m, "admission"), hosted.Obj(m, "reserved_grant")
	h := hosted.CanonicalHash(c)
	for _, row := range []hosted.Object{q, a, g} {
		row["config_hash"] = h
	}
	if bound, e := hosted.CallBound(c); e == nil {
		a["grant_nano_usd"], g["granted_nano_usd"], g["outstanding_nano_usd"] = 8*bound, 8*bound, 8*bound
	}
	for _, row := range []hosted.Object{q, g} {
		row["admission_hash"] = hosted.CanonicalHash(a)
	}
	b, e := os.ReadFile("../../contracts/hosted/v1/bundle.example.json")
	if e != nil {
		t.Fatal(e)
	}
	bundle, e := hosted.Parse(b, true)
	if e != nil {
		t.Fatal(e)
	}
	reserved := hosted.Obj(bundle.(map[string]any), "ledger_reserved")
	reserved["grants"].([]any)[len(reserved["grants"].([]any))-1] = g
	m["reserved_ledger_hash"] = hosted.CanonicalHash(reserved)
	raw, e := hosted.Canonical(m)
	if e != nil {
		t.Fatal(e)
	}
	return raw
}

func setProfile(m hosted.Object, model, provider string, context, completion, providerContext, providerCompletion int64) {
	c, q := hosted.Obj(m, "config"), hosted.Obj(m, "request")
	c["model_id"], c["provider_slug"] = model, provider
	c["context_tokens"], c["completion_tokens"] = context, completion
	c["provider_context_tokens"], c["provider_completion_tokens"] = providerContext, providerCompletion
	b := hosted.Obj(q, "budgets")
	b["context_tokens"], b["output_tokens"] = context, completion
	// Model timeout follows the context size's profile (P1 120 s, P2 300 s).
	timeout := int64(120000)
	if context == 262144 {
		timeout = 300000
	}
	c["model_timeout_ms"], b["model_timeout_ms"] = timeout, timeout
}

// p2Invocation is the fictional P2 (Gemma 262K) invocation.
func p2Invocation(t *testing.T) hosted.Object {
	t.Helper()
	m := invocation(t)
	setProfile(m, "google/gemma-4-31b-it", "deepinfra/fp8", 262144, 4096, 262144, 16384)
	v, e := hosted.ValidateInvocation(rebind(t, m), time.Now())
	if e != nil {
		t.Fatal("P2 invocation rejected:", e)
	}
	return v
}

func client(t *testing.T, inv hosted.Object, rt http.RoundTripper) (*Client, string) {
	t.Helper()
	dir := t.TempDir()
	c, e := New(inv, "fictional-test-key", dir, "00000000-0000-4000-8000-000000000001", nil, Options{Identity: identity, Transport: rt})
	if e != nil {
		t.Fatal(e)
	}
	t.Cleanup(func() { c.Close() })
	return c, dir
}

func TestP1RequestBytesUnchanged(t *testing.T) {
	c, _ := client(t, invocation(t), nil)
	if c.profile.ModelID != "openai/gpt-oss-20b" || c.profile.CompletionTokens != 1024 {
		t.Fatalf("P1 profile %+v", c.profile)
	}
	payload, e := c.payload(fixedCall(t))
	if e != nil {
		t.Fatal(e)
	}
	if got := hosted.Hash(payload); got != p1PayloadSHA256 {
		t.Fatalf("P1 request bytes changed: sha256 %s", got)
	}
	if strings.Contains(string(payload), "transforms") {
		t.Fatal("P1 must not send transforms")
	}
	// The recorded bound and its evidence hash are the pre-profile formula.
	bound, evidence := c.inputBound(payload)
	want := hosted.CanonicalHash(hosted.Object{"method": "one-token-per-byte-plus-wire-framing", "payload_hash": hosted.Hash(payload), "framing_bytes": 512, "bound": len(payload) + 512})
	if bound != len(payload)+512 || hosted.CanonicalHash(evidence) != want || c.profile.InputBoundMethod != "conservative_byte_bound" {
		t.Fatal("P1 input bound evidence changed")
	}
}

func gemmaResponse(g string, completion int) string {
	return fmt.Sprintf(`{"id":%q,"model":"google/gemma-4-31b-it","choices":[{"message":{"role":"assistant","content":"done"}}],"usage":{"cost":2.2e-7,"prompt_tokens":100,"completion_tokens":%d,"total_tokens":%d,"completion_tokens_details":{"reasoning_tokens":0},"prompt_tokens_details":{"cached_tokens":0,"cache_write_tokens":0}}}`, g, completion, 100+completion)
}

func gemmaIdentity(ctx context.Context, g string) (Identity, error) {
	return Identity{GenerationID: g, ModelID: "google/gemma-4-31b-it", ProviderSlug: "deepinfra/fp8", EvidenceHash: strings.Repeat("7", 64)}, nil
}

func TestP2RequestBodyAndCallRecord(t *testing.T) {
	var sent []byte
	rt := roundTrip(func(r *http.Request) (*http.Response, error) {
		sent, _ = io.ReadAll(r.Body)
		return &http.Response{StatusCode: 200, Body: io.NopCloser(strings.NewReader(gemmaResponse("gen-p2-1", 3000))), Header: http.Header{}}, nil
	})
	dir := t.TempDir()
	c, e := New(p2Invocation(t), "fictional-test-key", dir, "00000000-0000-4000-8000-000000000001", nil, Options{Identity: gemmaIdentity, Transport: rt})
	if e != nil {
		t.Fatal(e)
	}
	defer c.Close()
	if _, e = c.Complete(context.Background(), fixedCall(t)); e != nil {
		t.Fatal(e)
	}
	var body map[string]any
	if json.Unmarshal(sent, &body) != nil {
		t.Fatal("body")
	}
	transforms, ok := body["transforms"].([]any)
	if body["model"] != "google/gemma-4-31b-it" || body["max_tokens"] != float64(4096) || !ok || len(transforms) != 0 || body["temperature"] != float64(0) {
		t.Fatalf("P2 body: model=%v max_tokens=%v transforms=%v", body["model"], body["max_tokens"], body["transforms"])
	}
	if r := body["reasoning"].(map[string]any); r["effort"] != "low" {
		t.Fatal("P2 reasoning effort")
	}
	if p := body["provider"].(map[string]any); fmt.Sprint(p["only"]) != "[deepinfra/fp8]" || p["allow_fallbacks"] != false {
		t.Fatal("P2 provider pin")
	}
	if !strings.Contains(string(sent), `"transforms":[]`) {
		t.Fatal("P2 transforms must be the empty JSON array")
	}
	f, e := os.Open(filepath.Join(dir, "hosted-calls.jsonl"))
	if e != nil {
		t.Fatal(e)
	}
	defer f.Close()
	s := bufio.NewScanner(f)
	if !s.Scan() {
		t.Fatal("no call row")
	}
	v, e := hosted.Parse(s.Bytes(), true)
	if e != nil || hosted.Shape("HostedCall", v) != nil {
		t.Fatal("P2 call row invalid")
	}
	call := v.(map[string]any)
	if hosted.Str(call, "requested_model_id") != "google/gemma-4-31b-it" || hosted.Int(call, "requested_context_tokens") != 262144 ||
		hosted.Int(call, "requested_completion_tokens") != 4096 || hosted.Int(call, "input_tokens_upper_bound") != 258048 ||
		hosted.Str(call, "input_bound_method") != "provider_context_limit" || hosted.Str(call, "requested_provider_slug") != "deepinfra/fp8" {
		t.Fatalf("P2 call row %v", call)
	}
	// 3000 completion tokens exceed P1's 1024 cap but fit P2's 4096.
	if u := c.usage[0]; u["status"] != "success" || hosted.Int(u, "completion_tokens") != 3000 {
		t.Fatalf("P2 usage %v", u)
	}
}

func TestP2CompletionCapAndModelDrift(t *testing.T) {
	for name, tc := range map[string]struct {
		body   string
		status string
	}{
		"over-cap": {gemmaResponse("gen-p2-cap", 4097), "invalid_response"},
		"p1-model": {strings.Replace(gemmaResponse("gen-p2-drift", 10), "google/gemma-4-31b-it", "openai/gpt-oss-20b", 1), "invalid_response"},
	} {
		t.Run(name, func(t *testing.T) {
			rt := roundTrip(func(r *http.Request) (*http.Response, error) {
				return &http.Response{StatusCode: 200, Body: io.NopCloser(strings.NewReader(tc.body)), Header: http.Header{}}, nil
			})
			c, e := New(p2Invocation(t), "fictional-test-key", t.TempDir(), "00000000-0000-4000-8000-000000000001", nil, Options{Identity: gemmaIdentity, Transport: rt})
			if e != nil {
				t.Fatal(e)
			}
			defer c.Close()
			c.Complete(context.Background(), fixedCall(t))
			if c.usage[0]["status"] != tc.status {
				t.Fatalf("status %v", c.usage[0]["status"])
			}
		})
	}
}

// padded returns fixedCall with one extra tool whose description pads the
// wire request to exactly n bytes under client c.
func padded(t *testing.T, c *Client, n int) agent.Call {
	t.Helper()
	call := fixedCall(t)
	base := call.Tools[0]
	extra := base
	extra.Function.Name = "padding_tool"
	extra.Function.Description = "x"
	call.Tools = append(append([]agent.ModelTool{}, call.Tools...), extra)
	raw, e := c.payload(call)
	if e != nil && !errors.As(e, new(overflowError)) {
		t.Fatal(e)
	}
	if raw == nil {
		t.Fatal("base request already overflows")
	}
	call.Tools[len(call.Tools)-1].Function.Description = strings.Repeat("x", n-len(raw)+1)
	return call
}

func TestP2PreflightMillionByteCap(t *testing.T) {
	c, _ := client(t, p2Invocation(t), nil)
	for _, tc := range []struct {
		n        int
		overflow bool
	}{{440000, false}, {1000000, false}, {1000001, true}} {
		call := padded(t, c, tc.n)
		raw, e := c.payload(call)
		var overflow overflowError
		if got := errors.As(e, &overflow); got != tc.overflow {
			t.Fatalf("n=%d overflow=%v error=%v", tc.n, got, e)
		}
		if !tc.overflow && len(raw) != tc.n {
			t.Fatalf("padding produced %d bytes, want %d", len(raw), tc.n)
		}
	}
	// Through Complete, an oversized P2 request is a not-dispatched context overflow.
	dispatched := false
	c2, dir := client(t, p2Invocation(t), roundTrip(func(r *http.Request) (*http.Response, error) {
		dispatched = true
		return nil, errors.New("must not dispatch")
	}))
	_, e := c2.Complete(context.Background(), padded(t, c2, 1000001))
	var co interface{ ContextOverflow() bool }
	if !errors.As(e, &co) || !co.ContextOverflow() || dispatched {
		t.Fatalf("P2 oversize: error=%v dispatched=%v", e, dispatched)
	}
	if st, _ := os.Stat(filepath.Join(dir, "hosted-calls.jsonl")); st.Size() != 0 {
		t.Fatal("overflow journaled a call intent")
	}
	// The same 440 KB request overflows P1's byte bound.
	p1, _ := client(t, invocation(t), nil)
	if _, e := p1.payload(padded(t, c, 440000)); !errors.As(e, new(overflowError)) {
		t.Fatal("P1 must refuse a 440 KB request")
	}
}

func TestProfileMixRejected(t *testing.T) {
	for name, edit := range map[string]func(hosted.Object){
		"p2-model-p1-budgets": func(m hosted.Object) {
			setProfile(m, "google/gemma-4-31b-it", "deepinfra/fp8", 8192, 1024, 262144, 16384)
		},
		"p1-model-p2-budgets": func(m hosted.Object) {
			setProfile(m, "openai/gpt-oss-20b", "deepinfra/fp8", 262144, 4096, 262144, 16384)
		},
		"p1-model-p2-provider": func(m hosted.Object) { setProfile(m, "openai/gpt-oss-20b", "deepinfra/fp8", 8192, 1024, 262144, 16384) },
		"p2-other-provider": func(m hosted.Object) {
			setProfile(m, "google/gemma-4-31b-it", "amazon-bedrock/eu-west-1", 262144, 4096, 262144, 16384)
		},
		"p2-context-p1-completion": func(m hosted.Object) {
			setProfile(m, "google/gemma-4-31b-it", "deepinfra/fp8", 262144, 1024, 262144, 16384)
		},
		"p2-p1-model-timeout": func(m hosted.Object) {
			setProfile(m, "google/gemma-4-31b-it", "deepinfra/fp8", 262144, 4096, 262144, 16384)
			hosted.Obj(m, "config")["model_timeout_ms"] = int64(120000)
			hosted.Obj(hosted.Obj(m, "request"), "budgets")["model_timeout_ms"] = int64(120000)
		},
		"p2-small-provider-context": func(m hosted.Object) {
			setProfile(m, "google/gemma-4-31b-it", "deepinfra/fp8", 262144, 4096, 131072, 16384)
		},
		"p2-budget-p1-request": func(m hosted.Object) {
			setProfile(m, "google/gemma-4-31b-it", "deepinfra/fp8", 262144, 4096, 262144, 16384)
			b := hosted.Obj(hosted.Obj(m, "request"), "budgets")
			b["context_tokens"], b["output_tokens"] = int64(8192), int64(1024)
		},
		"request-budget-pair-mix": func(m hosted.Object) {
			b := hosted.Obj(hosted.Obj(m, "request"), "budgets")
			b["output_tokens"] = int64(4096)
		},
	} {
		t.Run(name, func(t *testing.T) {
			m := invocation(t)
			edit(m)
			if _, e := hosted.ValidateInvocation(rebind(t, m), time.Now()); e == nil {
				t.Fatal("profile mix accepted")
			}
		})
	}
	// Control: the unedited P1 invocation still passes through rebind.
	if _, e := hosted.ValidateInvocation(rebind(t, invocation(t)), time.Now()); e != nil {
		t.Fatal(e)
	}
}

func TestProfileCallRowMixRejected(t *testing.T) {
	b, e := os.ReadFile("../../contracts/hosted/v1/call.example.json")
	if e != nil {
		t.Fatal(e)
	}
	for name, edit := range map[string]func(hosted.Object){
		"p2-model-p1-tokens": func(c hosted.Object) {
			c["requested_model_id"], c["requested_provider_slug"] = "google/gemma-4-31b-it", "deepinfra/fp8"
		},
		"p2-without-context-limit-method": func(c hosted.Object) {
			c["requested_model_id"], c["requested_provider_slug"] = "google/gemma-4-31b-it", "deepinfra/fp8"
			c["requested_context_tokens"], c["requested_completion_tokens"], c["input_tokens_upper_bound"] = 262144, 4096, 258048
		},
		"p1-with-context-limit-method": func(c hosted.Object) {
			c["input_bound_method"] = "provider_context_limit"
		},
		"p1-bound-over-7168": func(c hosted.Object) { c["input_tokens_upper_bound"] = 7169 },
	} {
		t.Run(name, func(t *testing.T) {
			v, _ := hosted.Parse(b, true)
			if hosted.Shape("HostedCall", v) != nil {
				t.Fatal("example must validate")
			}
			edit(v.(map[string]any))
			if hosted.Shape("HostedCall", v) == nil {
				t.Fatal("call profile mix accepted")
			}
		})
	}
	v, _ := hosted.Parse(b, true)
	c := v.(map[string]any)
	c["requested_model_id"], c["requested_provider_slug"] = "google/gemma-4-31b-it", "deepinfra/fp8"
	c["requested_context_tokens"], c["requested_completion_tokens"], c["input_tokens_upper_bound"] = 262144, 4096, 258048
	c["input_bound_method"] = "provider_context_limit"
	if hosted.Shape("HostedCall", c) != nil {
		t.Fatal("P2 call row rejected")
	}
}
