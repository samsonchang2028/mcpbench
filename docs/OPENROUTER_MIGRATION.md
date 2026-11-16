# OpenRouter migration — approved direction, implementation pending

Decision date: 2026-11-15. The user confirmed this direction after the planning
interview. This amendment supersedes native-Qwen-first requirements in older
planning prose. TASK_GRAPH.md owns task statuses and dependencies. Approval of
this plan does not authorize runtime work or clear existing P0/P1 findings.

## Scope and first delivery

Use **`openai/gpt-oss-20b` through OpenRouter** as the first live model. Sonnet 4.6
is deferred. Native Ollama remains untouched and optional, explicitly selected
for a separate experiment; never automatically switch model, provider or backend.
No local model pull or inference is part of this migration.

Preserve the research question and all four strategies: full context, semantic
top-k, hybrid, and hierarchical. First prove the existing three-tool draft invoice
with full context, then collect a small repeated development baseline, then extend
to ten executable tools and the remaining DAG. No retrieval engines before their
existing baseline/protocol gates. Go owns the agent and MCP server; Python owns
independent database-state grading, reset and results. V1 retains JSONL, run IDs,
immutable artifacts, integer-cent billing and idempotency. OpenTelemetry, Jaeger
and the dashboard remain outside v1.

First presentation: task → tool calls → persisted fictional draft → independent
verdict → observed latency, tokens and cost. Scripted success is not live success;
correct state with invalid telemetry is not a valid benchmark comparison.

The user owns charts in Altair or their chosen library. T045 supplies documented
CSV/JSON exports and examples of field interpretation, not charts, notebooks or
a dashboard. Keep `analysis/notebooks/` and user chart files exclusively user-owned
unless separately assigned. Retain failures and missing observations in exports.

## Architecture and trust boundary

```mermaid
flowchart LR
    L[Trusted launcher] --> E[Python evaluator]
    L --> A[Go agent]
    A -->|HTTPS model request / tool suggestions| O[OpenRouter / pinned GPT-OSS-20B provider]
    A -->|fixed loopback endpoint| G[MCP gateway]
    G --> M[Go billing MCP]
    M --> P[(Private PostgreSQL)]
    E --> P
    E --> R[Local artifacts / sanitized exports]
```

Add a narrow hosted-model adapter, preserving validated local MCP dispatch. This
is not a base-URL-only change: Ollama-specific request/response types, token
accounting, model identity, errors and launch contracts must be reconciled first.
Existing source remains an Ollama implementation until T042–T044 pass.

Only the Go model adapter sends authorized fictional prompts, schemas and tool
results to the fixed OpenRouter HTTPS endpoint. Tool calls returned by the model
are suggestions; local validation, server ACLs and trusted routing still apply.
Enable no provider-native web, shell, remote MCP, plugins or arbitrary URL tools.
Keep MCP/DB/evaluator topology and the approved loopback gateway. Retain the
agent's existing host-network residual risk explicitly; endpoint validation is
not OS egress confinement. This amendment authorizes no firewall, host network,
Ollama configuration or existing-service changes.

Use a dedicated project API key with an initial **$10 aggregate ceiling**, shared
across all migration smoke calls and repeated attempts, not $10 per run. Provision
it privately; never paste it into chat, commit it, put it in prompts or record it
in traces. T042 must specify a separate read-only agent secret file, exact mount,
UID/mode, lifecycle and redaction, and update launch/mount assertions. Never reuse
MCP AuthInput or expose evaluator/DB credentials to satisfy this requirement.
The evaluator needs sanitized usage evidence, not the API key.

No credentials are collected or mounted by this documentation change. The existing
three-mount agent proof cannot validate the new secret boundary. T044 requires
fresh effective-runtime evidence for the revised agent, not static Compose alone.

## Provider, privacy and reproducibility admission

Provider is **not selected yet**. Before the first paid request, record a current
endpoint metadata snapshot and select one exact provider/endpoint slug supporting
the model, tools and required parameters, with strict ZDR eligibility. Pin that
endpoint using the documented provider allowlist, disable fallbacks, set
`require_parameters: true` and `zdr: true`. Record the actual returned provider,
model and generation ID; mismatched or unproven routing invalidates comparison.
Never silently loosen retention or route elsewhere when a provider is unavailable.

`zdr: true` alone is insufficient for our strict policy: verify account/guardrail
settings exclude Safety Retention endpoints. Missing eligibility/settings evidence
blocks calls. OpenRouter's documented legal/safety exceptions and allowed in-memory
caching mean this is a provider policy classification, not an unconditional claim
that no data is ever retained anywhere. Disable optional prompt/response logging
and record the policy checked. Keep local sanitized benchmark artifacts separately.

Freeze model ID, exact provider slug, reported upstream version if available,
endpoint/price snapshot, context/output limits, reasoning settings, temperature,
tool-choice behavior, retry policy and cache policy before a baseline cohort.
Do not import the old 4096/512 Ollama settings or the hosted model's maximum limits
silently. T042 specifies and tests the selected finite budgets; changes create a
new configuration/cohort. Preserve existing 8-turn, 12-tool-call, 120-second model
request and 300-second agent ceilings unless separately reviewed. All reasoning,
retrieval, retries and routing consume the same comparable budgets. Hosted version
drift may prevent bit-for-bit reproduction; record it and do not mix cohorts.

## Spend admission and measurement

T042 must define provider-side key limits and a durable aggregate local ledger.
Serial calls reserve a conservative upper cost bound before dispatch using pinned
rates and bounded input/output, including reasoning and applicable cache charges.
Reject a request unless settled charges plus all outstanding reservations plus
its bound fit within $10. Keep reservations for timed-out/unknown-charge calls
until reconciled from provider evidence; never treat a missing response as free.
If prices, usage, balance, reservation recovery or the enforced key ceiling cannot
be verified, fail closed and request operator review before further spending.
Do not claim the cap is implemented until admission and adversarial tests pass.

Save provider-reported prompt/completion tokens, reasoning/cache breakdowns where
available, charged cost and generation ID; missing values stay null with reasons.
Record cost units/currency and rate snapshot; use integer monetary accounting at
a precision adequate for sub-cent API charges. Do not use billing cents for API
microcharges or fabricate cost from absent usage. T042 freezes the exact contract.
Account for failed/retried calls in cost per successful workflow.

Measure client-observed model-request latency (network, queue and inference), MCP
execution, retrieval and total task latency separately. Output tokens divided by
request wall time is request-effective throughput, not provider decoding speed.
Do not claim TTFT without streaming measurements. Cloud GPU, wattage and energy
remain unavailable; Node 1 CPU/RAM measurements exclude remote inference compute.

Keep the existing host admission thresholds and service-health/stop rules. Hosted
inference removes local model loading from this path, but does not waive fresh
resource, disk, Docker, DNS/TLS and connectivity evidence. Do not lower the 20 GiB
RAM threshold automatically. Application connectivity probes with credentials,
paid inference and container startup remain separately gated.

## Task order, evidence and ownership

T041 (this plan, root documentation owner) → T042 (versioned hosted contracts and
negative tests, exclusive shared-contract lane) → T043 (Go adapter plus launcher
wiring, exclusive implementation lane) → T044 (independent boundary/offline tests,
then one admitted harmless hosted tool probe). T020 and T021 must also pass before
T044. T022 joins those results and T023 proves the real invoice. T045 supplies a
repeated full-context development cohort and exports before T024's catalog growth.

Root alone owns DAG/state/shared manifests and all admitted host operations.
Independent reviewers/testers do not modify a frozen candidate. T020 and T021
retain disjoint security and metrics lanes. T042 must freeze interfaces before
T043 starts; never allow overlapping contract, launcher or manifest edits.
T045 can build its exporter after T023; the user owns chart work independently
against the frozen export schema. No workers are authorized for runtime work by
this plan alone.

Planning-time findings were T020 transport-error false denials/missing discovery
coverage and T021 duplicate stream counting. Their source repairs are now reviewed,
tested and integrated; see [BUGS.md](BUGS.md) for exact evidence and limits. Live
security and end-to-end v2 trace acceptance remain unrun; changing the model does
not waive either gate. Existing local T040 and scripted
T019 results remain historical evidence only. Do not relabel completed tasks as
hosted validation or discard preserved failed/quarantined runs.

## Public references checked 2026-11-15

- [Model and current provider metadata](https://openrouter.ai/api/v1/models/openai/gpt-oss-20b/endpoints)
- [Provider allowlists, fallbacks and parameter requirements](https://openrouter.ai/docs/guides/routing/provider-selection)
- [ZDR, Safety Retention settings and exceptions](https://openrouter.ai/docs/guides/features/zdr)
- [Usage, cost, cache accounting and generation lookup](https://openrouter.ai/docs/cookbook/administration/usage-accounting)

Published prices and availability are observations, not a provider reservation or
future price guarantee. Actual hosted compatibility, latency, cost, ZDR routing,
secret delivery and invoice success are UNRUN.
