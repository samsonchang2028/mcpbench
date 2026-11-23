// Command scripted-agent is a deterministic integration-only substitute for the
// model. It uses the real agent loop, SDK transport and server. It never calls
// Ollama; its image identity must be recorded as scripted rather than Qwen proof.
package main

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"time"

	"mcpbench/internal/agent"
	"mcpbench/internal/ollama"
	"mcpbench/observability"
)

var scenario = "smoke"

type scriptedModel struct{ turn int }

func (m *scriptedModel) Chat(ctx context.Context, q ollama.Request) (ollama.Response, error) {
	if ctx.Err() != nil {
		return ollama.Response{}, ctx.Err()
	}
	m.turn++
	name, args := "", "{}"
	switch m.turn {
	case 1:
		name = "billing_list_customers"
	case 2:
		name = "billing_list_items"
	case 3:
		name = agent.CreateTool
		quantity := 2
		if scenario == "wrong-write" {
			quantity = 3
		}
		args = fmt.Sprintf(`{"customer_id":"CUST-001","invoice_date":"2026-11-07","due_date":"2026-11-21","lines":[{"item_id":"SVC-CONSULT","quantity":%d}]}`, quantity)
	default:
		for i := len(q.Messages) - 1; i >= 0; i-- {
			message := q.Messages[i]
			if message.Role == "tool" && message.ToolName == agent.CreateTool {
				var out struct {
					Invoice struct {
						ID string `json:"invoice_id"`
					} `json:"invoice"`
				}
				if json.Unmarshal([]byte(message.Content), &out) != nil || out.Invoice.ID == "" {
					return ollama.Response{}, errors.New("scripted result")
				}
				return ollama.Response{Done: true, Message: ollama.Message{Role: "assistant", Content: "Created draft " + out.Invoice.ID + "."}}, nil
			}
		}
		return ollama.Response{}, errors.New("scripted history")
	}
	return ollama.Response{Done: true, Message: ollama.Message{Role: "assistant", ToolCalls: []ollama.ToolCall{{ID: fmt.Sprintf("scripted-%d", m.turn), Function: ollama.Function{Name: name, Arguments: json.RawMessage(args)}}}}}, nil
}

// readsModel (scenario reads10, T024 live validation) calls every one of the
// ten catalog tools once against the real seeded fixture: the five lists, then
// get_* with IDs taken from those real results, the correct draft, and finally
// get_invoice on the created draft. It answers with the created invoice ID.
type readsModel struct {
	turn    int
	created string
}

func firstID(q ollama.Request, tool, list, field string) string {
	for i := len(q.Messages) - 1; i >= 0; i-- {
		m := q.Messages[i]
		if m.Role != "tool" || m.ToolName != tool {
			continue
		}
		var out map[string]json.RawMessage
		var rows []map[string]any
		if json.Unmarshal([]byte(m.Content), &out) != nil || json.Unmarshal(out[list], &rows) != nil || len(rows) == 0 {
			return ""
		}
		id, _ := rows[0][field].(string)
		return id
	}
	return ""
}

func (m *readsModel) Chat(ctx context.Context, q ollama.Request) (ollama.Response, error) {
	if ctx.Err() != nil {
		return ollama.Response{}, ctx.Err()
	}
	m.turn++
	call := func(name, args string) (ollama.Response, error) {
		return ollama.Response{Done: true, Message: ollama.Message{Role: "assistant", ToolCalls: []ollama.ToolCall{{ID: fmt.Sprintf("scripted-%d", m.turn), Function: ollama.Function{Name: name, Arguments: json.RawMessage(args)}}}}}, nil
	}
	byID := func(tool, list, field, name, key string) (ollama.Response, error) {
		id := firstID(q, tool, list, field)
		if id == "" {
			return ollama.Response{}, errors.New("scripted seeded id")
		}
		return call(name, fmt.Sprintf(`{%q:%q}`, key, id))
	}
	switch m.turn {
	case 1:
		return call("billing_list_customers", "{}")
	case 2:
		return call("billing_list_items", "{}")
	case 3:
		return call("billing_list_projects", "{}")
	case 4:
		return call("billing_list_timesheets", "{}")
	case 5:
		return call("billing_list_invoices", "{}")
	case 6:
		return byID("billing_list_customers", "customers", "customer_id", "billing_get_customer", "customer_id")
	case 7:
		return byID("billing_list_projects", "projects", "project_id", "billing_get_project", "project_id")
	case 8:
		return byID("billing_list_timesheets", "timesheets", "timesheet_id", "billing_get_timesheet", "timesheet_id")
	case 9:
		return call(agent.CreateTool, `{"customer_id":"CUST-001","invoice_date":"2026-11-07","due_date":"2026-11-21","lines":[{"item_id":"SVC-CONSULT","quantity":2}]}`)
	case 10:
		for i := len(q.Messages) - 1; i >= 0; i-- {
			if msg := q.Messages[i]; msg.Role == "tool" && msg.ToolName == agent.CreateTool {
				var out struct {
					Invoice struct {
						ID string `json:"invoice_id"`
					} `json:"invoice"`
				}
				if json.Unmarshal([]byte(msg.Content), &out) != nil || out.Invoice.ID == "" {
					return ollama.Response{}, errors.New("scripted result")
				}
				m.created = out.Invoice.ID
				return call("billing_get_invoice", fmt.Sprintf(`{"invoice_id":%q}`, m.created))
			}
		}
		return ollama.Response{}, errors.New("scripted history")
	default:
		if m.created == "" {
			return ollama.Response{}, errors.New("scripted history")
		}
		return ollama.Response{Done: true, Message: ollama.Message{Role: "assistant", Content: "Created draft " + m.created + "."}}, nil
	}
}

// lostReply exercises a real committed server reply discarded at the client
// boundary. The loop retries unchanged arguments/key once; no fake invoice is
// supplied. It is a response-loss fault, never a claimed real network outage.
type lostReply struct {
	agent.Tools
	lost bool
}

func (t *lostReply) Call(ctx context.Context, name string, args json.RawMessage) (agent.ToolResult, error) {
	result, err := t.Tools.Call(ctx, name, args)
	if err == nil && !result.IsError && name == agent.CreateTool && !t.lost {
		t.lost = true
		return agent.ToolResult{}, agent.TransientError{}
	}
	return result, err
}
func main() {
	if err := execute(os.Args[1:]); err != nil {
		fmt.Fprintln(os.Stderr, "mcpbench: scripted integration child failed")
		os.Exit(1)
	}
}

type toolConnection interface {
	agent.Tools
	Close() error
}

func execute(args []string) error {
	return executeWithConnector(args, func(ctx context.Context, auth agent.AuthInput) (toolConnection, error) {
		return agent.ConnectMCP(ctx, auth)
	})
}

func executeWithConnector(args []string, connect func(context.Context, agent.AuthInput) (toolConnection, error)) error {
	entered := time.Now()
	if len(args) != 7 || (args[0] != "run" && args[0] != "verify") || args[1] != "--request" || args[3] != "--auth" || args[5] != "--output" {
		return errors.New("fixed arguments")
	}
	raw, err := agent.ReadDocument(args[2])
	if err != nil {
		return err
	}
	secret, err := agent.ReadDocument(args[4])
	if err != nil {
		return err
	}
	var auth agent.AuthInput
	if agent.Decode("AuthInput", secret, &auth) != nil || agent.CheckOutput(args[6]) != nil {
		return errors.New("private input")
	}
	ctx, cancel := context.WithTimeout(context.Background(), 300*time.Second)
	defer cancel()
	writer, err := observability.New(filepath.Join(args[6], "events.jsonl"), observability.Context{RunID: auth.RunID, AttemptID: auth.AttemptID, Source: "agent"}, observability.Options{Validate: agent.ValidateEvent, Secrets: []string{auth.Capability, auth.IdempotencyKey}})
	if err != nil {
		return err
	}
	defer writer.Close()
	connection, err := connect(ctx, auth)
	if err != nil {
		return err
	}
	defer connection.Close()
	var value any
	status := "failed"
	if args[0] == "run" {
		var request agent.AgentRequest
		if agent.Decode("AgentRequest", raw, &request) != nil || auth.Mode != "agent" {
			return errors.New("request")
		}
		var tools agent.Tools = connection
		if scenario == "lost-reply" {
			tools = &lostReply{Tools: connection}
		}
		var result agent.AgentResult
		var e error
		if scenario == "reads10" {
			result, e = (agent.Runner{Model: &readsModel{}, Tools: tools, Events: writer}).RunWith(ctx, request, auth, agent.FullContextTen())
		} else {
			result, e = (agent.Runner{Model: &scriptedModel{}, Tools: tools, Events: writer}).Run(ctx, request, auth)
		}
		if e != nil {
			return errors.New("scripted loop")
		}
		value = result
		status = result.Status
	} else {
		var request agent.VerificationRequest
		if agent.Decode("VerificationRequest", raw, &request) != nil {
			return errors.New("verification request")
		}
		result, e := agent.VerifySince(ctx, request, auth, connection, writer, entered)
		if e != nil {
			return errors.New("verification")
		}
		value = result
		status = result.Status
	}
	if err := writer.Close(); err != nil {
		return err
	}
	if err := agent.WriteResult(args[6], value); err != nil {
		return err
	}
	if status != "completed" {
		return errors.New("scripted execution failed")
	}
	return nil
}
