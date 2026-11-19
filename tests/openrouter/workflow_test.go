package openrouter_test

import (
	"context"
	"encoding/json"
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
	"mcpbench/observability"
)

type independentTools struct {
	calls  int
	result agent.ToolResult
	reader bool
}

func (f *independentTools) List(context.Context) ([]agent.Tool, error) {
	out := []agent.Tool{}
	for _, name := range []string{"billing_list_customers", "billing_list_items", agent.CreateTool} {
		if f.reader && name == agent.CreateTool {
			continue
		}
		out = append(out, agent.Tool{Name: name, Description: "Fictional billing fixture", InputSchema: map[string]any{"type": "object", "properties": map[string]any{}}})
	}
	return out, nil
}
func (f *independentTools) Call(_ context.Context, name string, raw json.RawMessage) (agent.ToolResult, error) {
	f.calls++
	if e := agent.ValidateArguments(name, raw); e != nil {
		return agent.ToolResult{}, e
	}
	return f.result, nil
}
func freshInvocation(t *testing.T) hosted.Object {
	inv := fixtureInvocation(t)
	admission := hosted.Obj(inv, "admission")
	stamp := time.Now().UTC().Truncate(time.Second).Format(time.RFC3339)
	for _, field := range []string{"admitted_at", "endpoint_checked_at", "privacy_checked_at", "compatibility_checked_at", "key_checked_at"} {
		admission[field] = stamp
	}
	digest := hosted.CanonicalHash(admission)
	hosted.Obj(inv, "request")["admission_hash"] = digest
	hosted.Obj(inv, "reserved_grant")["admission_hash"] = digest
	return inv
}
func workflow(t *testing.T, toolName, args string, reader bool) (agent.AgentResult, *independentTools, string, int) {
	t.Helper()
	inv := freshInvocation(t)
	request := hosted.Obj(inv, "request")
	if reader {
		request["principal_id"] = "billing-reader"
	}
	auth := agent.AuthInput{SchemaVersion: 1, RunID: hosted.Str(request, "run_id"), AttemptID: hosted.Str(request, "attempt_id"), Mode: "agent", Capability: strings.Repeat("a", 64), IdempotencyKey: "idem-fictional-independent"}
	output := t.TempDir()
	writer, e := observability.New(filepath.Join(output, "events.jsonl"), observability.Context{RunID: auth.RunID, AttemptID: auth.AttemptID, Source: "agent"}, observability.Options{Validate: agent.ValidateEvent, Secrets: []string{auth.Capability, auth.IdempotencyKey, fictionalKey}})
	if e != nil {
		t.Fatal(e)
	}
	t.Cleanup(func() { writer.Close() })
	raw, e := os.ReadFile("../../contracts/v2/event.example.json")
	if e != nil {
		t.Fatal(e)
	}
	var event map[string]any
	if json.Unmarshal(raw, &event) != nil {
		t.Fatal("event fixture")
	}
	envelope, _ := json.Marshal(event["data"].(map[string]any)["tool_result"])
	tools := &independentTools{reader: reader}
	if json.Unmarshal(envelope, &tools.result) != nil {
		t.Fatal("tool fixture")
	}
	count := 0
	c, e := openrouter.New(inv, fictionalKey, output, writer.StreamID(), []string{auth.Capability, auth.IdempotencyKey}, openrouter.Options{Identity: identity, Transport: roundTrip(func(r *http.Request) (*http.Response, error) {
		count++
		body, _ := io.ReadAll(r.Body)
		if strings.Contains(string(body), auth.Capability) || strings.Contains(string(body), auth.IdempotencyKey) {
			t.Fatal("MCP private auth leaked to provider")
		}
		answer := goodResponse
		if count == 1 {
			message := map[string]any{"role": "assistant", "content": "", "tool_calls": []any{map[string]any{"id": "fictional-tool-call-001", "type": "function", "function": map[string]any{"name": toolName, "arguments": args}}}}
			b, _ := json.Marshal(message)
			answer = strings.Replace(goodResponse, `{"role":"assistant","content":"Created fictional draft."}`, string(b), 1)
		} else {
			answer = strings.Replace(goodResponse, "Created fictional draft.", "Created draft INV-EXAMPLE-001.", 1)
			if tools.calls > 0 && !strings.Contains(string(body), `\"total_cents\":25000`) {
				t.Fatal("server money missing from model continuation")
			}
		}
		answer = strings.Replace(answer, "fictional-generation-001", "fictional-workflow-generation-"+string(rune('a'+count)), 1)
		return response(200, answer), nil
	})})
	if e != nil {
		t.Fatal(e)
	}
	t.Cleanup(func() { c.Close() })
	result, e := (agent.HostedRunner{Caller: c, Tools: tools, Events: writer}).RunHosted(context.Background(), inv, auth)
	if e != nil {
		t.Fatal(e)
	}
	if e = writer.Close(); e != nil {
		t.Fatal(e)
	}
	trace, e := os.ReadFile(filepath.Join(output, "events.jsonl"))
	if e != nil {
		t.Fatal(e)
	}
	if strings.Contains(string(trace), `"event_type":"model.`) || strings.Contains(string(trace), "model_digest") {
		t.Fatal("hosted mode fabricated local model telemetry")
	}
	return result, tools, string(trace), count
}
func TestIndependentHostedInvoiceSharedWorkflow(t *testing.T) {
	args := `{"customer_id":"CUST-001","invoice_date":"2026-11-07","due_date":"2026-11-21","lines":[{"item_id":"SVC-CONSULT","quantity":2}]}`
	result, tools, trace, requests := workflow(t, agent.CreateTool, args, false)
	if result.Status != "completed" || tools.calls != 1 || requests != 2 || result.Counts.ModelCalls != 2 || result.Counts.ToolCalls != 1 || result.FinalAnswer.InvoiceID == nil || *result.FinalAnswer.InvoiceID != "INV-EXAMPLE-001" {
		t.Fatalf("wrong invoice workflow result %+v", result)
	}
	if !strings.Contains(trace, `"total_cents":25000`) {
		t.Fatal("server result money lost")
	}
}
func TestIndependentHostedSharedACLAndInputValidation(t *testing.T) {
	valid := `{"customer_id":"CUST-001","invoice_date":"2026-11-07","due_date":"2026-11-21","lines":[{"item_id":"SVC-CONSULT","quantity":2}]}`
	for _, test := range []struct {
		name, args string
		reader     bool
	}{{"reader-denied", valid, true}, {"model-total-denied", strings.Replace(valid, `"customer_id"`, `"total_cents":1,"customer_id"`, 1), false}} {
		t.Run(test.name, func(t *testing.T) {
			result, tools, _, requests := workflow(t, agent.CreateTool, test.args, test.reader)
			if tools.calls != 0 || result.FinalAnswer.InvoiceID != nil || requests > 2 {
				t.Fatalf("shared validation bypass %+v, toolcalls=%d requests=%d", result, tools.calls, requests)
			}
		})
	}
}

func TestIndependentPreflightRejectionCountsOnlyDispatchedRequests(t *testing.T) {
	for _, later := range []bool{false, true} {
		name := "initial"
		if later {
			name = "after-known-charge"
		}
		t.Run(name, func(t *testing.T) {
			inv := freshInvocation(t)
			if !later {
				hosted.Obj(inv, "request")["prompt"] = strings.Repeat("p", 7168)
			}
			request := hosted.Obj(inv, "request")
			auth := agent.AuthInput{SchemaVersion: 1, RunID: hosted.Str(request, "run_id"), AttemptID: hosted.Str(request, "attempt_id"), Mode: "agent", Capability: strings.Repeat("a", 64), IdempotencyKey: "idem-fictional-preflight"}
			output := t.TempDir()
			writer, err := observability.New(filepath.Join(output, "events.jsonl"), observability.Context{RunID: auth.RunID, AttemptID: auth.AttemptID, Source: "agent"}, observability.Options{Validate: agent.ValidateEvent})
			if err != nil {
				t.Fatal(err)
			}
			t.Cleanup(func() { writer.Close() })
			raw, err := os.ReadFile("../../contracts/v2/event.example.json")
			if err != nil {
				t.Fatal(err)
			}
			var fixture map[string]any
			if err = json.Unmarshal(raw, &fixture); err != nil {
				t.Fatal(err)
			}
			envelope, _ := json.Marshal(fixture["data"].(map[string]any)["tool_result"])
			tools := &independentTools{}
			if err = json.Unmarshal(envelope, &tools.result); err != nil {
				t.Fatal(err)
			}
			sends := 0
			client, err := openrouter.New(inv, fictionalKey, output, writer.StreamID(), nil, openrouter.Options{Identity: identity, Transport: roundTrip(func(r *http.Request) (*http.Response, error) {
				sends++
				if !later || sends != 1 {
					t.Fatal("preflight refusal dispatched an extra request")
				}
				args := `{"customer_id":"CUST-001","invoice_date":"2026-11-07","due_date":"2026-11-21","lines":[{"item_id":"SVC-CONSULT","quantity":2}]}`
				message := map[string]any{"role": "assistant", "content": "", "reasoning": strings.Repeat("r", 7168), "tool_calls": []any{map[string]any{"id": "fictional-preflight-tool", "type": "function", "function": map[string]any{"name": agent.CreateTool, "arguments": args}}}}
				encoded, _ := json.Marshal(message)
				return response(200, strings.Replace(goodResponse, `{"role":"assistant","content":"Created fictional draft."}`, string(encoded), 1)), nil
			})})
			if err != nil {
				t.Fatal(err)
			}
			t.Cleanup(func() { client.Close() })
			result, err := (agent.HostedRunner{Caller: client, Tools: tools, Events: writer}).RunHosted(context.Background(), inv, auth)
			if err != nil {
				t.Fatal(err)
			}
			expected := 0
			if later {
				expected = 1
			}
			usage := client.Result(result)["usage"].([]hosted.Object)
			if result.Status == "completed" || sends != expected || len(usage) != expected || result.Counts.ModelCalls != expected {
				t.Fatalf("phantom preflight request: status=%s sends=%d usage=%d model_calls=%d expected=%d", result.Status, sends, len(usage), result.Counts.ModelCalls, expected)
			}
			if later && usage[0]["cost_nano_usd"] != int64(220) {
				t.Fatal("known prior charge was lost")
			}
		})
	}
}
