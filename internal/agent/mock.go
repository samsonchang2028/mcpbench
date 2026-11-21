package agent

import (
	"bytes"
	"context"
	"encoding/json"
	"mcpbench/internal/catalog/served"
	"time"
)

// MockTools is implemented by tool connections that can call scaled-catalog
// distractors. Their results are outside the frozen ToolResult contract, so
// they are returned raw and checked against the mock result shapes here.
type MockTools interface {
	CallMock(ctx context.Context, name string, args json.RawMessage) (isError bool, body []byte, err error)
}

// MockReasonPrefix labels a distractor mock call in a frozen Event failure
// record: Event v2/v3 tool events admit only the ten registered tool IDs.
const MockReasonPrefix = "scaled_mock:"

// callMock dispatches one distractor call to the MCP server, records it and
// returns the tool message content. It never retries.
func (r Runner) callMock(ctx context.Context, q AgentRequest, name string, args json.RawMessage, id string) (string, error) {
	outcome, content := "protocol_error", "protocol_error"
	if m, ok := r.Tools.(MockTools); ok {
		tctx, cancel := context.WithTimeout(ctx, time.Duration(q.Budgets.ToolTimeoutMS)*time.Millisecond)
		isError, body, e := m.CallMock(tctx, name, args)
		cancel()
		outcome, content = mockOutcome(isError, body, e)
	}
	code := map[string]string{"fixed_result": "unknown_tool", "mock_tool": "unknown_tool", "invalid_arguments": "invalid_arguments",
		"authorization_denied": "unauthorized_attempt", "tool_error": "tool_error"}[outcome]
	if code == "" {
		code = "protocol_error"
	}
	disposition := "recovered"
	if ctx.Err() != nil {
		disposition = "terminal"
	}
	f := failure(code, "execution", id, disposition)
	f.Reason = MockReasonPrefix + outcome
	return content, emit(r.Events, "failure", "execution", "error", id, map[string]any{"failure": tree(f), "proposed_tool_name": name})
}

// mockOutcome classifies a raw distractor response: a bounded JSON object
// result, a typed mock error, a frozen ToolError, or a protocol error.
func mockOutcome(isError bool, body []byte, err error) (string, string) {
	if err != nil {
		return "tool_error", "tool_error"
	}
	if len(body) == 0 || len(body) > served.MaxMockResultBytes {
		return "protocol_error", "protocol_error"
	}
	if !isError {
		if !jsonObject(body) {
			return "protocol_error", "protocol_error"
		}
		return "fixed_result", string(body)
	}
	var e struct {
		Code      string `json:"code"`
		Message   string `json:"message"`
		Retryable bool   `json:"retryable"`
	}
	dec := json.NewDecoder(bytes.NewReader(body))
	dec.DisallowUnknownFields()
	if _, se := StrictJSON(body); se == nil && dec.Decode(&e) == nil && !dec.More() && e.Message == e.Code && !e.Retryable {
		switch e.Code {
		case "mock_tool", "invalid_arguments", "authorization_denied", "tool_error":
			return e.Code, string(body)
		}
	}
	return "protocol_error", "protocol_error"
}

func jsonObject(b []byte) bool {
	v, e := StrictJSON(b)
	if e != nil {
		return false
	}
	_, ok := v.(map[string]any)
	return ok
}
