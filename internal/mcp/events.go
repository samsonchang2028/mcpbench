package mcp

import (
	"encoding/json"
	"mcpbench/internal/agent"
	"strings"
	"time"
)

// ValidateEvent validates the complete emitted MCP tool-event subset, including
// nested argument/result semantics. Writer separately validates stream closure.
func ValidateEvent(e map[string]any) error {
	raw, err := json.Marshal(e)
	if err != nil || validate("Event", raw) != nil {
		return invalid
	}
	if e["source"] != "mcp" {
		return invalid
	}
	ts, ok := e["timestamp"].(string)
	if !ok {
		return invalid
	}
	t, err := time.Parse(time.RFC3339Nano, ts)
	if err != nil || t.Year() < 1 {
		return invalid
	}
	d := e["data"].(map[string]any)
	name, _ := d["tool_id"].(string)
	switch e["event_type"] {
	case "db.started", "db.completed", "db.failed":
		op, _ := d["operation"].(string)
		if (e["phase"] != "execution" && e["phase"] != "verification") || (op == "replay" && e["phase"] != "verification") || ((op == "read_tool" || op == "create_draft") && e["phase"] != "execution") || (op != "read_tool" && op != "create_draft" && op != "replay") {
			return invalid
		}
		if _, ok := e["parent_call_id"].(string); !ok {
			return invalid
		}
		if f, ok := d["failure"].(map[string]any); ok {
			if f["stage"] != e["phase"] || f["call_id"] != e["call_id"] || f["disposition"] != "terminal" {
				return invalid
			}
			if f["code"] == "settlement_unknown" && f["attribution"] != "uncertain" {
				return invalid
			}
		}
		return nil
	case "tool.started":
		b, _ := json.Marshal(d["arguments"])
		return agent.ValidateArguments(name, b)
	case "tool.completed", "tool.failed":
		if d["tool_result"] == nil {
			return invalid
		}
		b, _ := json.Marshal(d["tool_result"])
		var result agent.ToolResult
		if agent.DecodeToolResult(b, &result) != nil || result.ToolID != name || result.IsError != (e["event_type"] == "tool.failed") {
			return invalid
		}
		if f, ok := d["failure"].(map[string]any); ok {
			if f["call_id"] != e["call_id"] || f["stage"] != e["phase"] || f["code"] != failureCode(result.Error.Code) || f["disposition"] != "terminal" {
				return invalid
			}
		}
		if id, ok := d["invoice_id"]; ok {
			var r struct {
				Invoice struct {
					ID string `json:"invoice_id"`
				} `json:"invoice"`
			}
			if json.Unmarshal(result.Result, &r) != nil || id != r.Invoice.ID {
				return invalid
			}
		}
		return nil
	case "failure":
		return validMockEvent(e, d)
	default:
		return invalid
	}
}

// validMockEvent admits only the scaled distractor mock record (scaled.go).
func validMockEvent(e, d map[string]any) error {
	f, ok := d["failure"].(map[string]any)
	name, _ := d["proposed_tool_name"].(string)
	reason, _ := f["reason"].(string)
	call, _ := e["call_id"].(string)
	phase, _ := e["phase"].(string)
	if !ok || len(d) != 2 || name == "" || call == "" || (phase != "execution" && phase != "verification") || !strings.HasPrefix(reason, MockReasonPrefix) {
		return invalid
	}
	outcome := strings.TrimPrefix(reason, MockReasonPrefix)
	switch outcome {
	case "fixed_result", "mock_tool", "invalid_arguments", "authorization_denied", "tool_error":
	default:
		return invalid
	}
	want := mockEventFailure(phase, call, outcome)
	if len(f) != len(want) {
		return invalid
	}
	for k, v := range want {
		if f[k] != v {
			return invalid
		}
	}
	return nil
}
