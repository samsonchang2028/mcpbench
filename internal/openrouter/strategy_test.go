package openrouter

import (
	"context"
	"encoding/json"
	"fmt"
	"io"
	"mcpbench/internal/agent"
	"mcpbench/internal/hosted"
	"mcpbench/internal/retrieval/index"
	"mcpbench/observability"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
)

// snapshotCatalog lists the ten-tool snapshot as the MCP server serves it.
func snapshotCatalog(t *testing.T) []agent.Tool {
	t.Helper()
	raw, e := os.ReadFile("../../catalog/v1/ten-tool.snapshot.json")
	if e != nil {
		t.Fatal(e)
	}
	_, c, e := index.ParseSnapshot(raw, index.DefaultLimits())
	if e != nil {
		t.Fatal(e)
	}
	out := []agent.Tool{}
	for _, tool := range c.Tools {
		var schema map[string]any
		json.Unmarshal(tool.InputSchema, &schema)
		out = append(out, agent.Tool{Name: tool.ID, Description: tool.Description, InputSchema: schema})
	}
	return out
}

type hostedRun struct {
	result   agent.AgentResult
	bodies   []string
	events   []byte
	client   *Client
	runError error
}

// runHierarchical runs a hosted v2 hierarchical invocation over fake HTTP with
// the scripted upstream messages, one per request.
func runHierarchical(t *testing.T, messages []any) hostedRun {
	t.Helper()
	inv := invocationFrom(t, "../../contracts/hosted/v2/invocation.example.json")
	q := hosted.Obj(inv, "request")
	q["strategy"] = agent.ExposureHierarchical
	hosted.Obj(q, "retrieval")["exposure"] = agent.ExposureHierarchical
	a := agent.AuthInput{SchemaVersion: 1, RunID: hosted.Str(q, "run_id"), AttemptID: hosted.Str(q, "attempt_id"), Mode: "agent", Capability: strings.Repeat("a", 64), IdempotencyKey: "idem-test-one"}
	dir := t.TempDir()
	w, e := observability.New(filepath.Join(dir, "events.jsonl"), observability.Context{RunID: a.RunID, AttemptID: a.AttemptID, Source: "agent"}, observability.Options{Validate: agent.ValidateEvent, Secrets: []string{a.Capability, a.IdempotencyKey, "fictional-test-key"}, SchemaVersion: 3})
	if e != nil {
		t.Fatal(e)
	}
	run := hostedRun{}
	c, e := New(inv, "fictional-test-key", dir, w.StreamID(), []string{a.Capability, a.IdempotencyKey}, Options{Identity: identity, Transport: roundTrip(func(r *http.Request) (*http.Response, error) {
		b, _ := io.ReadAll(r.Body)
		run.bodies = append(run.bodies, string(b))
		n := len(run.bodies)
		if n > len(messages) {
			t.Fatal("unscripted request")
		}
		return &http.Response{StatusCode: 200, Body: io.NopCloser(strings.NewReader(response(fmt.Sprintf("generation-%d", n), messages[n-1]))), Header: http.Header{}}, nil
	})})
	if e != nil {
		t.Fatal(e)
	}
	defer c.Close()
	idx, emb, loadErr := agent.LoadIndex("../../catalog/v1/ten-tool.dev-index.json")
	x, e := agent.PinnedExposure(agent.ExposureHierarchical, idx, emb, loadErr)
	if e != nil {
		t.Fatal(e)
	}
	tools := &workflowTools{catalog: snapshotCatalog(t), results: []agent.ToolResult{{ToolID: "billing_list_customers", Result: json.RawMessage(`{"customers":[]}`)}}}
	run.result, run.runError = (agent.HostedRunner{Caller: c, Tools: tools, Events: w}).RunHostedWith(context.Background(), inv, a, x)
	if e := w.Close(); e != nil {
		t.Fatal(e)
	}
	run.events, _ = os.ReadFile(filepath.Join(dir, "events.jsonl"))
	run.client = c
	return run
}

func routingMessage(arguments string) hosted.Object {
	return hosted.Object{"role": "assistant", "content": "", "reasoning": "ROUTING-PRIVATE", "reasoning_details": []any{hosted.Object{"type": "reasoning.text", "text": "ROUTING-DETAIL"}},
		"tool_calls": []any{hosted.Object{"id": "route-call", "type": "function", "function": hosted.Object{"name": "select_domains", "arguments": arguments}}}}
}

func eventStreamParity(t *testing.T, b []byte) {
	t.Helper()
	py := os.Getenv("MCPBENCH_TEST_PYTHON")
	if py == "" {
		t.Fatal("pinned Python required")
	}
	cmd := exec.Command(py, "-c", `import sys
from contracts.validate import load_bytes,validate,validate_event_stream
es=[load_bytes(x) for x in sys.stdin.buffer if x.strip()]
for e in es: validate("Event",e)
validate_event_stream(es)`)
	cmd.Dir = "../.."
	cmd.Stdin = strings.NewReader(string(b))
	if out, e := cmd.CombinedOutput(); e != nil {
		t.Fatalf("event parity: %v %s", e, out)
	}
}

func TestHostedHierarchicalRoutingIsAReservedCall(t *testing.T) {
	run := runHierarchical(t, []any{
		routingMessage(`{"domain_ids":["customers"]}`),
		hosted.Object{"role": "assistant", "content": "", "tool_calls": []any{hosted.Object{"id": "agent-call", "type": "function", "function": hosted.Object{"name": "billing_list_customers", "arguments": "{}"}}}},
		hosted.Object{"role": "assistant", "content": "No customers."},
	})
	if run.runError != nil || run.result.Status != "completed" || run.result.Counts != (agent.Counts{ModelCalls: 3, ToolCalls: 1}) {
		t.Fatalf("result %+v %v", run.result, run.runError)
	}
	// The routing call went through the same client: journalled, reserved
	// against the grant and counted among the eight model requests.
	if len(run.client.usage) != 3 || len(run.bodies) != 3 || hosted.Str(run.client.usage[0], "call_id") != "model-1" || hosted.Str(run.client.usage[1], "call_id") != "model-2" {
		t.Fatalf("usage %+v", run.client.usage)
	}
	var route map[string]any
	json.Unmarshal([]byte(run.bodies[0]), &route)
	if tools := route["tools"].([]any); len(tools) != 1 || tools[0].(map[string]any)["function"].(map[string]any)["name"] != "select_domains" || len(route["messages"].([]any)) != 2 {
		t.Fatalf("routing request %s", run.bodies[0])
	}
	var turn map[string]any
	json.Unmarshal([]byte(run.bodies[1]), &turn)
	for _, tool := range turn["tools"].([]any) {
		if name := tool.(map[string]any)["function"].(map[string]any)["name"].(string); !strings.Contains(name, "customer") {
			t.Fatalf("agent turn exposed %s outside the routed domain", name)
		}
	}
	for i, body := range run.bodies[1:] {
		if strings.Contains(body, "ROUTING-PRIVATE") || strings.Contains(body, "ROUTING-DETAIL") {
			t.Fatalf("routing reasoning carried into request %d", i+2)
		}
	}
	for _, secret := range []string{"fictional-test-key", "ROUTING-PRIVATE", "ROUTING-DETAIL"} {
		if strings.Contains(string(run.events), secret) {
			t.Fatal("private content in events")
		}
	}
	if strings.Contains(string(run.events), `"model.`) {
		t.Fatal("local telemetry")
	}
	eventStreamParity(t, run.events)
	hr := run.client.Result(run.result)
	if e := hosted.Shape("HostedResult", hr); e != nil {
		t.Fatal("result shape", e)
	}
}

func TestHostedHierarchicalInvalidRoutingFailsClosed(t *testing.T) {
	run := runHierarchical(t, []any{routingMessage(`{"domain_ids":["payroll"]}`)})
	if run.runError != nil || run.result.Status != "failed" || run.result.Counts != (agent.Counts{ModelCalls: 1}) || len(run.bodies) != 1 || len(run.client.usage) != 1 {
		t.Fatalf("result %+v %v bodies %d", run.result, run.runError, len(run.bodies))
	}
	if !strings.Contains(string(run.events), `"retrieval_unavailable"`) || strings.Contains(string(run.events), `"retrieval.completed"`) {
		t.Fatalf("events %s", run.events)
	}
	eventStreamParity(t, run.events)
}

func TestStandaloneCallRetainsNoPrivateState(t *testing.T) {
	inv := invocation(t)
	dir := t.TempDir()
	bodies := []string{}
	c, e := New(inv, "fictional-test-key", dir, "00000000-0000-4000-8000-000000000002", nil, Options{Identity: identity, Transport: roundTrip(func(r *http.Request) (*http.Response, error) {
		b, _ := io.ReadAll(r.Body)
		bodies = append(bodies, string(b))
		msg := any(hosted.Object{"role": "assistant", "content": "Done."})
		if len(bodies) == 1 {
			msg = routingMessage(`{"domain_ids":["customers"]}`)
		}
		return &http.Response{StatusCode: 200, Body: io.NopCloser(strings.NewReader(response(fmt.Sprintf("generation-%d", len(bodies)), msg))), Header: http.Header{}}, nil
	})})
	if e != nil {
		t.Fatal(e)
	}
	defer c.Close()
	sys, user := agent.Message{Role: "system", Content: "route"}, agent.Message{Role: "user", Content: "Find customers."}
	if _, e = c.Complete(context.Background(), agent.Call{Messages: []agent.Message{sys, user}, CallID: "model-1", Standalone: true}); e != nil {
		t.Fatal(e)
	}
	next := []agent.Message{sys, user, {Role: "assistant", Content: "Earlier answer."}, {Role: "user", Content: "Continue."}}
	if _, e = c.Complete(context.Background(), agent.Call{Messages: next, CallID: "model-2"}); e != nil {
		t.Fatal(e)
	}
	if len(bodies) != 2 || strings.Contains(bodies[1], "ROUTING-PRIVATE") || strings.Contains(bodies[1], "ROUTING-DETAIL") {
		t.Fatalf("standalone reasoning carried forward: %s", bodies[len(bodies)-1])
	}
}
