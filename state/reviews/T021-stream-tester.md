# T021 UUID stream repair — independent tester

Date: 2026-11-15. Verdict: **PASS for the admitted independent offline telemetry suite**. This is not T021 completion or runtime admission.

## Fixed identities and environment

- Production candidate: `137313026b74a5fe6143799cbf785e86ce36030d`, `/home/sfkim/projects/mcpbench/.worktrees/T021-metrics`; HEAD verified before and after execution, working tree clean both times.
- Initially supplied independent test tree: `07d25f30c77cbbdc2c87ad659b37e293568a6419`.
- Final independent test tree: `4f65ab2a9bdd07a961300de3dffa8ba0789b4cdc`; only `tests/telemetry/test_stream_identity.py` corrected and committed during this verification, with root authorization. No production edits.
- Interpreter: `/home/sfkim/projects/mcpbench/.venv/bin/python`, CPython **3.14.4**; `PYTHONDONTWRITEBYTECODE=1`.
- Admission: root-provided `artifacts/admission/repairs-20261115-offline.json`, PASS over 60.263 seconds, unchanged workload baseline; **cached offline tests only**. No dependency installation, Docker/SQL/network/model operations, private evidence reads, or native configuration changes.
- Applied tester instructions and token-efficient-coding skill. Existing independent fixture helpers were inspected; the new tests construct synthetic evidence independently.

## Exact command and actual results

Executed from production candidate CWD `/home/sfkim/projects/mcpbench/.worktrees/T021-metrics`, so production imports resolved there:

```bash
PYTHONDONTWRITEBYTECODE=1 /home/sfkim/projects/mcpbench/.venv/bin/python -m unittest discover -s /home/sfkim/projects/mcpbench/.worktrees/T021/tests/telemetry -p 'test_*.py' -v
```

1. Against test revision `07d25f3`: **40 tests in 4.190 seconds, 39 PASS / 1 ERROR, exit 1**. `test_distinct_uuids_allow_reused_local_ids_and_independent_clocks` stopped at `validate_event_stream(agent + verifier)` with `ContractError: schema violation in Event`. Cause was malformed independent fixture metadata: the agent tool pair used phase `agent`, which is valid for model events but forbidden for tool events. Frozen tool phases are `execution` and `verification`; empty customer lists are valid. This did not establish a production defect.
2. Root approved a metadata-only correction, preserving every assertion: `tool_pair(AGENT, 'agent', 1000)` became `tool_pair(AGENT, 'execution', 1000)`, committed as `4f65ab2`. This follows the earlier contract-fidelity correction in `07d25f3`: verifier events use tools, because verification inference is forbidden. No production contract was widened.
3. Against test revision `4f65ab2` and unchanged production `1373130`: **40 tests in 4.173 seconds, all PASS, exit 0**. This includes all **12 independent UUID stream tests**. Positive distinct-producer fixtures pass frozen stream validation before their aggregation assertions; other positive fixtures pass explicit stream validation or the aggregation API's mandatory validation.

## Criterion results

| Criterion | Result / evidence |
| --- | --- |
| Event v2 requires UUIDv4 `stream_id` | PASS: valid v4 accepted; missing, empty, malformed, wrong-version and wrong-variant IDs rejected |
| Python writer assigns one stable identity per invocation and fresh identity after restart | PASS: two real temporary-file `JsonlWriter` instances emit v2 records, stable IDs within each, distinct UUIDv4 IDs between instances |
| Copies preserve durable identity | PASS: byte-for-byte evidence copies retain events/identity; copied stream under alias rejected |
| Duplicate aliases fail before totals can be returned | PASS: `aggregate_attempt` and `attempt_details` both raise; inputs remain unchanged |
| Same UUID with conflicting payload fails | PASS: individually valid conflicting token payload rejected across aliases |
| Same UUID split over inputs fails | PASS: disjoint event/call IDs in independently complete fragments still rejected when UUID repeats |
| Distinct producer UUIDs permit reused source/event/call IDs and sequence counters | PASS: validated combined agent/verifier tool fixture; separate clocks (1000 versus 0) and phase attribution retained, one tool call and 17 ms client duration each, zero model calls, verifier call counted |
| Distinct execution invocations do not merge unrelated clock intervals | PASS: two streams with reused model IDs and identical local clocks charge two calls, 34 ms and 22 prompt tokens |
| `(stream_id, sequence)` conflict rejected | PASS: conflicting sequence with changed event ID/prompt hash rejected by stream validator |
| Actual retry costs retained | PASS: recovered failed model call plus second call charge 20 prompt / 7 output tokens and 34 ms; recovered failure retained; existing suite also checks client/server retry deduplication |
| Historical v1 remains readable without rewriting | PASS: original v1 objects remain unchanged and lack stream IDs after validation/aggregation |
| Exact legacy copies cannot double count | PASS: duplicate legacy content with reordered object keys rejected |
| Model-free verifier boundary | PASS: both model start and completion records in verification phase explicitly rejected |
| Existing metric and campaign semantics | PASS: 28 existing tests cover known/missing/zero counters, null unavailable costs, fractional metric artifact writing without weakening financial hashing, overlapping intervals/nested spans, failure/success denominators, invalid comparisons/admission, source clocks, visible trace loss, evaluator/launcher harness publication |

## Limits and remaining evidence

No observed production defect in these 40 checks. Go writer UUID freshness, actual subprocess restart/interruption `operation_stream_id` wiring, and cross-language contract behavior are **UNRUN by this tester**; production-focused tests and independent source review must establish those separately. Existing launcher tests use its synthetic transport/harness and historical fixtures, while the 12 new tests independently exercise Event v2 and the Python writer. These results do not constitute live Go/MCP/database/model/provider integration proof, real-process evaluator restart proof, security acceptance, or approval for startup/inference. Such runtime checks remain outside this admission. Root owns task status, source-review resolution and final integration.
