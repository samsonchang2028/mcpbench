package openrouter

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"mcpbench/internal/agent"
	"mcpbench/internal/hosted"
	"mcpbench/internal/ollama"
	"mcpbench/observability"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

type roundTrip func(*http.Request) (*http.Response, error)

func (f roundTrip) RoundTrip(r *http.Request) (*http.Response, error) { return f(r) }
func invocation(t *testing.T) hosted.Object {
	t.Helper()
	return invocationFrom(t, "../../contracts/hosted/v1/invocation.example.json")
}
func invocationFrom(t *testing.T, path string) hosted.Object {
	t.Helper()
	b, e := os.ReadFile(path)
	if e != nil {
		t.Fatal(e)
	}
	v, e := hosted.Parse(b, true)
	if e != nil {
		t.Fatal(e)
	}
	m := v.(map[string]any)
	a := hosted.Obj(m, "admission")
	now := time.Now().UTC().Truncate(time.Second)
	a["admitted_at"] = now.Format(time.RFC3339)
	for _, k := range []string{"endpoint_checked_at", "privacy_checked_at", "compatibility_checked_at", "key_checked_at"} {
		a[k] = now.Format(time.RFC3339)
	}
	for _, row := range []hosted.Object{hosted.Obj(m, "request"), hosted.Obj(m, "reserved_grant")} {
		row["admission_hash"] = hosted.CanonicalHash(a)
	}
	// This is a newly generated fictional reservation, not a repaired recorded
	// invocation. Rebuild its hash from the same reserved snapshot as its grant.
	bundleBytes, e := os.ReadFile("../../contracts/hosted/v1/bundle.example.json")
	if e != nil {
		t.Fatal(e)
	}
	bundle, e := hosted.Parse(bundleBytes, true)
	if e != nil {
		t.Fatal(e)
	}
	reserved := hosted.Obj(bundle.(map[string]any), "ledger_reserved")
	reserved["grants"].([]any)[len(reserved["grants"].([]any))-1] = m["reserved_grant"]
	m["reserved_ledger_hash"] = hosted.CanonicalHash(reserved)
	raw, _ := hosted.Canonical(m)
	if _, e = hosted.ValidateInvocation(raw, time.Now()); e != nil {
		t.Fatal(e)
	}
	return m
}
func identity(ctx context.Context, g string) (Identity, error) {
	return Identity{GenerationID: g, ModelID: "openai/gpt-oss-20b", ProviderSlug: "fictional-provider/offline-only", EvidenceHash: strings.Repeat("7", 64)}, nil
}
func response(g string, message any) string {
	b, _ := json.Marshal(message)
	return fmt.Sprintf(`{"id":%q,"model":"openai/gpt-oss-20b","choices":[{"message":%s}],"usage":{"cost":2.2e-7,"prompt_tokens":100,"completion_tokens":10,"total_tokens":110,"completion_tokens_details":{"reasoning_tokens":0},"prompt_tokens_details":{"cached_tokens":0,"cache_write_tokens":0}}}`, g, b)
}

type workflowTools struct {
	catalog []agent.Tool
	results []agent.ToolResult
	count   int
}

func (f *workflowTools) List(context.Context) ([]agent.Tool, error) { return f.catalog, nil }
func (f *workflowTools) Call(_ context.Context, name string, args json.RawMessage) (agent.ToolResult, error) {
	r := f.results[f.count]
	f.count++
	if r.ToolID != name {
		return agent.ToolResult{}, errors.New("wrong tool")
	}
	return r, nil
}
func TestHostedWorkflowArtifacts(t *testing.T) {
	inv := invocation(t)
	a := agent.AuthInput{SchemaVersion: 1, RunID: hosted.Str(hosted.Obj(inv, "request"), "run_id"), AttemptID: hosted.Str(hosted.Obj(inv, "request"), "attempt_id"), Mode: "agent", Capability: strings.Repeat("a", 64), IdempotencyKey: "idem-test-one"}
	dir := t.TempDir()
	raw, e := os.ReadFile("../agent/testdata/full-context-history.json")
	if e != nil {
		t.Fatal(e)
	}
	var history ollama.Request
	if json.Unmarshal(raw, &history) != nil {
		t.Fatal("history")
	}
	tools := &workflowTools{}
	for _, tool := range history.Tools {
		tools.catalog = append(tools.catalog, agent.Tool{Name: tool.Function.Name, Description: tool.Function.Description, InputSchema: tool.Function.Parameters})
	}
	messages := []any{}
	for i := 2; i < len(history.Messages); i += 2 {
		msg := history.Messages[i]
		calls := []any{}
		for _, tc := range msg.ToolCalls {
			calls = append(calls, hosted.Object{"id": fmt.Sprintf("upstream-%d", i), "type": "function", "function": hosted.Object{"name": tc.Function.Name, "arguments": string(tc.Function.Arguments)}})
		}
		messages = append(messages, hosted.Object{"role": "assistant", "content": "", "reasoning": "PRIVATE-REASONING", "reasoning_details": []any{hosted.Object{"type": "reasoning.text", "text": "PRIVATE-DETAIL"}}, "tool_calls": calls})
		var tr agent.ToolResult
		if json.Unmarshal([]byte(history.Messages[i+1].Content), &tr) != nil {
			t.Fatal("result")
		}
		tools.results = append(tools.results, tr)
	}
	messages = append(messages, hosted.Object{"role": "assistant", "content": "Created the draft."})
	w, e := observability.New(filepath.Join(dir, "events.jsonl"), observability.Context{RunID: a.RunID, AttemptID: a.AttemptID, Source: "agent"}, observability.Options{Validate: agent.ValidateEvent, Secrets: []string{a.Capability, a.IdempotencyKey, "fictional-test-key"}})
	if e != nil {
		t.Fatal(e)
	}
	defer w.Close()
	n := 0
	c, e := New(inv, "fictional-test-key", dir, w.StreamID(), []string{a.Capability, a.IdempotencyKey}, Options{Identity: identity, Transport: roundTrip(func(r *http.Request) (*http.Response, error) {
		if r.URL.String() != Endpoint || r.Header.Get("Authorization") != "Bearer fictional-test-key" {
			t.Fatal("fixed transport")
		}
		b, _ := io.ReadAll(r.Body)
		if n > 0 && !strings.Contains(string(b), "PRIVATE-REASONING") {
			t.Fatal("reasoning lost")
		}
		for _, file := range []string{"hosted-calls.jsonl", "hosted-events.jsonl"} {
			st, e := os.Stat(filepath.Join(dir, file))
			if e != nil || st.Size() == 0 {
				t.Fatal("network preceded durable intent")
			}
		}
		msg := messages[n]
		n++
		return &http.Response{StatusCode: 200, Body: io.NopCloser(strings.NewReader(response(fmt.Sprintf("generation-%d", n), msg))), Header: http.Header{}}, nil
	})})
	if e != nil {
		t.Fatal(e)
	}
	defer c.Close()
	result, e := (agent.HostedRunner{Caller: c, Tools: tools, Events: w}).RunHosted(context.Background(), inv, a)
	if e != nil || result.Status != "completed" || result.Counts != (agent.Counts{ModelCalls: 4, ToolCalls: 3}) || result.FinalAnswer.InvoiceID == nil {
		t.Fatalf("result %+v %v usage %+v", result, e, c.usage)
	}
	w.Close()
	if e = agent.WriteResult(dir, result); e != nil {
		t.Fatal(e)
	}
	hr := c.Result(result)
	if hr["comparison_valid"] != true {
		t.Fatalf("ineligible: %+v", hr)
	}
	if e = hosted.Shape("HostedResult", hr); e != nil {
		t.Fatal("result shape", e)
	}
	agent.WriteNamedResult(dir, "hosted-result.json", hr)
	for _, name := range []string{"events.jsonl", "hosted-events.jsonl", "hosted-calls.jsonl", "hosted-result.json", "result.json"} {
		b, e := os.ReadFile(filepath.Join(dir, name))
		if e != nil {
			t.Fatal(e)
		}
		for _, secret := range []string{"fictional-test-key", a.Capability, a.IdempotencyKey, "PRIVATE-REASONING", "PRIVATE-DETAIL"} {
			if strings.Contains(string(b), secret) {
				t.Fatal("private content in", name)
			}
		}
		if name == "events.jsonl" && strings.Contains(string(b), `"model.`) {
			t.Fatal("local telemetry")
		}
	}
	py := os.Getenv("MCPBENCH_TEST_PYTHON")
	if py == "" {
		t.Fatal("pinned Python required")
	}
	b, _ := hosted.Canonical(hosted.Object{"result": hr, "calls": c.callRows, "trace": hosted.Object{"schema_version": 1, "records": c.records}, "invocation": inv})
	cmd := exec.Command(py, "-c", `import json,sys; from contracts.hosted_validate import validate; v=json.load(sys.stdin); validate('HostedResult',v['result']); validate('HostedInvocation',v['invocation']); validate('HostedTrace',v['trace']); [validate('HostedCall',c) for c in v['calls']]`)
	cmd.Dir = "../.."
	cmd.Stdin = strings.NewReader(string(b))
	if out, e := cmd.CombinedOutput(); e != nil {
		t.Fatalf("Python parity %v %s", e, out)
	}
	if path := os.Getenv("MCPBENCH_HOSTED_SAMPLE_DIR"); path != "" {
		if e = os.Mkdir(path, 0700); e != nil {
			t.Fatal(e)
		}
		for _, name := range []string{"events.jsonl", "hosted-events.jsonl", "hosted-calls.jsonl", "hosted-result.json", "result.json"} {
			b, _ := os.ReadFile(filepath.Join(dir, name))
			if e = os.WriteFile(filepath.Join(path, name), b, 0600); e != nil {
				t.Fatal(e)
			}
		}
		os.WriteFile(filepath.Join(path, "invocation.json"), mustCanonical(inv), 0600)
	}
}
func mustCanonical(v any) []byte { b, _ := hosted.Canonical(v); return b }
func TestFailuresStopAndPreserveCharge(t *testing.T) {
	for _, name := range []string{"lost", "missing-cost", "missing-identity", "malformed", "invalid-tokens", "route-drift", "429"} {
		t.Run(name, func(t *testing.T) {
			inv := invocation(t)
			n := 0
			collector := IdentityCollector(identity)
			if name == "missing-identity" {
				collector = nil
			}
			if name == "route-drift" {
				collector = func(ctx context.Context, g string) (Identity, error) {
					v, _ := identity(ctx, g)
					v.ProviderSlug = "different/provider"
					return v, nil
				}
			}
			c, e := New(inv, "fictional-test-key", t.TempDir(), "00000000-0000-4000-8000-000000000002", nil, Options{Identity: collector, Transport: roundTrip(func(r *http.Request) (*http.Response, error) {
				n++
				if name == "lost" {
					return nil, errors.New("fictional-test-key")
				}
				b := response("g-1", hosted.Object{"role": "assistant", "content": "ok"})
				status := 200
				switch name {
				case "missing-cost":
					b = strings.Replace(b, `"cost":2.2e-7,`, "", 1)
				case "malformed":
					b = `{"secret":"fictional-test-key","a":1,"a":2}`
				case "invalid-tokens":
					b = strings.Replace(b, `"total_tokens":110`, `"total_tokens":-1`, 1)
				case "429":
					status = 429
				}
				return &http.Response{StatusCode: status, Body: io.NopCloser(strings.NewReader(b)), Header: http.Header{}}, nil
			})})
			if e != nil {
				t.Fatal(e)
			}
			defer c.Close()
			call := agent.Call{CallID: "model-1", Messages: []agent.Message{{Role: "user", Content: "synthetic"}}, Tools: []agent.ModelTool{}}
			_, e = c.Complete(context.Background(), call)
			if e == nil {
				t.Fatal("failure accepted")
			}
			if name == "429" {
				var charged agent.ChargedTransient
				if !errors.As(e, &charged) {
					t.Fatal("charged retry missing")
				}
				call.CallID = "model-2"
				call.Retry = true
				_, _ = c.Complete(context.Background(), call)
				if n != 2 {
					t.Fatal("retry not sent")
				}
			} else {
				_, _ = c.Complete(context.Background(), call)
				if n != 1 {
					t.Fatal("continued after stop")
				}
			}
			for _, u := range c.usage {
				if e = hosted.Shape("HostedUsage", u); e != nil {
					t.Fatalf("shape %+v", u)
				}
			}
			if name == "route-drift" && c.usage[0]["provider_slug"] != "different/provider" {
				t.Fatal("drift erased")
			}
			if name == "invalid-tokens" && c.usage[0]["cost_nano_usd"] != int64(220) {
				t.Fatal("charge erased")
			}
		})
	}
}

func TestJournalFailurePreventsNetwork(t *testing.T) {
	inv := invocation(t)
	n := 0
	c, e := New(inv, "fictional-test-key", t.TempDir(), "00000000-0000-4000-8000-000000000002", nil, Options{Transport: roundTrip(func(*http.Request) (*http.Response, error) { n++; return nil, errors.New("unexpected") })})
	if e != nil {
		t.Fatal(e)
	}
	defer c.Close()
	c.trace.Close()
	_, e = c.Complete(context.Background(), agent.Call{CallID: "model-1", Messages: []agent.Message{{Role: "user", Content: "synthetic"}}})
	if e == nil || n != 0 || !c.broken || !c.stopped {
		t.Fatal("journal failure did not stop dispatch")
	}
	// The durable intent has no outcome; no later request may occur.
	if _, e = c.Complete(context.Background(), agent.Call{CallID: "model-2", Messages: []agent.Message{{Role: "user", Content: "synthetic"}}}); e == nil || n != 0 {
		t.Fatal("request after journal failure")
	}
	if c.Result(agent.AgentResult{})["comparison_valid"] != false {
		t.Fatal("broken journal accepted for comparison")
	}
}

func TestNoModelRequestIsNotComparisonValid(t *testing.T) {
	c, e := New(invocation(t), "fictional-test-key", t.TempDir(), "00000000-0000-4000-8000-000000000002", nil, Options{})
	if e != nil {
		t.Fatal(e)
	}
	defer c.Close()
	if c.Result(agent.AgentResult{})["comparison_valid"] != false {
		t.Fatal("zero usage rows accepted for comparison")
	}
}

func TestOversizeInputIsContextOverflow(t *testing.T) {
	n := 0
	c, e := New(invocation(t), "fictional-test-key", t.TempDir(), "00000000-0000-4000-8000-000000000002", nil, Options{Transport: roundTrip(func(*http.Request) (*http.Response, error) { n++; return nil, errors.New("unexpected") })})
	if e != nil {
		t.Fatal(e)
	}
	defer c.Close()
	_, e = c.Complete(context.Background(), agent.Call{CallID: "model-1", Messages: []agent.Message{{Role: "user", Content: strings.Repeat("x", 7168)}}})
	var overflow agent.ContextOverflow
	var refused agent.NotDispatched
	if !errors.As(e, &overflow) || !overflow.ContextOverflow() || !errors.As(e, &refused) || !refused.NotDispatched() || n != 0 || len(c.callRows) != 0 {
		t.Fatal("oversize input not a pre-dispatch context_overflow")
	}
}

func TestHostedRunnerPreflightDispatchAccounting(t *testing.T) {
	sampleRoot := os.Getenv("MCPBENCH_HOSTED_PREFLIGHT_SAMPLE_DIR")
	if sampleRoot != "" {
		if e := os.Mkdir(sampleRoot, 0700); e != nil {
			t.Fatal(e)
		}
	}
	for _, name := range []string{"initial-preflight", "later-preflight", "lost-reply"} {
		t.Run(name, func(t *testing.T) {
			inv := invocation(t)
			if name == "initial-preflight" {
				hosted.Obj(inv, "request")["prompt"] = strings.Repeat("p", 7168)
			}
			a := agent.AuthInput{SchemaVersion: 1, RunID: hosted.Str(hosted.Obj(inv, "request"), "run_id"), AttemptID: hosted.Str(hosted.Obj(inv, "request"), "attempt_id"), Mode: "agent", Capability: strings.Repeat("a", 64), IdempotencyKey: "idem-test-one"}
			raw, e := os.ReadFile("../agent/testdata/full-context-history.json")
			if e != nil {
				t.Fatal(e)
			}
			var history ollama.Request
			if e = json.Unmarshal(raw, &history); e != nil {
				t.Fatal(e)
			}
			tools := &workflowTools{}
			for _, tool := range history.Tools {
				tools.catalog = append(tools.catalog, agent.Tool{Name: tool.Function.Name, Description: tool.Function.Description, InputSchema: tool.Function.Parameters})
			}
			var toolResult agent.ToolResult
			if e = json.Unmarshal([]byte(history.Messages[3].Content), &toolResult); e != nil {
				t.Fatal(e)
			}
			tools.results = []agent.ToolResult{toolResult}
			dir := t.TempDir()
			w, e := observability.New(filepath.Join(dir, "events.jsonl"), observability.Context{RunID: a.RunID, AttemptID: a.AttemptID, Source: "agent"}, observability.Options{Validate: agent.ValidateEvent, Secrets: []string{a.Capability, a.IdempotencyKey, "fictional-test-key"}})
			if e != nil {
				t.Fatal(e)
			}
			defer w.Close()
			sends := 0
			c, e := New(inv, "fictional-test-key", dir, w.StreamID(), []string{a.Capability, a.IdempotencyKey}, Options{Identity: identity, Transport: roundTrip(func(*http.Request) (*http.Response, error) {
				sends++
				if name == "lost-reply" {
					return nil, errors.New("fictional lost reply")
				}
				if name != "later-preflight" || sends != 1 {
					t.Fatal("preflight refusal dispatched HTTP")
				}
				tc := history.Messages[2].ToolCalls[0]
				message := hosted.Object{"role": "assistant", "content": "", "reasoning": strings.Repeat("r", 7168), "tool_calls": []any{hosted.Object{"id": "preflight-tool", "type": "function", "function": hosted.Object{"name": tc.Function.Name, "arguments": string(tc.Function.Arguments)}}}}
				return &http.Response{StatusCode: 200, Header: http.Header{}, Body: io.NopCloser(strings.NewReader(response("known-preflight-generation", message)))}, nil
			})})
			if e != nil {
				t.Fatal(e)
			}
			defer c.Close()
			result, e := (agent.HostedRunner{Caller: c, Tools: tools, Events: w}).RunHosted(context.Background(), inv, a)
			wantCalls, wantTools := 0, 0
			if name != "initial-preflight" {
				wantCalls = 1
			}
			if name == "later-preflight" {
				wantTools = 1
			}
			if e != nil || result.Status != "failed" || result.Counts != (agent.Counts{ModelCalls: wantCalls, ToolCalls: wantTools}) || sends != wantCalls || len(c.usage) != wantCalls || len(c.callRows) != wantCalls || len(c.records) != 3*wantCalls {
				t.Fatalf("dispatch accounting result=%+v err=%v sends=%d usage=%d calls=%d trace=%d", result, e, sends, len(c.usage), len(c.callRows), len(c.records))
			}
			if name == "later-preflight" && c.usage[0]["cost_nano_usd"] != int64(220) {
				t.Fatal("known prior charge lost")
			}
			hr := c.Result(result)
			if name == "lost-reply" && (c.usage[0]["cost_nano_usd"] != nil || c.usage[0]["status"] != "unknown" || hr["comparison_valid"] != false) {
				t.Fatal("dispatched lost reply was treated as free")
			}
			if e = hosted.Shape("HostedResult", hr); e != nil {
				t.Fatal(e)
			}
			if e = w.Close(); e != nil {
				t.Fatal(e)
			}
			if e = agent.WriteResult(dir, result); e != nil {
				t.Fatal(e)
			}
			if e = agent.WriteNamedResult(dir, "hosted-result.json", hr); e != nil {
				t.Fatal(e)
			}
			if e = c.Close(); e != nil {
				t.Fatal(e)
			}
			if sampleRoot != "" {
				path := filepath.Join(sampleRoot, name)
				if e = os.Mkdir(path, 0700); e != nil {
					t.Fatal(e)
				}
				for _, file := range []string{"events.jsonl", "hosted-events.jsonl", "hosted-calls.jsonl", "hosted-result.json", "result.json"} {
					b, err := os.ReadFile(filepath.Join(dir, file))
					if err != nil {
						t.Fatal(err)
					}
					if e = os.WriteFile(filepath.Join(path, file), b, 0600); e != nil {
						t.Fatal(e)
					}
				}
				if e = os.WriteFile(filepath.Join(path, "invocation.json"), mustCanonical(inv), 0600); e != nil {
					t.Fatal(e)
				}
			}
		})
	}
}

func TestUnrecoveredChargedFailureIsIneligible(t *testing.T) {
	c, e := New(invocation(t), "fictional-test-key", t.TempDir(), "00000000-0000-4000-8000-000000000002", nil, Options{Identity: identity, Transport: roundTrip(func(*http.Request) (*http.Response, error) {
		return &http.Response{StatusCode: 429, Header: http.Header{}, Body: io.NopCloser(strings.NewReader(response("charged-generation", hosted.Object{"role": "assistant", "content": ""})))}, nil
	})})
	if e != nil {
		t.Fatal(e)
	}
	defer c.Close()
	_, e = c.Complete(context.Background(), agent.Call{CallID: "model-1", Messages: []agent.Message{{Role: "user", Content: "synthetic"}}})
	var charged agent.ChargedTransient
	if !errors.As(e, &charged) || c.Result(agent.AgentResult{})["comparison_valid"] != false || c.usage[0]["cost_nano_usd"] != int64(220) {
		t.Fatal("unrecovered failure eligible or charge lost")
	}
}

func TestNumericSecretRedactedFromInvalidTokenEvidence(t *testing.T) {
	const secret = "123456789012345678901234567890"
	body := strings.Replace(response("numeric-generation", hosted.Object{"role": "assistant", "content": ""}), `"total_tokens":110`, `"total_tokens":`+secret, 1)
	c, e := New(invocation(t), "fictional-test-key", t.TempDir(), "00000000-0000-4000-8000-000000000002", []string{secret}, Options{Identity: identity, Transport: roundTrip(func(*http.Request) (*http.Response, error) {
		return &http.Response{StatusCode: 200, Header: http.Header{}, Body: io.NopCloser(strings.NewReader(body))}, nil
	})})
	if e != nil {
		t.Fatal(e)
	}
	defer c.Close()
	_, e = c.Complete(context.Background(), agent.Call{CallID: "model-1", Messages: []agent.Message{{Role: "user", Content: "synthetic"}}})
	raw, marshalErr := json.Marshal(c.Result(agent.AgentResult{}))
	if e == nil || marshalErr != nil || strings.Contains(string(raw), secret) || c.usage[0]["status"] != "invalid_response" || c.usage[0]["cost_nano_usd"] != int64(220) {
		t.Fatal("numeric secret leaked or charged invalid outcome lost")
	}
}

func TestEscapedSecretsRedactedBeforeResponseHash(t *testing.T) {
	makeUsage := func(escaped string) hosted.Object {
		c := &Client{config: hosted.Object{}, secrets: []string{"fictional-test-key"}}
		_, usage, _ := c.decode(context.Background(), []byte(`{"usage":{"total_tokens":"`+escaped+`"}}`), 200, "request", "model-1", 7168)
		return usage
	}
	plain := makeUsage("fictional-test-key")
	escaped := makeUsage(`\u0066ictional-test-key`)
	a, b := hosted.Obj(plain, "invalid_response"), hosted.Obj(escaped, "invalid_response")
	if a == nil || b == nil || a["sanitized_response_hash"] != b["sanitized_response_hash"] {
		t.Fatal("response hash depends on credential escape spelling")
	}
	for _, usage := range []hosted.Object{plain, escaped} {
		raw, _ := json.Marshal(usage)
		if strings.Contains(string(raw), "fictional-test-key") {
			t.Fatal("escaped secret survived invalid-token evidence")
		}
	}
}

func TestPayloadCapsAndNoImplicitRetry(t *testing.T) {
	for _, name := range []string{"oversize", "key-in-prompt", "eight-calls", "duplicate-tool-id", "excess-reasoning"} {
		t.Run(name, func(t *testing.T) {
			inv := invocation(t)
			n := 0
			c, e := New(inv, "fictional-test-key", t.TempDir(), "00000000-0000-4000-8000-000000000002", nil, Options{Identity: identity, Transport: roundTrip(func(r *http.Request) (*http.Response, error) {
				n++
				var message any = hosted.Object{"role": "assistant", "content": "ok"}
				switch name {
				case "duplicate-tool-id":
					row := hosted.Object{"id": "repeated", "type": "function", "function": hosted.Object{"name": "billing_list_items", "arguments": "{}"}}
					message = hosted.Object{"role": "assistant", "tool_calls": []any{row, row}}
				case "excess-reasoning":
					message = hosted.Object{"role": "assistant", "content": "ok", "reasoning": strings.Repeat("x", 16385)}
				}
				return &http.Response{StatusCode: 200, Header: http.Header{}, Body: io.NopCloser(strings.NewReader(response(fmt.Sprintf("g-%d", n), message)))}, nil
			})})
			if e != nil {
				t.Fatal(e)
			}
			defer c.Close()
			call := agent.Call{CallID: "model-1", Messages: []agent.Message{{Role: "user", Content: "synthetic"}}}
			switch name {
			case "oversize":
				call.Messages[0].Content = strings.Repeat("x", 7168)
			case "key-in-prompt":
				call.Messages[0].Content = "fictional-test-key"
			case "eight-calls":
				for i := 0; i < 8; i++ {
					call.CallID = fmt.Sprintf("model-%d", i)
					if _, e = c.Complete(context.Background(), call); e != nil {
						t.Fatal(e)
					}
				}
			}
			_, e = c.Complete(context.Background(), call)
			if e == nil {
				t.Fatal("cap/failure accepted")
			}
			if name == "oversize" || name == "key-in-prompt" {
				if n != 0 {
					t.Fatal("rejected input dispatched")
				}
			} else if name == "eight-calls" {
				if n != 8 {
					t.Fatal(n)
				}
			} else if n != 1 {
				t.Fatal(n)
			}
		})
	}
}

func TestHTTPErrorDiagnosticIsRedactedAndBounded(t *testing.T) {
	var diag bytes.Buffer
	body := `{"error":{"code":404,"message":"No endpoints found for fictional-test-key <script>` + strings.Repeat("x", 500) + `"}}`
	c, e := New(invocation(t), "fictional-test-key", t.TempDir(), "00000000-0000-4000-8000-000000000002", nil, Options{Identity: identity, Diagnostics: &diag, Transport: roundTrip(func(r *http.Request) (*http.Response, error) {
		return &http.Response{StatusCode: 404, Body: io.NopCloser(strings.NewReader(body)), Header: http.Header{}}, nil
	})})
	if e != nil {
		t.Fatal(e)
	}
	defer c.Close()
	if _, e = c.Complete(context.Background(), agent.Call{CallID: "model-1", Messages: []agent.Message{{Role: "user", Content: "synthetic"}}, Tools: []agent.ModelTool{}}); e == nil {
		t.Fatal("404 accepted")
	}
	line := diag.String()
	if !strings.HasPrefix(line, "mcpbench: hosted http_status=404 code=404 message=No endpoints found for ") || strings.Contains(line, "fictional-test-key") || strings.ContainsAny(line, "<>") || len(line) > 400 || strings.Count(line, "\n") != 1 {
		t.Fatalf("diagnostic %q", line)
	}
}

func TestLaggingIdentityIsPendingNotFailure(t *testing.T) {
	lagging := IdentityCollector(func(context.Context, string) (Identity, error) { return Identity{}, errCall })
	c, e := New(invocation(t), "fictional-test-key", t.TempDir(), "00000000-0000-4000-8000-000000000002", nil, Options{Identity: lagging, Transport: roundTrip(func(r *http.Request) (*http.Response, error) {
		return &http.Response{StatusCode: 200, Body: io.NopCloser(strings.NewReader(response("g-1", hosted.Object{"role": "assistant", "content": "ok"}))), Header: http.Header{}}, nil
	})})
	if e != nil {
		t.Fatal(e)
	}
	defer c.Close()
	if _, e = c.Complete(context.Background(), agent.Call{CallID: "model-1", Messages: []agent.Message{{Role: "user", Content: "synthetic"}}, Tools: []agent.ModelTool{}}); e != nil {
		t.Fatalf("pending identity rejected: %v", e)
	}
	u := c.usage[0]
	if u["status"] != "success" || u["identity_missing_reason"] != "identity_pending" || u["provider_missing_reason"] != "identity_pending" || u["provider_slug"] != nil || u["identity_evidence_hash"] != nil || u["cost_nano_usd"] == nil {
		t.Fatalf("%v", u)
	}
	r := c.Result(agent.AgentResult{SchemaVersion: 1, RunID: "run-1", AttemptID: "attempt-1", Status: "completed", FinalAnswer: agent.FinalAnswer{RecordIDs: []string{}}})
	if r["comparison_valid"] != true {
		t.Fatal("pending identity alone must not invalidate the agent result")
	}
	if e := hosted.Shape("HostedUsage", u); e != nil {
		t.Fatalf("pending usage violates contract shape: %v", e)
	}
}
