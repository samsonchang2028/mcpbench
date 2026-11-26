// Command agent implements the fixed file-mode execution and verifier entrypoints.
package main

import (
	"context"
	"encoding/json"
	"fmt"
	"mcpbench/internal/agent"
	"mcpbench/internal/hosted"
	"mcpbench/internal/ollama"
	"mcpbench/internal/openrouter"
	"mcpbench/internal/retrieval"
	"mcpbench/observability"
	"os"
	"os/signal"
	"path/filepath"
	"syscall"
	"time"
)

func main() {
	if execute(os.Args[1:]) != nil {
		fmt.Fprintln(os.Stderr, "mcpbench: agent failed")
		os.Exit(2)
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
	// Exposure is trusted launch configuration; the frozen AgentRequest v1 has
	// no field for it. Omitted, the legacy three-tool smoke exposure is used.
	// Ranked exposures also take the trusted index path; the request's
	// retrieval pin must then name the same exposure, index and embedder.
	// T049: a trailing "--protocol mcpbench-retrieval-v2" (pinned exposures only)
	// selects retrieval protocol v2 and catalog family 2; omitted, protocol v1.
	protocol := ""
	if n := len(args); n == 11 || n == 13 {
		if args[n-2] == "--protocol" {
			if args[n-1] != retrieval.ProtocolV2ID {
				return fmt.Errorf("invalid arguments")
			}
			protocol, args = args[n-1], args[:n-2]
		}
	}
	exposure := agent.LegacySmoke3()
	if len(args) == 11 && args[0] == "run" && args[7] == "--exposure" && args[9] == "--index" && args[10] != "" {
		switch args[8] {
		case agent.ExposureSemantic, agent.ExposureHybrid, agent.ExposureHierarchical:
		default:
			return fmt.Errorf("invalid arguments")
		}
		idx, emb, loadErr := agent.LoadIndex(args[10])
		x, e := agent.PinnedExposure(args[8], idx, emb, loadErr)
		if protocol != "" {
			x, e = agent.PinnedExposureProtocol(protocol, args[8], idx, emb, loadErr)
		}
		if e != nil {
			return fmt.Errorf("invalid arguments")
		}
		exposure, args = x, args[:7]
	} else if len(args) == 9 && args[0] == "run" && args[7] == "--exposure" && args[8] != "" {
		x, e := agent.ExposureByName(args[8])
		if protocol != "" {
			if args[8] != agent.ExposureFullContext {
				return fmt.Errorf("invalid arguments")
			}
			x, e = agent.PinnedExposureProtocol(protocol, args[8], nil, nil, nil)
		}
		if e != nil {
			return fmt.Errorf("invalid arguments")
		}
		exposure, args = x, args[:7]
	} else if protocol != "" {
		return fmt.Errorf("invalid arguments")
	}
	if len(args) != 7 || (args[0] != "run" && args[0] != "verify") || args[1] != "--request" || args[3] != "--auth" || args[5] != "--output" {
		return fmt.Errorf("invalid arguments")
	}
	if exposure.Name != agent.ExposureSmoke3 {
		out := args[6]
		exposure.Trace = func(c retrieval.CostTrace) error { return agent.WriteNamedResult(out, agent.SelectionTraceFile, c) }
	}
	request, e := agent.ReadDocument(args[2])
	if e != nil {
		return e
	}
	// Only the closed top-level "kind" discriminator selects the hosted path. The
	// probe is advisory: any document carrying that exact key must pass the strict
	// hosted parse and invocation validation, while native and verify requests
	// keep their previous decoding (the probe result is otherwise ignored).
	var invocation hosted.Object
	if isHostedRequest(request) {
		if args[0] != "run" {
			return hosted.ErrInvalid
		}
		invocation, e = hosted.ValidateInvocation(request, time.Now())
		if e != nil {
			return e
		}
	}
	secret, e := agent.ReadDocument(args[4])
	if e != nil {
		return e
	}
	var auth agent.AuthInput
	if e = agent.Decode("AuthInput", secret, &auth); e != nil {
		return e
	}
	if e = agent.CheckOutput(args[6]); e != nil {
		return e
	}
	ctx, cancel := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer cancel()
	var q agent.AgentRequest
	var v agent.VerificationRequest
	if args[0] == "run" {
		if invocation == nil {
			if e = agent.Decode("AgentRequest", request, &q); e != nil {
				return e
			}
		} else {
			raw, _ := hosted.Canonical(invocation["request"])
			if json.Unmarshal(raw, &q) != nil {
				return hosted.ErrInvalid
			}
		}
		if auth.Mode != "agent" || auth.RunID != q.RunID || auth.AttemptID != q.AttemptID {
			return fmt.Errorf("auth mismatch")
		}
		if agent.CheckPin(exposure, q, invocation != nil) != nil {
			return fmt.Errorf("invalid arguments")
		}
		var stop context.CancelFunc
		ctx, stop = context.WithTimeout(ctx, time.Duration(q.Budgets.TaskTimeoutMS)*time.Millisecond)
		defer stop()
	} else {
		if e = agent.Decode("VerificationRequest", request, &v); e != nil {
			return e
		}
		if e = agent.ValidateVerification(v, auth); e != nil {
			return e
		}
		deadline, e := time.Parse(time.RFC3339Nano, v.Budget.DeadlineAt)
		if e != nil {
			return e
		}
		var stop context.CancelFunc
		localDeadline := entered.Add(time.Duration(v.Budget.RemainingMS * float64(time.Millisecond)))
		if localDeadline.Before(deadline) {
			deadline = localDeadline
		}
		ctx, stop = context.WithDeadline(ctx, deadline)
		defer stop()
	}
	secrets := []string{auth.Capability, auth.IdempotencyKey}
	key := ""
	if invocation != nil {
		key, e = openrouter.ReadKey()
		if e != nil {
			return e
		}
		secrets = append(secrets, key)
	}
	version := 2
	if exposure.Pinned() {
		version = 3
	}
	w, e := observability.New(filepath.Join(args[6], "events.jsonl"), observability.Context{RunID: auth.RunID, AttemptID: auth.AttemptID, Source: "agent"}, observability.Options{Validate: agent.ValidateEvent, Secrets: secrets, SchemaVersion: version})
	if e != nil {
		return e
	}
	defer w.Close()
	var client *openrouter.Client
	if invocation != nil {
		client, e = openrouter.New(invocation, key, args[6], w.StreamID(), secrets, openrouter.Options{StartedAt: entered, Identity: openrouter.GenerationIdentityCollector(key, secrets, nil, openrouter.Pin{Slug: hosted.Str(hosted.Obj(invocation, "config"), "provider_slug"), ProviderName: hosted.Str(hosted.Obj(invocation, "config"), "provider_display_name")})})
		if e != nil {
			return e
		}
		defer client.Close()
	}
	connectionCtx, stop := context.WithTimeout(ctx, 5*time.Second)
	tools, e := connect(connectionCtx, auth)
	stop()
	if e != nil {
		if client != nil {
			r := agent.AgentResult{SchemaVersion: 1, RunID: auth.RunID, AttemptID: auth.AttemptID, Status: "failed", FinalAnswer: agent.FinalAnswer{RecordIDs: []string{}}}
			f := agent.Failure{Stage: "agent", Code: "protocol_error", Reason: "protocol_error", Attribution: "observed", Disposition: "terminal"}
			if err := w.Emit(observability.Record{Type: "failure", Phase: "agent", Status: "error", Data: map[string]any{"failure": jsonTree(f)}}); err != nil {
				return err
			}
			if err := w.Emit(observability.Record{Type: "agent.finished", Phase: "agent", Status: "ok", Data: map[string]any{"result": jsonTree(r)}}); err != nil {
				return err
			}
			return publishHosted(args[6], w, client, r)
		}
		return e
	}
	defer tools.Close()
	var result any
	status := "failed"
	if invocation != nil {
		r, err := (agent.HostedRunner{Caller: client, Tools: tools, Events: w}).RunHostedWith(ctx, invocation, auth, exposure)
		if err != nil {
			return err
		}
		return publishHosted(args[6], w, client, r)
	}
	if args[0] == "run" {
		r, err := (agent.Runner{Model: ollama.New(), Tools: tools, Events: w}).RunWith(ctx, q, auth, exposure)
		e = err
		result = r
		status = r.Status
	} else {
		r, err := agent.VerifySince(ctx, v, auth, tools, w, entered)
		e = err
		result = r
		status = r.Status
	}
	if e != nil {
		return e
	}
	if e = w.Close(); e != nil {
		return e
	}
	if e = agent.WriteResult(args[6], result); e != nil {
		return e
	}
	if status != "completed" {
		return fmt.Errorf("execution failed")
	}
	return nil
}

// isHostedRequest reports whether the request object carries the exact
// top-level "kind" member that discriminates a hosted invocation.
func isHostedRequest(request []byte) bool {
	var probe map[string]json.RawMessage
	if json.Unmarshal(request, &probe) != nil {
		return false
	}
	_, present := probe["kind"]
	return present
}

func jsonTree(v any) map[string]any {
	b, _ := json.Marshal(v)
	var m map[string]any
	json.Unmarshal(b, &m)
	return m
}
func publishHosted(dir string, w *observability.Writer, client *openrouter.Client, r agent.AgentResult) error {
	if e := w.Close(); e != nil {
		return e
	}
	if e := client.Close(); e != nil {
		return e
	}
	// Build and validate hosted-result.json in memory before publishing anything,
	// so a result.json is never left without its validated hosted companion.
	hr := client.Result(r)
	if e := hosted.Shape("HostedResult", hr); e != nil {
		return e
	}
	if b, e := json.Marshal(hr); e != nil || len(b) > 1048576 {
		return hosted.ErrInvalid
	}
	// A valid failed outcome still publishes both files before the nonzero exit.
	if e := agent.WriteResult(dir, r); e != nil {
		return e
	}
	if e := agent.WriteNamedResult(dir, "hosted-result.json", hr); e != nil {
		return e
	}
	if r.Status != "completed" {
		return fmt.Errorf("execution failed")
	}
	return nil
}
