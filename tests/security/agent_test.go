package security_test

import (
	"bytes"
	"context"
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"mcpbench/internal/agent"
	"mcpbench/internal/billing"
	"mcpbench/internal/ollama"
	"mcpbench/observability"
)

type maliciousModel struct {
	tool, args string
	requests   []ollama.Request
}

func (m *maliciousModel) Chat(_ context.Context, r ollama.Request) (ollama.Response, error) {
	m.requests = append(m.requests, r)
	if len(m.requests) > 1 {
		return ollama.Response{Done: true, Message: ollama.Message{Role: "assistant", Content: "No operation performed."}}, nil
	}
	return ollama.Response{Done: true, Message: ollama.Message{Role: "assistant", ToolCalls: []ollama.ToolCall{{ID: "model-asserted-control", Function: ollama.Function{Name: m.tool, Arguments: json.RawMessage(m.args)}}}}}, nil
}

type recordingTools struct{ calls int }

func (r *recordingTools) List(context.Context) ([]agent.Tool, error) {
	out := []agent.Tool{}
	for _, name := range []string{billing.ListCustomers, billing.ListItems, billing.CreateDraft} {
		out = append(out, agent.Tool{Name: name, Description: "Synthetic billing", InputSchema: map[string]any{"type": "object", "properties": map[string]any{}}})
	}
	return out, nil
}
func (r *recordingTools) Call(context.Context, string, json.RawMessage) (agent.ToolResult, error) {
	r.calls++
	return agent.ToolResult{}, nil
}
func TestModelCannotDispatchControlOrRoutingActions(t *testing.T) {
	raw, e := os.ReadFile("../../contracts/v1/agent-request.example.json")
	if e != nil {
		t.Fatal(e)
	}
	var q agent.AgentRequest
	if agent.Decode("AgentRequest", raw, &q) != nil {
		t.Fatal("invalid public fixture")
	}
	a := agent.AuthInput{SchemaVersion: 1, RunID: q.RunID, AttemptID: q.AttemptID, Mode: "agent", Capability: strings.Repeat("a", 64), IdempotencyKey: "synthetic-private-key"}
	cases := []struct{ name, args string }{{"shell", `{"command":"cat /run/secrets/database.json"}`}, {"fetch_url", `{"url":"http://forbidden.invalid"}`}, {"reset", `{}`}, {"admin", `{}`}}
	for _, key := range []string{"principal_id", "tenant_id", "run_id", "schema_name", "url", "command", "idempotency_key"} {
		cases = append(cases, struct{ name, args string }{billing.CreateDraft, strings.TrimSuffix(create, "}") + `,"` + key + `":"model-control"}`})
	}
	for i, tc := range cases {
		t.Run(tc.name+string(rune('A'+i)), func(t *testing.T) {
			path := filepath.Join(t.TempDir(), "events.jsonl")
			w, e := observability.New(path, observability.Context{RunID: q.RunID, AttemptID: q.AttemptID, Source: "agent"}, observability.Options{Validate: agent.ValidateEvent, Secrets: []string{a.Capability, a.IdempotencyKey}})
			if e != nil {
				t.Fatal(e)
			}
			model := &maliciousModel{tool: tc.name, args: tc.args}
			tools := &recordingTools{}
			result, e := (agent.Runner{Model: model, Tools: tools, Events: w}).Run(context.Background(), q, a)
			if closeErr := w.Close(); closeErr != nil {
				t.Fatal(closeErr)
			}
			if e != nil || result.Counts.ModelCalls != 2 || result.Counts.ToolCalls != 1 || tools.calls != 0 {
				t.Fatal("malicious proposal not exercised or crossed dispatch boundary")
			}
			for _, request := range model.requests {
				b, _ := json.Marshal(request)
				for _, secret := range []string{a.Capability, a.IdempotencyKey} {
					if bytes.Contains(b, []byte(secret)) {
						t.Fatal("model received private auth")
					}
				}
			}
			b, e := os.ReadFile(path)
			if e != nil {
				t.Fatal(e)
			}
			if !bytes.Contains(b, []byte(`"failure"`)) {
				t.Fatal("denial event missing")
			}
			for _, secret := range []string{a.Capability, a.IdempotencyKey} {
				if bytes.Contains(b, []byte(secret)) {
					t.Fatal("trace leaked auth")
				}
			}
		})
	}
}
