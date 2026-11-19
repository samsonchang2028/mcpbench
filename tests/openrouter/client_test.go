package openrouter_test

import (
	"context"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"mcpbench/internal/agent"
	"mcpbench/internal/hosted"
	"mcpbench/internal/openrouter"
)

const fictionalKey = "FICTIONAL-MCPBENCH-TEST-KEY-DO-NOT-USE"
const fictionalCapability = "FICTIONAL-MCP-CAPABILITY-DO-NOT-USE"
const privateReasoning = "FICTIONAL-PRIVATE-REASONING-CONTINUITY-MARKER"
const goodResponse = `{"id":"fictional-generation-001","model":"openai/gpt-oss-20b","provider":"FICTIONAL DISPLAY ONLY","choices":[{"message":{"role":"assistant","content":"Created fictional draft."}}],"usage":{"prompt_tokens":100,"completion_tokens":10,"total_tokens":110,"cost":0.000000220,"completion_tokens_details":{"reasoning_tokens":2},"prompt_tokens_details":{"cached_tokens":3,"cache_write_tokens":4}}}`

type roundTrip func(*http.Request) (*http.Response, error)

func (f roundTrip) RoundTrip(r *http.Request) (*http.Response, error) { return f(r) }
func fixtureInvocation(t *testing.T) hosted.Object {
	t.Helper()
	raw, e := os.ReadFile("../../contracts/hosted/v1/invocation.example.json")
	if e != nil {
		t.Fatal(e)
	}
	v, e := hosted.Parse(raw, true)
	if e != nil {
		t.Fatal(e)
	}
	return v.(map[string]any)
}
func identity(_ context.Context, generation string) (openrouter.Identity, error) {
	return openrouter.Identity{GenerationID: generation, ModelID: "openai/gpt-oss-20b", ProviderSlug: "fictional-provider/offline-only", EvidenceHash: strings.Repeat("7", 64)}, nil
}
func makeClient(t *testing.T, transport http.RoundTripper, proof openrouter.IdentityCollector) (*openrouter.Client, string) {
	t.Helper()
	output := t.TempDir()
	invocation := fixtureInvocation(t)
	now, e := time.Parse(time.RFC3339, hosted.Str(hosted.Obj(invocation, "admission"), "admitted_at"))
	if e != nil {
		t.Fatal(e)
	}
	c, e := openrouter.New(invocation, fictionalKey, output, "00000000-0000-4000-8000-000000000002", []string{fictionalCapability}, openrouter.Options{Transport: transport, Identity: proof, Now: func() time.Time { return now }})
	if e != nil {
		t.Fatal(e)
	}
	t.Cleanup(func() { c.Close() })
	return c, output
}
func basicCall() agent.Call {
	return agent.Call{Messages: []agent.Message{{Role: "user", Content: "Create a fictional draft."}}, Tools: []agent.ModelTool{}, CallID: "model-001"}
}
func response(status int, body string) *http.Response {
	return &http.Response{StatusCode: status, Header: make(http.Header), Body: io.NopCloser(strings.NewReader(body))}
}
func resultUsage(t *testing.T, c *openrouter.Client) (hosted.Object, []any) {
	t.Helper()
	raw, e := json.Marshal(c.Result(agent.AgentResult{}))
	if e != nil {
		t.Fatal(e)
	}
	v, e := hosted.Parse(raw, false)
	if e != nil {
		t.Fatal(e)
	}
	m := v.(map[string]any)
	return m, m["usage"].([]any)
}

func TestIndependentFixedRequestAndDurableBeforeDispatch(t *testing.T) {
	var output string
	calls := 0
	transport := roundTrip(func(r *http.Request) (*http.Response, error) {
		calls++
		if r.URL.String() != openrouter.Endpoint || r.Method != "POST" {
			t.Fatal("wrong fixed route")
		}
		if r.Header.Get("Authorization") != "Bearer "+fictionalKey {
			t.Fatal("wrong credential boundary")
		}
		raw, e := io.ReadAll(r.Body)
		if e != nil {
			t.Fatal(e)
		}
		if strings.Contains(string(raw), fictionalKey) || strings.Contains(string(raw), fictionalCapability) {
			t.Fatal("secret in payload")
		}
		var payload map[string]any
		if json.Unmarshal(raw, &payload) != nil {
			t.Fatal("invalid request JSON")
		}
		if payload["model"] != "openai/gpt-oss-20b" || payload["max_tokens"] != float64(1024) || payload["stream"] != false || payload["temperature"] != float64(0) {
			t.Fatal("missing frozen model settings")
		}
		policy := payload["provider"].(map[string]any)
		if policy["allow_fallbacks"] != false || policy["require_parameters"] != true || policy["zdr"] != true || policy["data_collection"] != "deny" {
			t.Fatal("unsafe provider policy")
		}
		if policy["only"].([]any)[0] != "fictional-provider/offline-only" {
			t.Fatal("wrong route allowlist")
		}
		if payload["reasoning"].(map[string]any)["effort"] != "low" {
			t.Fatal("wrong reasoning effort")
		}
		for _, name := range []string{"hosted-calls.jsonl", "hosted-events.jsonl"} {
			b, e := os.ReadFile(filepath.Join(output, name))
			if e != nil || len(b) == 0 {
				t.Fatal("no pre-HTTP durable journal", e)
			}
		}
		phases, e := os.ReadFile(filepath.Join(output, "hosted-events.jsonl"))
		if e != nil || !strings.Contains(string(phases), `"phase":"dispatched"`) {
			t.Fatal("HTTP before dispatch journal")
		}
		return response(200, goodResponse), nil
	})
	c, dir := makeClient(t, transport, identity)
	output = dir
	if _, e := c.Complete(context.Background(), basicCall()); e != nil {
		t.Fatal(e)
	}
	result, usage := resultUsage(t, c)
	if result["comparison_valid"] != true || len(usage) != 1 || calls != 1 {
		t.Fatal("valid response lost")
	}
	u := usage[0].(map[string]any)
	if hosted.Int(u, "cost_nano_usd") != 220 || hosted.Int(u, "total_tokens") != 110 {
		t.Fatal("wrong exact accounting")
	}
}

func TestIndependentMalformedUsageIdentityAndFailuresStop(t *testing.T) {
	tests := []struct {
		name, body, status string
		httpStatus         int
		proof              openrouter.IdentityCollector
	}{
		{"malformed", `{"usage":`, "invalid_response", 200, identity},
		{"duplicate-json", strings.Replace(goodResponse, `"total_tokens":110`, `"total_tokens":110,"total_tokens":110`, 1), "invalid_response", 200, identity},
		{"missing-usage", `{"id":"fictional-generation-001","model":"openai/gpt-oss-20b","choices":[]}`, "unknown", 200, identity},
		{"missing-tokens", strings.Replace(goodResponse, `"prompt_tokens":100,`, "", 1), "invalid_response", 200, identity},
		{"invalid-tokens", strings.Replace(goodResponse, `"total_tokens":110`, `"total_tokens":999`, 1), "invalid_response", 200, identity},
		{"unproven-identity", goodResponse, "failure", 200, nil},
		{"model-drift", strings.Replace(goodResponse, "openai/gpt-oss-20b", "openai/gpt-oss-120b", 1), "invalid_response", 200, identity},
		{"provider-drift", goodResponse, "invalid_response", 200, func(ctx context.Context, g string) (openrouter.Identity, error) {
			v, _ := identity(ctx, g)
			v.ProviderSlug = "fictional-other/endpoint"
			return v, nil
		}},
		{"permanent", goodResponse, "failure", 403, identity},
	}
	for _, test := range tests {
		t.Run(test.name, func(t *testing.T) {
			sends := 0
			c, _ := makeClient(t, roundTrip(func(*http.Request) (*http.Response, error) { sends++; return response(test.httpStatus, test.body), nil }), test.proof)
			if _, e := c.Complete(context.Background(), basicCall()); e == nil {
				t.Fatal("invalid response accepted")
			}
			retry := basicCall()
			retry.CallID = "model-002"
			retry.Retry = true
			if _, e := c.Complete(context.Background(), retry); e == nil {
				t.Fatal("terminal failure retried")
			}
			result, usage := resultUsage(t, c)
			if sends != 1 || len(usage) != 1 || result["comparison_valid"] != false {
				t.Fatal("terminal evidence wrong")
			}
			u := usage[0].(map[string]any)
			if u["status"] != test.status {
				t.Fatalf("wrong typed failure %v", u["status"])
			}
			if test.name != "duplicate-json" && strings.Contains(test.body, `"cost":0.000000220`) && hosted.Int(u, "cost_nano_usd") != 220 {
				t.Fatal("known charged cost lost")
			}
		})
	}
}

func TestIndependentLostReplyNeverRetries(t *testing.T) {
	sends := 0
	c, _ := makeClient(t, roundTrip(func(*http.Request) (*http.Response, error) {
		sends++
		return nil, errors.New("fictional lost response " + fictionalKey)
	}), identity)
	if _, e := c.Complete(context.Background(), basicCall()); e == nil || strings.Contains(e.Error(), fictionalKey) {
		t.Fatal("lost reply not safely failed")
	}
	retry := basicCall()
	retry.Retry = true
	if _, e := c.Complete(context.Background(), retry); e == nil {
		t.Fatal("unknown charged retry")
	}
	_, usage := resultUsage(t, c)
	u := usage[0].(map[string]any)
	if sends != 1 || u["status"] != "unknown" || u["cost_nano_usd"] != nil {
		t.Fatal("unknown charge fabricated")
	}
}

func TestIndependentChargedRetryUsesSameBytesAndNewIdentity(t *testing.T) {
	bodies := []string{}
	c, _ := makeClient(t, roundTrip(func(r *http.Request) (*http.Response, error) {
		b, _ := io.ReadAll(r.Body)
		bodies = append(bodies, string(b))
		status := 200
		if len(bodies) == 1 {
			status = 429
		}
		body := strings.Replace(goodResponse, "fictional-generation-001", string(rune('A'+len(bodies)))+"-fictional-generation", 1)
		return response(status, body), nil
	}), identity)
	_, e := c.Complete(context.Background(), basicCall())
	var charged agent.ChargedTransient
	if !errors.As(e, &charged) || !charged.ChargedTransient() {
		t.Fatal("known charged retry classification missing")
	}
	retry := basicCall()
	retry.CallID = "model-002"
	retry.Retry = true
	if _, e = c.Complete(context.Background(), retry); e != nil {
		t.Fatal(e)
	}
	result, usage := resultUsage(t, c)
	if len(bodies) != 2 || bodies[0] != bodies[1] || len(usage) != 2 || result["comparison_valid"] != true {
		t.Fatal("retry payload/accounting mismatch")
	}
	first, second := usage[0].(map[string]any), usage[1].(map[string]any)
	if first["request_id"] == second["request_id"] || hosted.Int(first, "cost_nano_usd")+hosted.Int(second, "cost_nano_usd") != 440 {
		t.Fatal("retry identity or cost lost")
	}
}

func TestIndependentPrivateReasoningContinuityAndNoArtifactLeak(t *testing.T) {
	requests := []string{}
	first := strings.Replace(goodResponse, `"content":"Created fictional draft."`, `"content":"Using tools.","reasoning":"`+privateReasoning+`","reasoning_details":[{"type":"reasoning.text","text":"`+privateReasoning+`"}]`, 1)
	c, output := makeClient(t, roundTrip(func(r *http.Request) (*http.Response, error) {
		b, _ := io.ReadAll(r.Body)
		requests = append(requests, string(b))
		body := goodResponse
		if len(requests) == 1 {
			body = first
		}
		body = strings.Replace(body, "fictional-generation-001", "fictional-private-generation-"+string(rune('a'+len(requests))), 1)
		return response(200, body), nil
	}), identity)
	call := basicCall()
	reply, e := c.Complete(context.Background(), call)
	if e != nil {
		t.Fatal(e)
	}
	call.Messages = append(call.Messages, reply.Message, agent.Message{Role: "tool", Content: "fictional server data", ToolCallID: "fictional-call-001"})
	call.CallID = "model-002"
	if _, e = c.Complete(context.Background(), call); e != nil {
		t.Fatal(e)
	}
	if len(requests) != 2 || !strings.Contains(requests[1], privateReasoning) || !strings.Contains(requests[1], `"reasoning_details"`) {
		t.Fatal("private reasoning was discarded")
	}
	for _, name := range []string{"hosted-events.jsonl", "hosted-calls.jsonl"} {
		b, _ := os.ReadFile(filepath.Join(output, name))
		if strings.Contains(string(b), privateReasoning) {
			t.Fatal("private reasoning leaked to artifact")
		}
	}
	b, _ := json.Marshal(c.Result(agent.AgentResult{}))
	if strings.Contains(string(b), privateReasoning) {
		t.Fatal("reasoning in result")
	}
}

func TestIndependentInputAndRequestCaps(t *testing.T) {
	sends := 0
	c, _ := makeClient(t, roundTrip(func(*http.Request) (*http.Response, error) {
		sends++
		return response(200, strings.Replace(goodResponse, "fictional-generation-001", "fictional-cap-generation-"+string(rune('a'+sends)), 1)), nil
	}), identity)
	huge := basicCall()
	huge.Messages[0].Content = strings.Repeat("x", 7169)
	if _, e := c.Complete(context.Background(), huge); e == nil || sends != 0 {
		t.Fatal("oversized input dispatched")
	}
	for i := 0; i < 8; i++ {
		call := basicCall()
		call.CallID = string(rune('a' + i))
		if _, e := c.Complete(context.Background(), call); e != nil {
			t.Fatal(e)
		}
	}
	if _, e := c.Complete(context.Background(), basicCall()); e == nil || sends != 8 {
		t.Fatal("model request cap exceeded")
	}
}

func TestIndependentJournalFailureStopsBeforeHTTP(t *testing.T) {
	sends := 0
	c, _ := makeClient(t, roundTrip(func(*http.Request) (*http.Response, error) { sends++; return response(200, goodResponse), nil }), identity)
	if e := c.Close(); e != nil {
		t.Fatal(e)
	}
	if _, e := c.Complete(context.Background(), basicCall()); e == nil {
		t.Fatal("closed durable journal accepted")
	}
	if sends != 0 {
		t.Fatal("HTTP sent after journal failure")
	}
}

func TestIndependentInvalidTokenSecretsRedactedBeforeEvidence(t *testing.T) {
	body := strings.Replace(goodResponse, `"total_tokens":110`, `"total_tokens":"`+fictionalKey+` `+fictionalCapability+`"`, 1)
	c, output := makeClient(t, roundTrip(func(*http.Request) (*http.Response, error) { return response(200, body), nil }), identity)
	_, err := c.Complete(context.Background(), basicCall())
	if err == nil {
		t.Fatal("invalid secret-bearing token accepted")
	}
	result, usage := resultUsage(t, c)
	raw, _ := json.Marshal(result)
	if strings.Contains(string(raw), fictionalKey) || strings.Contains(string(raw), fictionalCapability) || strings.Contains(err.Error(), fictionalKey) {
		t.Fatal("secret escaped in error/result")
	}
	u := usage[0].(map[string]any)
	if u["status"] != "invalid_response" || hosted.Int(u, "cost_nano_usd") != 220 {
		t.Fatal("invalid known charged outcome lost")
	}
	facts := hosted.Obj(u, "invalid_response")
	if facts["sanitized_response_hash"] == hosted.Hash([]byte(body)) {
		t.Fatal("hashed secret-bearing raw body before redaction")
	}
	for _, name := range []string{"hosted-events.jsonl", "hosted-calls.jsonl"} {
		b, _ := os.ReadFile(filepath.Join(output, name))
		if strings.Contains(string(b), fictionalKey) || strings.Contains(string(b), fictionalCapability) {
			t.Fatal("secret escaped in durable journal")
		}
	}
}

func TestIndependentRepeatedGenerationIsTerminal(t *testing.T) {
	sends := 0
	c, _ := makeClient(t, roundTrip(func(*http.Request) (*http.Response, error) { sends++; return response(200, goodResponse), nil }), identity)
	if _, e := c.Complete(context.Background(), basicCall()); e != nil {
		t.Fatal(e)
	}
	next := basicCall()
	next.CallID = "model-002"
	if _, e := c.Complete(context.Background(), next); e == nil {
		t.Fatal("generation replay accepted")
	}
	if _, e := c.Complete(context.Background(), next); e == nil || sends != 2 {
		t.Fatal("generation replay did not stop later calls")
	}
	result, _ := resultUsage(t, c)
	if result["comparison_valid"] != false {
		t.Fatal("generation replay eligible")
	}
}
