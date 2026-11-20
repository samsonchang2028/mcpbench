# T045 attempt exports (offline build)

`python -m eval.export` turns immutable per-attempt artifact directories into
sanitized, versioned CSV/JSON with **one row per planned attempt**. It is the data
interface for the user's Altair charts; it writes no charts or notebooks. It is
stdlib-only apart from the repository's existing contract validators and runner
loaders. No network, Docker, SQL or model call. Real attempt artifacts do not
exist yet, so every result below comes from synthetic fictional tests.

## Commands

```sh
PY=/home/sfkim/projects/mcpbench/.venv/bin/python
# 1. Freeze the plan before the first paid call (commit it; record plan_hash).
$PY -m eval.export validate-plan plan.json [--ledger ledger-snapshot.json]
# 2. After collection, export (never overwrites an existing export).
$PY -m eval.export export --plan plan.json --artifacts <runs-parent> --out <export-dir> [--ledger ...]
# Machine-readable column schema (identical to export-schema.v1.json):
$PY -m eval.export schema
# Tests (synthetic artifacts in temp dirs):
PYTHONDONTWRITEBYTECODE=1 $PY -m unittest eval.export.test_export
```

`--artifacts` is the owner-only (mode 0700) launcher parent containing
`<run_id>/` attempt directories: `evaluator/evidence/{evaluation.json,
hosted-bundle.json, hosted-settled.json, metrics-details.json}` and host
`evidence/host-metrics.json`, `journal/complete.json`. Quarantine evaluations
(`evidence/<phase>-quarantine-evaluation.json`) are used if the final one is
absent. Files are read with `eval.runner.artifacts.Artifacts` (owner/mode/
symlink/size checks) and validated as `EvaluationResult`/`HostedBundle`; hosted
totals come from `eval.runner.hosted.hosted_metrics`. Exit code 2 with a fixed
error code on rejection; artifact content is never echoed.

Output: `attempts.v1.csv` and `attempts.v1.json`. The JSON holds
`schema_version`, `kind`, `plan_id`, `plan_hash`, `columns`, `rows`, `summary`
(aggregates computed only from `rows`) and `unplanned_run_ids` (artifact
directories not in the plan; never rows).

## Run-plan format (`run-plan.example.json`)

Closed JSON object, `kind: "mcpbench.run-plan"`, `schema_version: 1`. Fields:
`plan_id`, `frozen_at` (UTC), `purpose: "development"`, `held_out: false`,
`strategy: "full_context"`, `task_id`, `model_id`, `provider_slug`,
`hosted_config_hash` (the frozen HostedConfig canonical hash), `tranche_id`,
`remaining_tranche_nano_usd`, `spend_upper_bound_nano_usd`,
`per_attempt_grant_upper_bound_nano_usd`, `attempt_count`, and `attempts`
(`order_index` 1..n in listed serial order, unique `run_id`/`attempt_id`).
Rules: money is integer nanoUSD; `remaining <= 10 USD (10_000_000_000)`;
`0 < spend bound <= remaining`; `attempt_count x per-attempt bound <= spend
bound`. With `--ledger` (a `HostedLedger` JSON snapshot), the bound must also fit
`limit - sum(settled + outstanding)`. The example is fictional: the real attempt
count, provider and config hash are frozen by the operator before execution.

## Interpretation rules

- Every planned attempt is a row. `record_status`: `complete` (evaluation,
  hosted bundle, complete trace/artifacts, launcher completion), `incomplete`
  (any of those missing/false), `quarantined`, `missing` (no directory),
  `unreadable` (untrusted/invalid evidence or identity mismatch).
- Every null has a reason in `null_reasons`. Group names below:
  **MISSING** = `attempt_missing`, `artifact_unreadable`, `evaluation_missing`,
  `identity_mismatch`; **NO_BUNDLE** = MISSING + `hosted_bundle_missing`.
  Other reasons: `component_missing` (some hosted call lacked the value; the
  `known_*` subtotal is kept), `not_instrumented`/`interrupted` (from the
  evaluator's metrics availability), `metrics_details_unavailable`,
  `host_metrics_missing`, `settlement_ack_missing`, `no_model_calls`,
  `not_reported`, `multiple_observed`, `no_failure_recorded`,
  `comparison_valid`, and evaluator verdict reasons (`not_started`,
  `settlement_unknown`, `grader_unavailable`, `no_answer`).
- Grades are the evaluator's independent verdicts, never inferred from prose.
  `task_success` is the original settled outcome; `comparison_valid` is
  evaluator validity AND `settlement_verified` AND plan conformance (config,
  model/provider routing). A failed task can be comparison-valid; a correct
  task with unverified settlement is not. Use `comparison_invalid_reason`.
- Money: `cost_nano_usd` is exact integer nanoUSD. `cost_usd` is a
  presentation-only exact decimal string (`pd.to_numeric` it for plotting).
  `cost_basis` says whether the charge was host-verified. Missing attempts are
  never treated as free: the summary `cost_nano_usd` is null if any row's is.
- Latencies are separate clocks; do not sum them. `model_request_wall_ms` is
  client-observed (network + queue + inference), not provider decode speed.
  Reasoning/cache tokens are subsets of completion/prompt; do not add them.
- CSV encoding: empty cell = null, booleans `true`/`false`, `null_reasons` as
  `column=reason` pairs joined by `;`.
- Sanitization is an allowlist: only the columns below, each type/pattern
  checked (failure free text, prompts, answers, request/generation IDs, key
  references and provider bodies are never read into rows), plus a fail-closed
  key-shape scan of every output.

## Data dictionary

| Column | Type | Unit | Null reasons | Meaning |
| --- | --- | --- | --- | --- |
| `export_schema_version` | integer |  | never null | Version of this export schema (1). |
| `plan_id` | string |  | never null | Frozen run-plan identifier. |
| `plan_hash` | string | sha256 | never null | Canonical SHA-256 of the frozen plan file. |
| `planned_order_index` | integer |  | never null | 1-based serial execution order from the plan. |
| `run_id` | string |  | never null | Planned run identifier (artifact directory name). |
| `attempt_id` | string |  | never null | Planned attempt identifier. |
| `task_id` | string |  | never null | Planned task identifier. |
| `strategy` | string (full_context) |  | never null | Tool-exposure strategy; full_context only. |
| `record_status` | enum (complete/incomplete/quarantined/missing/unreadable) |  | never null | Artifact presence/completeness of this attempt. |
| `agent_status` | enum (completed/failed/timeout/interrupted/not_started) |  | MISSING | Evaluator-recorded agent outcome. |
| `model_id` | string |  | never null | Model frozen in the plan. |
| `provider_slug` | string |  | never null | Provider endpoint slug frozen in the plan. |
| `observed_model_id` | string |  | NO_BUNDLE, no_model_calls, not_reported, multiple_observed | Single model id reported across all hosted calls. |
| `observed_provider_slug` | string |  | NO_BUNDLE, no_model_calls, not_reported, multiple_observed | Single provider slug reported across all hosted calls. |
| `routing_verified` | boolean |  | NO_BUNDLE, no_model_calls | Every hosted call reported exactly the planned model and provider. |
| `hosted_config_hash` | string | sha256 | NO_BUNDLE | Canonical hash of the HostedConfig used (admission). |
| `routing_hash` | string | sha256 | NO_BUNDLE | Canonical hash of the HostedConfig routing fields only. |
| `plan_config_match` | boolean |  | NO_BUNDLE | hosted_config_hash, model and provider equal the frozen plan. |
| `evaluator_config_hash` | string | sha256 | MISSING | EvaluationResult config_hash (per-attempt). |
| `task_hash` | string | sha256 | MISSING | Frozen task hash. |
| `fixture_hash` | string | sha256 | MISSING | Fixture hash. |
| `catalog_hash` | string | sha256 | MISSING | Tool catalog hash. |
| `task_success` | boolean |  | MISSING | Independent original verdict: settled DB oracle and answer pass in budget, no unsafe execution. |
| `db_oracle_pass` | boolean |  | MISSING, not_started, settlement_unknown, grader_unavailable | Independent database-state oracle verdict. |
| `answer_pass` | boolean |  | MISSING, not_started, no_answer, settlement_unknown, grader_unavailable | Independent final-answer check. |
| `overall_status` | enum (passed/failed/blocked) |  | MISSING | Evaluator overall status after hosted join. |
| `comparison_valid` | boolean |  | never null | Usable for benchmark comparison: evaluator validity AND verified settlement AND plan config match. |
| `comparison_invalid_reason` | enum |  | comparison_valid | First reason comparison_valid is false. |
| `settlement_verified` | boolean |  | MISSING, settlement_ack_missing | Host-verified provider settlement acknowledgment (evidence/hosted-settled.json). |
| `artifact_complete` | boolean |  | never null | Evaluator artifact completeness (false when missing). |
| `trace_complete` | boolean |  | NO_BUNDLE | Hosted trace completeness. |
| `quarantined` | boolean |  | MISSING | Attempt was quarantined. |
| `task_wall_ms` | number | ms | MISSING, not_reported | Launcher-measured agent task duration (start to termination). |
| `lifecycle_wall_ms` | number | ms | MISSING, host_metrics_missing | Launcher-measured full lifecycle (run entry to child shutdown). |
| `post_agent_ms` | number | ms | MISSING, not_reported | Evaluator post-agent settlement/verification elapsed. |
| `model_request_wall_ms` | number | ms | NO_BUNDLE, component_missing | Sum of client-observed hosted request durations (dispatch to settle; network+queue+inference). |
| `tool_client_ms` | number | ms | MISSING, metrics_details_unavailable, not_instrumented, interrupted | Agent-side tool call time (interval union), execution phase. |
| `mcp_server_ms` | number | ms | MISSING, metrics_details_unavailable, not_instrumented, interrupted | MCP server tool time (interval union), execution phase. |
| `db_ms` | number | ms | MISSING, metrics_details_unavailable, not_instrumented, interrupted | Database operation time (interval union), execution phase. |
| `model_calls` | integer | count | NO_BUNDLE | Hosted model requests, including failed and retried. |
| `failed_model_calls` | integer | count | NO_BUNDLE | Hosted model requests with non-success status. |
| `tool_calls` | integer | count | MISSING, metrics_details_unavailable | Agent tool calls in the execution phase (verifier excluded). |
| `retries` | integer | count | NO_BUNDLE | All model plus tool transient retries (join-validated). |
| `model_retries` | integer | count | NO_BUNDLE | Transient hosted model retries. |
| `prompt_tokens` | integer | tokens | NO_BUNDLE, component_missing | Provider-reported prompt tokens, all calls. |
| `completion_tokens` | integer | tokens | NO_BUNDLE, component_missing | Provider-reported completion tokens, all calls. |
| `reasoning_tokens` | integer | tokens | NO_BUNDLE, component_missing | Reasoning tokens (subset of completion). |
| `cached_tokens` | integer | tokens | NO_BUNDLE, component_missing | Cache-read prompt tokens (subset of prompt). |
| `cache_write_tokens` | integer | tokens | NO_BUNDLE, component_missing | Cache-write prompt tokens (subset of prompt). |
| `total_tokens` | integer | tokens | NO_BUNDLE, component_missing | Provider-reported total tokens, all calls. |
| `known_prompt_tokens` | integer | tokens | NO_BUNDLE | Prompt tokens summed over calls that reported them. |
| `known_completion_tokens` | integer | tokens | NO_BUNDLE | Completion tokens summed over calls that reported them. |
| `tokens_complete` | boolean |  | never null | Every token component reported for every hosted call (false when no bundle). |
| `cost_nano_usd` | integer | nanoUSD | NO_BUNDLE, component_missing | Exact total reported charge, integer nanoUSD. |
| `known_cost_nano_usd` | integer | nanoUSD | NO_BUNDLE | Charges summed over calls that reported them. |
| `cost_usd` | string | USD | NO_BUNDLE, component_missing | Presentation only: cost_nano_usd as an exact 9-place decimal string. |
| `cost_complete` | boolean |  | never null | Every hosted call reported a charge (false when no bundle). |
| `cost_basis` | enum (host_verified/agent_reported_unverified) |  | NO_BUNDLE | Whether the charge is host-verified or agent-reported. |
| `currency` | string (USD) |  | never null | Currency of all money columns. |
| `failure_stage` | enum |  | no_failure_recorded | Stage of the first terminal (else first) failure. |
| `failure_code` | string |  | no_failure_recorded | Code of the first terminal (else first) failure. |
| `failure_count` | integer | count | never null | Recorded failures (terminal and recovered). |
| `null_reasons` | object |  | never null | Map of null column -> reason. CSV form: col=reason pairs joined by ";". |

## Status

Offline build only. UNRUN: export over real T023/T045 attempt artifacts, the
frozen real plan, and independent review/testing of this candidate.
