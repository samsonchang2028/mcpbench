package main

import (
	"context"
	"encoding/json"
	"mcpbench/internal/agent"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func TestEntrypointFailsBeforeNetwork(t *testing.T) {
	for _, args := range [][]string{nil, {"run"}, {"other", "--request", "x", "--auth", "y", "--output", "z"}, {"run", "--auth", "x", "--request", "y", "--output", "z"}} {
		if execute(args) == nil {
			t.Fatal("accepted invalid fixed arguments")
		}
	}
	dir := t.TempDir()
	request := filepath.Join(dir, "request.json")
	auth := filepath.Join(dir, "auth.json")
	output := filepath.Join(dir, "output")
	if e := os.Mkdir(output, 0700); e != nil {
		t.Fatal(e)
	}
	if e := os.WriteFile(request, []byte(`{"schema_version":1,"schema_version":1}`), 0600); e != nil {
		t.Fatal(e)
	}
	if e := os.WriteFile(auth, []byte(`{}`), 0600); e != nil {
		t.Fatal(e)
	}
	if execute([]string{"run", "--request", request, "--auth", auth, "--output", output}) == nil {
		t.Fatal("accepted invalid documents")
	}
	entries, _ := os.ReadDir(output)
	if len(entries) != 0 {
		t.Fatal("invalid input published artifacts")
	}
}

// The connector is an owned fake: no MCP or model service is contacted.
type startupTools struct {
	results []agent.ToolResult
	calls   int
}

func (s *startupTools) List(context.Context) ([]agent.Tool, error) { panic("verify must not discover") }
func (s *startupTools) Close() error                               { return nil }
func (s *startupTools) Call(ctx context.Context, name string, args json.RawMessage) (agent.ToolResult, error) {
	if ctx.Err() != nil {
		return agent.ToolResult{}, ctx.Err()
	}
	s.calls++
	r := s.results[0]
	s.results = s.results[1:]
	return r, nil
}

func TestVerifierStartupConsumesAndCapsBudget(t *testing.T) {
	for _, tc := range []struct {
		name            string
		remaining, wall time.Duration
		exhaust         bool
	}{
		{"startup-charged", time.Second, 29 * time.Second, false},
		{"remaining-exhausted", 50 * time.Millisecond, 29 * time.Second, true},
		{"wall-exhausted", time.Second, 50 * time.Millisecond, true},
	} {
		t.Run(tc.name, func(t *testing.T) {
			b, e := os.ReadFile("../../contracts/v1/verification-request.example.json")
			if e != nil {
				t.Fatal(e)
			}
			var q agent.VerificationRequest
			if e = json.Unmarshal(b, &q); e != nil {
				t.Fatal(e)
			}
			now := time.Now().UTC()
			deadline := now.Add(tc.wall)
			q.Budget.StartedAt = deadline.Add(-30 * time.Second).Format("2006-01-02T15:04:05.000000Z")
			q.Budget.DeadlineAt = deadline.Format("2006-01-02T15:04:05.000000Z")
			q.Budget.RemainingMS = float64(tc.remaining / time.Millisecond)
			q.Budget.ElapsedMS = 30000 - q.Budget.RemainingMS
			q.Budget.OperationTimeoutMS = q.Budget.RemainingMS
			a := agent.AuthInput{SchemaVersion: 1, RunID: q.RunID, AttemptID: q.AttemptID, Mode: "verify", Capability: strings.Repeat("a", 64), IdempotencyKey: q.IdempotencyKey}
			if e = agent.ValidateVerification(q, a); e != nil {
				t.Fatal(e)
			}
			dir := t.TempDir()
			request, auth, output := filepath.Join(dir, "request.json"), filepath.Join(dir, "auth.json"), filepath.Join(dir, "output")
			if e = os.Mkdir(output, 0700); e != nil {
				t.Fatal(e)
			}
			for path, value := range map[string]any{request: q, auth: a} {
				b, e := json.Marshal(value)
				if e != nil {
					t.Fatal(e)
				}
				if e = os.WriteFile(path, b, 0600); e != nil {
					t.Fatal(e)
				}
			}
			b, e = os.ReadFile("../../contracts/v1/verifier-result.example.json")
			if e != nil {
				t.Fatal(e)
			}
			var sample agent.VerifierResult
			if e = json.Unmarshal(b, &sample); e != nil {
				t.Fatal(e)
			}
			tools := &startupTools{results: []agent.ToolResult{*sample.Checks[0].ToolResult, *sample.Checks[1].ToolResult}}
			var startup time.Duration
			e = executeWithConnector([]string{"verify", "--request", request, "--auth", auth, "--output", output}, func(ctx context.Context, _ agent.AuthInput) (toolConnection, error) {
				start := time.Now()
				capAt, ok := ctx.Deadline()
				if !ok || capAt.After(start.Add(tc.remaining)) || capAt.After(deadline) {
					t.Fatal("connection escaped remaining/deadline cap")
				}
				if tc.exhaust {
					<-ctx.Done()
				} else {
					time.Sleep(80 * time.Millisecond)
				}
				startup = time.Since(start)
				return tools, nil
			})
			if (e != nil) != tc.exhaust {
				t.Fatalf("execution error=%v", e)
			}
			b, e = os.ReadFile(filepath.Join(output, "result.json"))
			if e != nil {
				t.Fatal(e)
			}
			var result agent.VerifierResult
			if e = json.Unmarshal(b, &result); e != nil {
				t.Fatal(e)
			}
			if result.Budget.ElapsedMS < q.Budget.ElapsedMS+float64(startup.Microseconds())/1000 {
				t.Fatalf("startup cost lost: %+v, cost=%v", result.Budget, startup)
			}
			if tc.exhaust {
				if tools.calls != 0 || result.Calls != 0 || result.Status != "timeout" {
					t.Fatalf("work after budget exhaustion: %+v", result)
				}
			} else if tools.calls != 2 || result.Status != "completed" {
				t.Fatalf("unexpected result: %+v", result)
			}
			// Validate startup-expired results and their pre-call failure trace with
			// the real Python contract, including the budget observation semantics.
			python := os.Getenv("MCPBENCH_TEST_PYTHON")
			if python == "" {
				t.Fatal("MCPBENCH_TEST_PYTHON required")
			}
			ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
			defer cancel()
			cmd := exec.CommandContext(ctx, python, "-c", `import sys
from pathlib import Path
from contracts.validate import load_bytes,validate,validate_event_stream
p=Path(sys.argv[1])
validate("VerifierResult",load_bytes((p/"result.json").read_bytes()))
es=[load_bytes(x) for x in (p/"events.jsonl").read_bytes().splitlines()]
for e in es: validate("Event",e)
validate_event_stream(es)
`, output)
			cmd.Dir = "../.."
			if out, e := cmd.CombinedOutput(); e != nil {
				t.Fatalf("startup artifact parity: %v %s", e, out)
			}
		})
	}
}

func TestHostedDiscriminatorFailsBeforeConnection(t *testing.T) {
	for _, body := range []string{`{"schema_version":1,"kind":"unknown"}`, `{"schema_version":2,"kind":"mcpbench.hosted-invocation"}`, `{"schema_version":1,"kind":"mcpbench.hosted-invocation"}`, `{"schema_version":1,"config_hash":"bad","budgets":{}}`} {
		dir := t.TempDir()
		request := filepath.Join(dir, "request.json")
		auth := filepath.Join(dir, "auth.json")
		out := filepath.Join(dir, "out")
		os.Mkdir(out, 0700)
		os.WriteFile(request, []byte(body), 0600)
		os.WriteFile(auth, []byte(`{}`), 0600)
		n := 0
		connector := func(context.Context, agent.AuthInput) (toolConnection, error) { n++; return nil, nil }
		for _, mode := range []string{"run", "verify"} {
			if e := executeWithConnector([]string{mode, "--request", request, "--auth", auth, "--output", out}, connector); e == nil {
				t.Fatal("accepted malformed hosted dispatch")
			}
		}
		if n != 0 {
			t.Fatal("connected before input validation")
		}
		entries, _ := os.ReadDir(out)
		if len(entries) != 0 {
			t.Fatal("published invalid input")
		}
	}
}

// exposureTools lists the ten catalog tools with one oversized schema so the
// native pre-dispatch byte bound fails before any model call or network use.
type exposureTools struct{ calls int }

func (f *exposureTools) List(context.Context) ([]agent.Tool, error) {
	b, e := os.ReadFile("../../contracts/v1/catalog.json")
	if e != nil {
		return nil, e
	}
	var c struct {
		Tools []struct{ Name, Description string } `json:"tools"`
	}
	json.Unmarshal(b, &c)
	out := []agent.Tool{}
	for _, t := range c.Tools {
		out = append(out, agent.Tool{Name: t.Name, Description: t.Description, InputSchema: map[string]any{"type": "object", "description": strings.Repeat("x", 6000)}})
	}
	return out, nil
}
func (f *exposureTools) Call(context.Context, string, json.RawMessage) (agent.ToolResult, error) {
	f.calls++
	return agent.ToolResult{}, nil
}
func (f *exposureTools) Close() error { return nil }

func TestExposureFlag(t *testing.T) {
	setup := func(t *testing.T) (string, string, string) {
		dir := t.TempDir()
		request, auth, out := filepath.Join(dir, "request.json"), filepath.Join(dir, "auth.json"), filepath.Join(dir, "out")
		os.Mkdir(out, 0700)
		b, e := os.ReadFile("../../contracts/v1/agent-request.example.json")
		if e != nil {
			t.Fatal(e)
		}
		os.WriteFile(request, b, 0600)
		var q agent.AgentRequest
		json.Unmarshal(b, &q)
		a, _ := json.Marshal(agent.AuthInput{SchemaVersion: 1, RunID: q.RunID, AttemptID: q.AttemptID, Mode: "agent", Capability: strings.Repeat("a", 64), IdempotencyKey: "idem-test-one"})
		os.WriteFile(auth, a, 0600)
		return request, auth, out
	}
	for _, bad := range [][]string{{"--exposure", "full_context"}, {"--exposure", ""}, {"--strategy", "full_context_ten"}} {
		request, auth, out := setup(t)
		n := 0
		connector := func(context.Context, agent.AuthInput) (toolConnection, error) { n++; return nil, os.ErrNotExist }
		for _, mode := range []string{"run", "verify"} {
			if executeWithConnector(append([]string{mode, "--request", request, "--auth", auth, "--output", out}, bad...), connector) == nil || n != 0 {
				t.Fatalf("accepted %v", bad)
			}
		}
	}
	request, auth, out := setup(t)
	f := &exposureTools{}
	connector := func(context.Context, agent.AuthInput) (toolConnection, error) { return f, nil }
	if executeWithConnector([]string{"run", "--request", request, "--auth", auth, "--output", out, "--exposure", agent.ExposureFullContextTen}, connector) == nil {
		t.Fatal("oversized exposure completed")
	}
	b, e := os.ReadFile(filepath.Join(out, agent.SelectionTraceFile))
	if e != nil || f.calls != 0 {
		t.Fatalf("selection trace not published: %v", e)
	}
	var trace struct {
		Strategy   string   `json:"strategy"`
		ExposedIDs []string `json:"exposed_ids"`
	}
	if json.Unmarshal(b, &trace) != nil || trace.Strategy != "full_context" || len(trace.ExposedIDs) != 10 || trace.ExposedIDs[0] != "billing_create_draft_invoice" {
		t.Fatalf("trace %s", b)
	}
	events, _ := os.ReadFile(filepath.Join(out, "events.jsonl"))
	if !strings.Contains(string(events), `"context_overflow"`) || strings.Contains(string(events), "model.started") {
		t.Fatal("expected pre-dispatch context_overflow")
	}
}

func TestPinnedExposureFlags(t *testing.T) {
	setup := func(t *testing.T, example string) (string, string, string) {
		dir := t.TempDir()
		request, auth, out := filepath.Join(dir, "request.json"), filepath.Join(dir, "auth.json"), filepath.Join(dir, "out")
		os.Mkdir(out, 0700)
		b, e := os.ReadFile(example)
		if e != nil {
			t.Fatal(e)
		}
		os.WriteFile(request, b, 0600)
		var q struct {
			RunID     string `json:"run_id"`
			AttemptID string `json:"attempt_id"`
		}
		json.Unmarshal(b, &q)
		a, _ := json.Marshal(agent.AuthInput{SchemaVersion: 1, RunID: q.RunID, AttemptID: q.AttemptID, Mode: "agent", Capability: strings.Repeat("a", 64), IdempotencyKey: "idem-test-one"})
		os.WriteFile(auth, a, 0600)
		return request, auth, out
	}
	devIndex := "../../catalog/v1/ten-tool.dev-index.json"
	v2DevIndex := "../../catalog/scaled-v2/100.dev-index.json"
	v1, v3 := "../../contracts/v1/agent-request.example.json", "../../contracts/v3/agent-request.example.json"
	for _, tc := range []struct {
		example string
		flags   []string
	}{
		{v3, []string{"--exposure", agent.ExposureSemantic}},
		{v3, []string{"--exposure", agent.ExposureSemantic, "--index", ""}},
		{v3, []string{"--exposure", agent.ExposureSmoke3, "--index", devIndex}},
		{v3, []string{"--exposure", agent.ExposureFullContext, "--index", devIndex}},
		{v3, []string{"--exposure", agent.ExposureHybrid, "--index", devIndex}},
		{v3, []string{"--index", devIndex, "--exposure", agent.ExposureSemantic}},
		{v1, []string{"--exposure", agent.ExposureSemantic, "--index", devIndex}},
		{v3, nil},
		// T049 --protocol: only v2, only after a pinned exposure, index of the same protocol.
		{v3, []string{"--exposure", agent.ExposureHybrid, "--index", devIndex, "--protocol", "mcpbench-retrieval-v2"}},
		{v3, []string{"--exposure", agent.ExposureHybrid, "--index", v2DevIndex, "--protocol", "mcpbench-retrieval-v1"}},
		{v3, []string{"--exposure", agent.ExposureHybrid, "--index", v2DevIndex}},
		{v3, []string{"--protocol", "mcpbench-retrieval-v2", "--exposure", agent.ExposureHybrid, "--index", v2DevIndex}},
		{v3, []string{"--exposure", agent.ExposureSmoke3, "--protocol", "mcpbench-retrieval-v2"}},
		{v3, []string{"--exposure", agent.ExposureFullContextTen, "--protocol", "mcpbench-retrieval-v2"}},
		{v3, []string{"--protocol", "mcpbench-retrieval-v2"}},
	} {
		request, auth, out := setup(t, tc.example)
		n := 0
		connector := func(context.Context, agent.AuthInput) (toolConnection, error) { n++; return nil, os.ErrNotExist }
		if executeWithConnector(append([]string{"run", "--request", request, "--auth", auth, "--output", out}, tc.flags...), connector) == nil || n != 0 {
			t.Fatalf("accepted %s %v", tc.example, tc.flags)
		}
	}
	// A missing index is the run's recorded retrieval failure, on a v3 stream,
	// before any model call.
	request, auth, out := setup(t, v3)
	f := &exposureTools{}
	connector := func(context.Context, agent.AuthInput) (toolConnection, error) { return f, nil }
	if e := executeWithConnector([]string{"run", "--request", request, "--auth", auth, "--output", out, "--exposure", agent.ExposureSemantic, "--index", filepath.Join(t.TempDir(), "absent.json")}, connector); e == nil {
		t.Fatal("failed run reported success")
	}
	events, _ := os.ReadFile(filepath.Join(out, "events.jsonl"))
	if !strings.Contains(string(events), `"retrieval_unavailable"`) || strings.Contains(string(events), "model.started") || strings.Contains(string(events), `"schema_version":2`) || f.calls != 0 {
		t.Fatalf("events %s", events)
	}
}
