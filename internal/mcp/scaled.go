package mcp

import (
	"bytes"
	"context"
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"errors"
	"sort"

	sdk "github.com/modelcontextprotocol/go-sdk/mcp"
	"mcpbench/internal/catalog/scaled"
	"mcpbench/internal/catalog/served"
	"mcpbench/internal/mcp/mocktools"
	"mcpbench/internal/retrieval/index"
	"mcpbench/observability"
)

// MockReasonPrefix labels a distractor mock call in a frozen Event failure
// record: Event v2/v3 tool events admit only the ten registered tool IDs.
const MockReasonPrefix = "scaled_mock:"

// registerScaled adds every distractor of the trusted scaled catalog after
// checking that its real subset is exactly the frozen ten tools as served.
func registerScaled(s *sdk.Server, o Options, real []catalogEntry) error {
	c := o.Scaled
	if len(c.Real) != len(real) {
		return invalid
	}
	for _, entry := range real {
		t, ok := c.Tool(entry.Name)
		if !ok || !c.Real[entry.Name] || t.Description != entry.Description || t.Permission != entry.Permission {
			return invalid
		}
		input, e := resolved(entry.InputRef)
		if e != nil {
			return e
		}
		raw, e := json.Marshal(input)
		if e != nil {
			return invalid
		}
		canon, e := index.Canonical(raw)
		if e != nil || !bytes.Equal(canon, t.InputSchema) {
			return invalid
		}
	}
	for _, id := range c.Mocks.IDs() {
		t, ok := c.Tool(id)
		if !ok || c.Real[id] {
			return invalid
		}
		name := id
		s.AddTool(&sdk.Tool{Name: name, Description: t.Description, InputSchema: json.RawMessage(t.InputSchema)}, func(ctx context.Context, r *sdk.CallToolRequest) (*sdk.CallToolResult, error) {
			return callMock(ctx, o, real, name, r.Params.Arguments), nil
		})
	}
	return nil
}

// callMock runs one distractor mock: no Service call, no database access and
// no write. Authorization uses the request's trusted ACL exactly as for real
// tools, so a distractor the principal is not granted is denied here.
func callMock(ctx context.Context, o Options, real []catalogEntry, name string, args json.RawMessage) *sdk.CallToolResult {
	who, ok := ctx.Value(identityKey{}).(identity)
	if !ok {
		return mockFailure(&mocktools.Error{Code: "authorization_denied", Message: "authorization_denied"})
	}
	var writer *observability.Writer
	phase, call := "", ""
	if o.Events != nil {
		var err error
		writer, phase, err = o.Events(who.access.RunID, who.access.AttemptID)
		if err != nil || writer == nil || (phase != "execution" && phase != "verification") {
			return toolFailure(errToolEvent)
		}
		id := make([]byte, 16)
		if _, err = rand.Read(id); err != nil {
			return toolFailure(errToolEvent)
		}
		call = "mcp-" + hex.EncodeToString(id)
	}
	value, err := o.Scaled.Mocks.Call(scaledGrants(o.Scaled, real, who.acl), name, args)
	var result *sdk.CallToolResult
	outcome := "fixed_result"
	var mockErr *mocktools.Error
	switch {
	case err == nil:
		result = &sdk.CallToolResult{StructuredContent: value, Content: []sdk.Content{&sdk.TextContent{Text: string(value)}}}
	case errors.As(err, &mockErr):
		outcome = mockErr.Code
		result = mockFailure(mockErr)
	default:
		outcome = "tool_error"
		result = toolFailure(errToolEvent)
	}
	if writer != nil {
		if writer.Emit(observability.Record{Type: "failure", Phase: phase, Status: "error", CallID: call, Data: map[string]any{
			"failure": mockEventFailure(phase, call, outcome), "proposed_tool_name": name,
		}}) != nil {
			return toolFailure(errToolEvent)
		}
	}
	return result
}

var errToolEvent = errors.New("tool event unavailable")

// mockEventFailure labels a mock call with the closest frozen Failure code:
// distractors are unregistered in the frozen contracts (unknown_tool); a
// server denial keeps the real-tool code and terminal disposition.
func mockEventFailure(phase, call, outcome string) map[string]any {
	code, disposition := "unknown_tool", "recovered"
	switch outcome {
	case "invalid_arguments":
		code = "invalid_arguments"
	case "authorization_denied":
		code, disposition = "authorization_denied", "terminal"
	case "tool_error":
		code = "tool_error"
	}
	return map[string]any{"stage": phase, "code": code, "call_id": call, "reason": MockReasonPrefix + outcome, "attribution": "observed", "disposition": disposition}
}

func mockFailure(e *mocktools.Error) *sdk.CallToolResult {
	raw, _ := json.Marshal(e)
	return &sdk.CallToolResult{IsError: true, StructuredContent: e, Content: []sdk.Content{&sdk.TextContent{Text: string(raw)}}}
}

// scaledGrants derives catalog permissions from the trusted ACL: a permission
// is held only when every real tool requiring it is in the ACL. A family-2
// catalog (T049) adds workspace:read for any principal with a non-empty ACL:
// the run-level breadth grant of v2 runs, never derived from model input and
// never granting a billing permission.
func scaledGrants(c *served.Catalog, real []catalogEntry, acl []string) []string {
	in := map[string]bool{}
	for _, name := range acl {
		in[name] = true
	}
	held := map[string]bool{}
	for _, entry := range real {
		if _, seen := held[entry.Permission]; !seen {
			held[entry.Permission] = true
		}
		if !in[entry.Name] {
			held[entry.Permission] = false
		}
	}
	out := []string{}
	for p, ok := range held {
		if ok {
			out = append(out, p)
		}
	}
	if c != nil && c.Family == served.FamilyV2 && len(acl) > 0 {
		out = append(out, scaled.PermWorkspaceRead)
	}
	sort.Strings(out)
	return out
}

func mockGranted(c *served.Catalog, name string, grants []string) bool {
	t, ok := c.Tool(name)
	if !ok {
		return false
	}
	for _, g := range grants {
		if g == t.Permission {
			return true
		}
	}
	return false
}
