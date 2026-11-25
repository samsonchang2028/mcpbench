package openrouter

import (
	"context"
	"errors"
	"fmt"
	"io"
	"mcpbench/internal/agent"
	"net/http"
	"strings"
	"testing"
	"time"
)

// replyWithReasoning is a charged success whose private reasoning is n bytes,
// returned twice (reasoning and reasoning_details) as OpenRouter does.
func replyWithReasoning(model string, n, completion int) string {
	text := strings.Repeat("r", n)
	return fmt.Sprintf(`{"id":"gen-reasoning","model":%q,"choices":[{"message":{"role":"assistant","content":"done","reasoning":%q,"reasoning_details":[{"type":"reasoning.text","text":%q}]}}],"usage":{"cost":2.2e-7,"prompt_tokens":100,"completion_tokens":%d,"total_tokens":%d,"completion_tokens_details":{"reasoning_tokens":%d},"prompt_tokens_details":{"cached_tokens":0,"cache_write_tokens":0}}}`, model, text, text, completion, 100+completion, completion-100)
}

func staticReply(status int, body string) roundTrip {
	return roundTrip(func(r *http.Request) (*http.Response, error) {
		return &http.Response{StatusCode: status, Body: io.NopCloser(strings.NewReader(body)), Header: http.Header{}}, nil
	})
}

func TestReasoningCapScalesWithProfile(t *testing.T) {
	// P2: ~12 KB of reasoning in both fields (~24 KB private) is a valid reply.
	c, e := New(p2Invocation(t), "fictional-test-key", t.TempDir(), "00000000-0000-4000-8000-000000000001", nil, Options{Identity: gemmaIdentity, Transport: staticReply(200, replyWithReasoning("google/gemma-4-31b-it", 12000, 3500))})
	if e != nil {
		t.Fatal(e)
	}
	defer c.Close()
	if _, e = c.Complete(context.Background(), fixedCall(t)); e != nil || c.usage[0]["status"] != "success" {
		t.Fatalf("P2 12 KB reasoning: error=%v status=%v", e, c.usage[0]["status"])
	}
	// P2 above 16*4096 = 65536 private bytes is still refused.
	c3, e := New(p2Invocation(t), "fictional-test-key", t.TempDir(), "00000000-0000-4000-8000-000000000001", nil, Options{Identity: gemmaIdentity, Transport: staticReply(200, replyWithReasoning("google/gemma-4-31b-it", 33000, 3500))})
	if e != nil {
		t.Fatal(e)
	}
	defer c3.Close()
	c3.Complete(context.Background(), fixedCall(t))
	if c3.usage[0]["status"] != "failure" {
		t.Fatal("P2 reasoning cap missing")
	}
	// P1 is unchanged: the same private reasoning exceeds its 16384-byte cap ...
	c1, e := New(invocation(t), "fictional-test-key", t.TempDir(), "00000000-0000-4000-8000-000000000001", nil, Options{Identity: identity, Transport: staticReply(200, replyWithReasoning("openai/gpt-oss-20b", 12000, 900))})
	if e != nil {
		t.Fatal(e)
	}
	defer c1.Close()
	c1.Complete(context.Background(), fixedCall(t))
	if c1.usage[0]["status"] != "failure" || c1.usage[0]["error_kind"] != "permanent" {
		t.Fatalf("P1 cap changed: %v %v", c1.usage[0]["status"], c1.usage[0]["error_kind"])
	}
	// ... and 8 KB twice (under 16384) still succeeds.
	c2, e := New(invocation(t), "fictional-test-key", t.TempDir(), "00000000-0000-4000-8000-000000000001", nil, Options{Identity: identity, Transport: staticReply(200, replyWithReasoning("openai/gpt-oss-20b", 8000, 900))})
	if e != nil {
		t.Fatal(e)
	}
	defer c2.Close()
	if _, e = c2.Complete(context.Background(), fixedCall(t)); e != nil {
		t.Fatal("P1 8 KB reasoning", e)
	}
}

const contextLength400 = `{"error":{"code":400,"message":"This endpoint's maximum context length is 262144 tokens. However, you requested about 270001 tokens (266001 of text input, 4000 of tool input, 4096 in the output). Please reduce the length of either one."}}`

func TestP2ProviderContextLength400IsContextOverflow(t *testing.T) {
	for name, tc := range map[string]struct {
		p2       bool
		status   int
		body     string
		overflow bool
	}{
		"p2-context-400": {true, 400, contextLength400, true},
		"p2-other-400":   {true, 400, `{"error":{"code":400,"message":"Invalid tool schema"}}`, false},
		"p2-context-500": {true, 500, contextLength400, false},
		"p1-context-400": {false, 400, contextLength400, false},
		"p2-unparseable": {true, 400, `maximum context length`, false},
	} {
		t.Run(name, func(t *testing.T) {
			inv, id := invocation(t), identity
			if tc.p2 {
				inv, id = p2Invocation(t), gemmaIdentity
			}
			c, e := New(inv, "fictional-test-key", t.TempDir(), "00000000-0000-4000-8000-000000000001", nil, Options{Identity: id, Transport: staticReply(tc.status, tc.body), Diagnostics: io.Discard})
			if e != nil {
				t.Fatal(e)
			}
			defer c.Close()
			_, e = c.Complete(context.Background(), fixedCall(t))
			var co interface{ ContextOverflow() bool }
			var nd interface{ NotDispatched() bool }
			got := errors.As(e, &co) && co.ContextOverflow()
			if got != tc.overflow || e == nil || errors.As(e, &nd) {
				t.Fatalf("overflow=%v error=%v", got, e)
			}
			// Settlement evidence is unchanged: no charge, so the grant stays held.
			if u := c.usage[0]; u["cost_nano_usd"] != nil || u["status"] == "success" || !c.stopped {
				t.Fatalf("usage %v stopped %v", u, c.stopped)
			}
			if r := c.Result(agent.AgentResult{}); r["comparison_valid"] != false {
				t.Fatal("overflowed attempt claims comparison")
			}
		})
	}
}

func TestModelTimeoutFollowsProfile(t *testing.T) {
	p1, _ := client(t, invocation(t), nil)
	p2, _ := client(t, p2Invocation(t), nil)
	if p1.http.Timeout != 120*time.Second || p1.profile.TaskTimeoutMS != 300000 {
		t.Fatalf("P1 timeouts changed: %v %d", p1.http.Timeout, p1.profile.TaskTimeoutMS)
	}
	if p2.http.Timeout != 300*time.Second || p2.profile.ModelTimeoutMS != 300000 || p2.profile.TaskTimeoutMS != 300000 {
		t.Fatalf("P2 timeouts: %v %+v", p2.http.Timeout, p2.profile)
	}
	if tr, ok := p1.http.Transport.(*http.Transport); !ok || tr.ResponseHeaderTimeout != 120*time.Second {
		t.Fatal("P1 header timeout changed")
	}
	if tr, ok := p2.http.Transport.(*http.Transport); !ok || tr.ResponseHeaderTimeout != 300*time.Second {
		t.Fatal("P2 header timeout")
	}
}
