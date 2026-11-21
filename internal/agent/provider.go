package agent

import (
	"context"
	"encoding/json"
	"mcpbench/internal/hosted"
	"mcpbench/internal/ollama"
	"mcpbench/observability"
	"time"
)

// Conversation types retain native source compatibility. Providers translate
// them into their own wire; local model settings are never hosted settings.
type Message = ollama.Message
type ModelTool = ollama.Tool
type Reply = ollama.Response
type Call struct {
	Messages []Message
	Tools    []ModelTool
	CallID   string
	Retry    bool
	// Standalone marks a call outside the agent conversation (the routing
	// call): providers must not carry its private state into later turns.
	Standalone bool
}
type Caller interface {
	Complete(context.Context, Call) (Reply, error)
}

// NotDispatched marks a proven refusal before durable call intent or HTTP.
// Journal failures and dispatched requests with unknown replies never use it.
type NotDispatched interface {
	error
	NotDispatched() bool
}

// ChargedTransient is implemented only after authenticated charge observation.
type ChargedTransient interface {
	error
	ChargedTransient() bool
}

// ContextOverflow marks a pre-dispatch refusal because the provider's proven
// input bound exceeds its context limit. It maps to the native context_overflow.
type ContextOverflow interface {
	error
	ContextOverflow() bool
}
type nativeAdapter struct {
	model   Model
	config  ModelConfig
	budgets Budgets
}

func (n nativeAdapter) Complete(ctx context.Context, c Call) (Reply, error) {
	q := ollama.Request{Model: n.config.Tag, Messages: c.Messages, Tools: c.Tools, Options: map[string]any{"num_ctx": n.budgets.ContextTokens, "num_predict": n.budgets.OutputTokens, "temperature": n.config.Temperature}, Think: n.config.Think, KeepAlive: n.config.KeepAlive}
	if n.config.Seed != nil {
		q.Options["seed"] = *n.config.Seed
	}
	return n.model.Chat(ctx, q)
}

// RunHosted accepts only a complete validated invocation. Its shared loop has no
// local model identity and emits no local model telemetry.
type HostedRunner struct {
	Caller Caller
	Tools  Tools
	Events *observability.Writer
}

func (r HostedRunner) RunHosted(ctx context.Context, invocation hosted.Object, a AuthInput) (AgentResult, error) {
	return r.RunHostedWith(ctx, invocation, a, LegacySmoke3())
}

// RunHostedWith runs a hosted invocation with an explicit trusted exposure.
func (r HostedRunner) RunHostedWith(ctx context.Context, invocation hosted.Object, a AuthInput, x Exposure) (AgentResult, error) {
	b, e := hosted.Canonical(invocation)
	if e != nil {
		return AgentResult{}, invalid
	}
	v, e := hosted.ValidateInvocation(b, time.Now())
	if e != nil {
		return AgentResult{}, invalid
	}
	var q AgentRequest
	raw, _ := json.Marshal(v["request"])
	if json.Unmarshal(raw, &q) != nil || r.Caller == nil {
		return AgentResult{}, invalid
	}
	return (Runner{Tools: r.Tools, Events: r.Events}).run(ctx, q, a, true, r.Caller, x)
}
