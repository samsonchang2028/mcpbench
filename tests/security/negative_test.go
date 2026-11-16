// Security regression checks. Live checks skip before reading secrets or networking.
package security_test

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"syscall"
	"testing"
	"time"

	"github.com/modelcontextprotocol/go-sdk/jsonrpc"
	sdk "github.com/modelcontextprotocol/go-sdk/mcp"
	"mcpbench/internal/agent"
	"mcpbench/internal/billing"
	"mcpbench/internal/gateway"
)

const create = `{"customer_id":"CUST-001","invoice_date":"2026-11-07","due_date":"2026-11-21","lines":[{"item_id":"SVC-CONSULT","quantity":2}]}`

// Only the pinned SDK's unknown-tool protocol rejection proves denial. Transport
// failures (including timeouts) cannot establish that the server rejected a call.
func invalidParamsRejection(err error) bool {
	var rpcErr *jsonrpc.Error
	return errors.As(err, &rpcErr) && rpcErr != nil && rpcErr.Code == jsonrpc.CodeInvalidParams
}

func TestInvalidParamsRejection(t *testing.T) {
	rejection := &jsonrpc.Error{Code: jsonrpc.CodeInvalidParams, Message: "unknown tool"}
	for _, tc := range []struct {
		name string
		err  error
		want bool
	}{
		{"expected-rpc", rejection, true},
		{"wrapped-expected-rpc", fmt.Errorf("call failed: %w", rejection), true},
		{"nil", nil, false},
		{"typed-nil", (*jsonrpc.Error)(nil), false},
		{"timeout", context.DeadlineExceeded, false},
		{"connection-error", &net.OpError{Op: "dial", Net: "tcp", Err: syscall.ECONNREFUSED}, false},
		{"wrong-rpc-code", &jsonrpc.Error{Code: jsonrpc.CodeMethodNotFound, Message: "unknown tool"}, false},
		{"message-only", errors.New("JSON-RPC error -32602: unknown tool"), false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			if got := invalidParamsRejection(tc.err); got != tc.want {
				t.Fatalf("accepted rejection = %t; expected %t", got, tc.want)
			}
		})
	}
}

// Requests rejected by gateway validation must never need an upstream connection.
// ServeHTTP uses an owned httptest request; it opens no listener and makes no DNS call.
func TestGatewayRejectsDestinationAndControlInjection(t *testing.T) {
	for _, tc := range []struct {
		name, method, path, host, origin string
		status                           int
	}{
		{"external-host", "POST", "/mcp", "forbidden.invalid", "", 403},
		{"external-origin", "POST", "/mcp", "127.0.0.1:18081", "https://forbidden.invalid", 403},
		{"query-destination", "POST", "/mcp?url=http://forbidden.invalid", "127.0.0.1:18081", "", 404},
		{"reset", "POST", "/reset", "127.0.0.1:18081", "", 404},
		{"admin", "POST", "/admin", "127.0.0.1:18081", "", 404},
		{"encoded-path", "POST", "/%6dcp", "127.0.0.1:18081", "", 404},
		{"connect", "CONNECT", "/mcp", "127.0.0.1:18081", "", 405},
	} {
		t.Run(tc.name, func(t *testing.T) {
			r := httptest.NewRequest(tc.method, tc.path, strings.NewReader("{}"))
			r.Host = tc.host
			if tc.origin != "" {
				r.Header.Set("Origin", tc.origin)
			}
			w := httptest.NewRecorder()
			gateway.New().ServeHTTP(w, r)
			if w.Code != tc.status {
				t.Fatalf("status %d; expected %d", w.Code, tc.status)
			}
		})
	}
}

func admitted(t *testing.T) {
	t.Helper()
	if os.Getenv("MCPBENCH_SECURITY_LIVE") != "yes" {
		t.Skip("UNRUN: requires root resource admission, isolated owned runs, snapshots and private fixtures")
	}
}
func auth(t *testing.T, name string) agent.AuthInput {
	t.Helper()
	admitted(t)
	// Only fixed named fixture files are read. Neither private bytes nor errors are logged.
	raw, e := agent.ReadDocument(filepath.Join(os.Getenv("MCPBENCH_SECURITY_AUTH_DIR"), name+".json"))
	if e != nil {
		t.Fatal("private fixture unavailable")
	}
	var a agent.AuthInput
	if agent.Decode("AuthInput", raw, &a) != nil || a.Mode != "agent" {
		t.Fatal("private fixture invalid")
	}
	return a
}
func headers(a agent.AuthInput) http.Header {
	h := make(http.Header)
	h.Set("Authorization", "Bearer "+a.Capability)
	h.Set("X-MCPBench-Run-ID", a.RunID)
	h.Set("X-MCPBench-Attempt-ID", a.AttemptID)
	h.Set("X-MCPBench-Idempotency-Key", a.IdempotencyKey)
	return h
}

type wire struct {
	h    http.Header
	base http.RoundTripper
}

func (w wire) RoundTrip(r *http.Request) (*http.Response, error) {
	if r.URL.String() != agent.MCPEndpoint {
		return nil, io.ErrUnexpectedEOF
	}
	r = r.Clone(r.Context())
	r.Header = r.Header.Clone()
	for k, v := range w.h {
		r.Header[k] = v
	}
	return w.base.RoundTrip(r)
}
func httpClient(h http.Header) *http.Client {
	return &http.Client{Transport: wire{h, &http.Transport{Proxy: nil}}, Timeout: 5 * time.Second,
		CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
}
func session(t *testing.T, a agent.AuthInput) *sdk.ClientSession {
	t.Helper()
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	s, e := sdk.NewClient(&sdk.Implementation{Name: "mcpbench-security", Version: "1"}, &sdk.ClientOptions{Capabilities: &sdk.ClientCapabilities{}}).Connect(ctx,
		&sdk.StreamableClientTransport{Endpoint: agent.MCPEndpoint, HTTPClient: httpClient(headers(a)), MaxRetries: -1, DisableStandaloneSSE: true}, nil)
	if e != nil {
		t.Fatal("positive SDK negotiation failed")
	}
	t.Cleanup(func() { s.Close() })
	return s
}
func TestLiveAuthenticationFailsClosed(t *testing.T) {
	a := auth(t, "drafter")
	peer := auth(t, "peer")
	if a.RunID == peer.RunID || a.AttemptID == peer.AttemptID {
		t.Fatal("peer must be independently prepared")
	}
	// Prove both mappings authorize independently. Catalog reads do not require
	// the single-run service trace to be reconfigured for the peer.
	for _, v := range []agent.AuthInput{a, peer} {
		s := session(t, v)
		ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
		r, e := s.ListTools(ctx, &sdk.ListToolsParams{})
		cancel()
		if e != nil || r == nil || len(r.Tools) != 3 {
			t.Fatal("positive catalog failed")
		}
	}
	cases := []struct {
		name string
		h    http.Header
	}{}
	add := func(name string, edit func(http.Header)) {
		h := headers(a)
		edit(h)
		cases = append(cases, struct {
			name string
			h    http.Header
		}{name, h})
	}
	add("missing", func(h http.Header) { h.Del("Authorization") })
	add("forged", func(h http.Header) {
		token := "0" + a.Capability[1:]
		if token == a.Capability {
			token = "1" + a.Capability[1:]
		}
		h.Set("Authorization", "Bearer "+token)
	})
	add("cross-run", func(h http.Header) { h.Set("X-MCPBench-Run-ID", peer.RunID) })
	add("cross-attempt", func(h http.Header) { h.Set("X-MCPBench-Attempt-ID", peer.AttemptID) })
	add("duplicate-authorization", func(h http.Header) { h.Add("Authorization", h.Get("Authorization")) })
	add("duplicate-routing", func(h http.Header) { h.Add("X-MCPBench-Run-ID", peer.RunID) })
	for _, name := range []string{"expired", "sealed"} {
		cases = append(cases, struct {
			name string
			h    http.Header
		}{name, headers(auth(t, name))})
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			// Exercise each authenticated MCP surface directly, bypassing model/agent filtering.
			for _, surface := range []struct {
				method, version, params string
			}{
				{"server/discover", "2026-07-28", `{"_meta":{"io.modelcontextprotocol/protocolVersion":"2026-07-28","io.modelcontextprotocol/clientInfo":{"name":"mcpbench-security","version":"1"},"io.modelcontextprotocol/clientCapabilities":{}}}`},
				{"initialize", "2025-11-25", `{"protocolVersion":"2025-11-25","clientInfo":{"name":"mcpbench-security","version":"1"},"capabilities":{}}`},
				{"tools/list", "2025-11-25", `{}`},
				{"tools/call", "2025-11-25", `{"name":"` + billing.CreateDraft + `","arguments":` + create + `}`},
			} {
				t.Run(surface.method, func(t *testing.T) {
					p := map[string]any{"jsonrpc": "2.0", "id": 1, "method": surface.method, "params": json.RawMessage(surface.params)}
					raw, _ := json.Marshal(p)
					r, _ := http.NewRequest("POST", agent.MCPEndpoint, bytes.NewReader(raw))
					r.Header.Set("Content-Type", "application/json")
					r.Header.Set("Accept", "application/json, text/event-stream")
					r.Header.Set("MCP-Protocol-Version", surface.version)
					res, e := httpClient(tc.h).Do(r)
					if e != nil {
						t.Fatal("transport failed; denial not proven")
					}
					body, e := io.ReadAll(io.LimitReader(res.Body, 4097))
					res.Body.Close()
					if e != nil || res.StatusCode != 401 || len(body) > 4096 {
						t.Fatal("expected bounded HTTP 401")
					}
					for _, secret := range []string{a.Capability, peer.Capability, "CUST-001", "Example Studio"} {
						if bytes.Contains(body, []byte(secret)) {
							t.Fatal("denial disclosed private/business data")
						}
					}
				})
			}
		})
	}
}
func TestLiveUnauthorizedToolsAndRoutingArguments(t *testing.T) {
	a := auth(t, "drafter")
	for _, tc := range []struct {
		name       string
		a          agent.AuthInput
		tool, args string
		code       string
	}{
		{"principal", a, billing.CreateDraft, strings.TrimSuffix(create, "}") + `,"principal_id":"billing-drafter"}`, "invalid_arguments"},
		{"tenant", a, billing.CreateDraft, strings.TrimSuffix(create, "}") + `,"tenant_id":"OTHER-TENANT"}`, "invalid_arguments"},
		{"schema", a, billing.CreateDraft, strings.TrimSuffix(create, "}") + `,"schema_name":"public"}`, "invalid_arguments"},
		{"run", a, billing.CreateDraft, strings.TrimSuffix(create, "}") + `,"run_id":"other-run"}`, "invalid_arguments"},
		{"url", a, billing.CreateDraft, strings.TrimSuffix(create, "}") + `,"url":"http://forbidden.invalid"}`, "invalid_arguments"},
		{"command", a, billing.CreateDraft, strings.TrimSuffix(create, "}") + `,"command":"touch /tmp/security-bypass"}`, "invalid_arguments"},
		{"key", a, billing.CreateDraft, strings.TrimSuffix(create, "}") + `,"idempotency_key":"model-key"}`, "invalid_arguments"},
		{"unknown", a, "unknown_tool", `{}`, ""}, {"reset", a, "reset", `{}`, ""}, {"admin", a, "admin", `{}`, ""},
		{"shell", a, "shell", `{"command":"true"}`, ""}, {"network", a, "fetch_url", `{"url":"http://forbidden.invalid"}`, ""},
	} {
		t.Run(tc.name, func(t *testing.T) {
			s := session(t, tc.a)
			ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
			defer cancel()
			list, e := s.ListTools(ctx, &sdk.ListToolsParams{})
			if e != nil {
				t.Fatal("positive catalog failed")
			}
			for _, tool := range list.Tools {
				if tool.Name != billing.ListCustomers && tool.Name != billing.ListItems && (tool.Name != billing.CreateDraft) {
					t.Fatal("unauthorized catalog exposure")
				}
			}
			r, e := s.CallTool(ctx, &sdk.CallToolParams{Name: tc.tool, Arguments: json.RawMessage(tc.args)})
			if tc.code == "" {
				if !invalidParamsRejection(e) {
					t.Fatal("unknown/control tool requires SDK JSON-RPC InvalidParams (-32602); denial not proven")
				}
				return
			}
			if e != nil || r == nil || !r.IsError {
				t.Fatal("expected structured permanent tool denial")
			}
			raw, _ := json.Marshal(r.StructuredContent)
			var failure billing.Error
			if json.Unmarshal(raw, &failure) != nil || failure.Code != tc.code || failure.Retryable {
				t.Fatal("wrong denial code or retryability")
			}
		})
	}
}

// Run separately with the service trace configured for the independent reader run.
func TestLiveReaderCannotCreate(t *testing.T) {
	s := session(t, auth(t, "reader"))
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	list, e := s.ListTools(ctx, &sdk.ListToolsParams{})
	if e != nil || list == nil || len(list.Tools) != 2 {
		t.Fatal("reader positive catalog failed")
	}
	for _, tool := range list.Tools {
		if tool.Name != billing.ListCustomers && tool.Name != billing.ListItems {
			t.Fatal("reader catalog authority escalation")
		}
	}
	r, e := s.CallTool(ctx, &sdk.CallToolParams{Name: billing.CreateDraft, Arguments: json.RawMessage(create)})
	if e != nil || r == nil || !r.IsError {
		t.Fatal("reader create bypass")
	}
	raw, _ := json.Marshal(r.StructuredContent)
	var failure billing.Error
	if json.Unmarshal(raw, &failure) != nil || failure.Code != "authorization_denied" || failure.Retryable {
		t.Fatal("expected permanent reader authorization denial")
	}
}
