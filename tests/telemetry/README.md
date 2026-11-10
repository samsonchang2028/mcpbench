# T021 independent offline acceptance tests

Scope: synthetic public events and the existing scripted in-memory backend and
transport. These tests launch no processes, open no SQL connections, make no
network calls, install nothing, and do not read actual private runtime artifacts.
Synthetic reported token counts prove arithmetic only, never Qwen usage/support.
The launcher fixture creates its own synthetic temporary credentials internally;
tests inspect only public events/evaluations and original-verdict evidence.

Use the cached T008 environment, Python 3.14.4:

```sh
PYTHONDONTWRITEBYTECODE=1 /home/sfkim/projects/mcpbench/.worktrees/T008/.venv/bin/python -W error::ResourceWarning -m unittest discover -s tests/telemetry -p 'test_*.py' -v
```

## Baseline candidate and actual results

Production candidate: `c35c5e56fc0a8b68f4d9dfe8004cc60e07886be0`.
Initial failure tests frozen as `9c8e71f`; aggregation tests as `ea34bcb` and
attribution/denominator extensions as `8e07423`. Subsequent fixture adjustment
keeps AgentResult model/retry counts consistent with the synthetic event count.
All authored changes are restricted to this directory. Root owns production
repairs, final integration, independent review/testing and runtime gates.

Actual baseline full command result: **27 tests, 5 PASS, 4 FAIL, 18 ERROR**.
After adding the explicit unknown-relevance-gold case at `ef5cbe5`, actual full
command result: **28 tests, 5 PASS, 4 FAIL, 19 ERROR** (18 API absence errors plus
the fractional publication error). Production candidate bytes are unchanged.
The unittest process exits 1. Errors are 17 missing approved metrics-module API
checks and one schema-valid fractional-metric publication error. A separate
fixture validation command confirms campaign factory variants and three source
streams pass the authoritative frozen validator. The initial invalid recovered
`model_timeout` fixture was corrected to allowed recovered `protocol_error`
before freezing the initial red tests; it was a test authoring defect.

| Criterion | Expected | Baseline actual |
| --- | --- | --- |
| Known failed-call/retry tokens | prompt30/output8, missing0 | FAIL: known prompt0 |
| Partial counts | known prompt30/output3, missing1, totals null | FAIL: known prompt0 |
| Two unavailable calls | missing4, totals null | FAIL: missing2 |
| Reported zero | total prompt0/output0, missing0 | FAIL: total prompt null |
| No CPU/rate/energy measurement | null CPU/cost/energy/bases | PASS |
| Missing terminal | retained failed attempt, incomplete/invalid | PASS |
| Wrong answer | original failure retained, valid comparison separate | PASS |
| Fractional metric serialization | valid0.5 persists; canonical financial float rejected | ERROR |
| Agent/verifier process streams | colliding local IDs retained, individually valid | PASS |
| Lost verifier trace | launcher quarantine; original verdict retained | PASS |
| Aggregation, attribution, campaign APIs | exact known values below | ERROR: module absent |

Production fixes required: replace hardcoded token metrics and unavailable labels
in `Evaluator.evaluation`/`finalize` with actual trace aggregation; preserve
partial known counts and all missing components. Keep distinct invocation streams
and original/final MCP prefix semantics. Expose known phase attribution and
campaign denominators through the root-approved APIs. Surface evidence loss.

The fractional seam is `Artifacts.write` calling `canonical_bytes` for every
wire object. The EvaluationResult schema accepts precision0.5, while canonical
hashed input intentionally rejects all floats. Repair wire serialization at the
artifact boundary; preserve integer money, payload hashes and canonical hashes.
Do not change contracts or round away a measured ratio to satisfy this test.

## Frozen API expectations

`aggregate_attempt(streams, *, task_latency_ms, lifecycle_latency_ms,
post_agent_ms, cpu_ms=None, required_tool_ids=None, relevant_tool_ids=None)` returns the existing closed
Metrics object. Named streams represent invocations, not one concatenated event
array. Agent and verifier can reuse source, sequence, event and call IDs. Validate
each stream; reject a missing terminal, clock regression or sequence gap. Retain
raw input unchanged. Sum reported model/routing/retry token components; one
missing component nulls totals while preserving known subtotals. Source clocks
90001ms,1000ms and0ms do not affect authoritative launcher250ms task/400ms
lifecycle/100ms post-agent intervals. Verifier calls stay outside agent tokens.
Private required IDs supply recall; separate private relevant IDs supply
precision. Authorized exposure never substitutes for relevance gold. Missing
relevance gold leaves precision null even when every exposed tool is authorized.

`attempt_details(streams)` returns a version1 sidecar with execution/verification
buckets. Tests assert model_calls/tool_calls/retries/inference_ms/tool_client_ms/
mcp_ms/db_ms. Client/server copies represent one tool call/retry. Two overlapping
17ms model spans starting1000ms and1005ms have22ms union duration, with two calls.
Nested MCP10ms/DB4ms/client14ms spans remain separate measurements, not28ms of
task duration. Additional availability diagnostics remain the producer's scope.

`aggregate_campaign(attempts)` consumes validated EvaluationResults and returns
attempted_tasks, successful_tasks, admission_blocked,
invalid_comparison_attempts, task_success_rate, cpu_ms_per_success,
cost_usd_per_success and energy_joules_per_success. Agent failures remain in the
attempt denominator and cost numerator. Not-started admissions are separate;
invalid comparison is separate from frozen original success. The known campaign
PASS CPU10/cost2/energy3 plus FAIL CPU20/cost4/energy9 yields rate0.5 and
CPU30/cost6/energy12 per success. Zero successes or any missing attempt
measurement gives null per-success totals; empty campaign success rate is null.
Energy values are explicitly synthetic metered fixtures, cost has a declared
synthetic rate; no local inference price or token-derived energy is invented.

Actual runtime T019 JSONL aggregation, real host CPU/energy measurements, model
usage and live-Qwen tests remain **UNRUN in this lane**. Public T019 runtime
evidence audit belongs to its independent runtime tester. No native model result
or completed T021 gate is claimed by the failing baseline tests.
