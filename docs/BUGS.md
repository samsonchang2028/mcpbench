# MCPBench bugs: fixed and open

Last reconciled: 2026-11-15. This is the bug history, not a replacement for the
[task graph](TASK_GRAPH.md). Entries summarize confirmed findings from retained
reviews, tests and diagnoses. Historical fixes retain the scope of their evidence:
an offline contract check does not prove a live model workflow.

**Fixed** means the repair was accepted into the main checkout with recorded
review/test evidence. **Candidate** means a repair exists in a task worktree but
has not passed all integration gates. **Open** means no accepted repair exists.
Missing implementation or an unrun test is listed separately from an observed bug.

## Most recent accepted fixes

| ID | Task / status | Problem and correction | Evidence and limits |
| --- | --- | --- | --- |
| BUG-001 | T020 / **Fixed in source** | Unknown/control-tool negatives accepted any error, so outages could falsely pass. The assertion now requires SDK `*jsonrpc.Error`, `CodeInvalidParams` (`-32602`). Eight regression cases cover expected/wrapped errors, nil/typed nil, timeout, connection failure, wrong code and message-only imitation. | Candidate `d71e257`, integrated `41adcb2`; independent [review](../state/reviews/T020-error-repair-review.md) APPROVE and [offline tests](../state/reviews/T020-error-repair-tester.md) PASS. Live negatives remain UNRUN. |
| BUG-002 | T020 / **Fixed test coverage** | The authentication matrix omitted selected-protocol discovery. It now includes `server/discover` with actual protocol metadata and method-specific request shapes. | Same reviewed/integrated candidate as BUG-001. Auth rejection still precedes SDK dispatch. The expanded live matrix is authored, but actual live execution remains UNRUN; no bypass was demonstrated. |

## Open findings and unaccepted repairs

| ID | Task / status | Problem and impact | Required fix and validation |
| --- | --- | --- | --- |
| BUG-003 | T021 / **Open** | The same trace supplied under two input names is counted twice. A synthetic reproduction changes prompt/output totals from 11/3 to 22/6. | Assign a stable UUID `stream_id` when each producer invocation starts; preserve it on copies. Validate stream/sequence identity before aggregation, reject duplicated inputs and conflicting events, accept distinct agent/verifier streams and count genuine retries. This contract/producer change is proposed, not implemented. |
| BUG-004 | T021 / **Candidate, not integrated** | Earlier evaluator summaries reported zero prompt/output tokens despite trace evidence containing 30/8; known-zero versus unknown values and missing-component counts were also wrong. | Candidate `0084f4a` derives metrics from events, preserves known zero values and reports missing components. Independent telemetry tests passed against that candidate, but BUG-003 and remaining acceptance work prevent completion. |
| BUG-005 | T021 / **Candidate, not integrated** | The integer-only canonical artifact encoder rejects schema-valid fractional metrics such as `0.5`. | Candidate `0084f4a` separates finite JSON artifact serialization from strict financial/hash canonicalization. Require fraction round-trips, NaN/Infinity rejection and unchanged integer financial/hash behavior before acceptance. |
| BUG-041 | T021 / **Open, P1 in unintegrated candidate** | Evaluator partitions a valid combined trace by source, separating an external interruption marker from the operation it closes. Metrics validation then fails, and failure-summary recovery repeats the same exception, losing the terminal summary/control result. | Preserve correlation-complete metric inputs while retaining the exact-prefix check for final MCP trace replacement. Invalid metrics must produce explicit incomplete evidence and invalid comparison without recursive validation failure or fabricated success. Require actual lifecycle interrupted-trace and malformed-input recovery regressions. [Independent finding](../state/reviews/T021-stream-review.md) at frozen `1373130`; repair/review pending. |

Evidence for BUG-001/002: [T020 task](../state/task-context/T020.md),
[current DAG acceptance](TASK_GRAPH.md), and the saved candidate
[security test](../.worktrees/T020/tests/security/negative_test.go).
Evidence for BUG-003/004/005: [T021 task and reproduced gaps](../state/task-context/T021.md),
[metrics candidate](../.worktrees/T021-metrics/eval/runner/metrics.py), and
[independent telemetry tests](../.worktrees/T021/tests/telemetry/).
Worktree links are local development evidence and may move after integration.

UUID candidate `1373130` passed 40 independent telemetry tests and 178 core Python
tests, plus all Go packages. Source review still found BUG-041; passing those
checks does not clear the failure path or authorize integration.

At the last offline security execution, 11 malicious Runner proposals, eight
error-classification cases, seven gateway rejections and five Python evidence tests
passed. Three live suites
were skipped. At the last independent telemetry execution, 28 tests passed against
the metrics candidate. Those results do not cover every open finding above and
do not establish T020/T021 completion. The UUID stream repair remains a candidate until its independent gates pass;
documenting a proposal alone never proves its implementation.

## Fixed: contracts, grading and database behavior

| ID | Task | Bug and accepted correction | Evidence |
| --- | --- | --- | --- |
| BUG-006 | T003–T005 | Grading could race a late MCP commit. The agreed lifecycle now revokes/fences writes before authoritative snapshots and orders replay separately. This began as a planning defect; later integration exercised settlement/reset. | [Original finding](../state/reviews/wave1-reviewer-v1.md), [resolved planning review](../state/reviews/wave1-reviewer-v2.md), [T019 runtime evidence](../state/reviews/T019-runtime-tester.md) |
| BUG-007 | T006 | Contradictory failed assertions and overall/task PASS were accepted. Contract checks now bind success to the required assertion outcomes. | [Initial review](../state/reviews/T006-reviewer-v1.md), [final review](../state/reviews/T006-reviewer.md), [independent tests](../state/reviews/T006-tester.md) |
| BUG-008 | T006 | Unknown settlement could claim safe cleanup and a valid comparison. Unknown outcomes now require the appropriate unsafe/blocked handling instead of successful reset claims. | [Original probes](../state/reviews/T006-tester-v1.md), [final review](../state/reviews/T006-reviewer.md) |
| BUG-009 | T006 | Replay could claim success with zero verifier calls. Required verification evidence is now checked. | [Original probes](../state/reviews/T006-tester-v1.md), [final tests](../state/reviews/T006-tester.md) |
| BUG-010 | T006 | Read-only tasks had no truthful successful terminal workflow. Contracts now distinguish read-only completion from invoice replay and bind answers to fixture IDs. | [Initial review](../state/reviews/T006-reviewer-v1.md), [final review](../state/reviews/T006-reviewer.md) |
| BUG-011 | T006 | Launcher/evaluator/verifier messages and shared deadlines were described but insufficiently frozen. Versioned phase, exit and verifier contracts now define and validate that transport. | [Initial review](../state/reviews/T006-reviewer-v1.md), [final review](../state/reviews/T006-reviewer.md) |
| BUG-012 | T006 | Event schemas allowed insufficient event-specific evidence and incomplete operation correlation. Typed payloads and complete/interrupted stream checks were added. | [Initial review](../state/reviews/T006-reviewer-v1.md), [final review](../state/reviews/T006-reviewer.md) |
| BUG-013 | T006 | Authorization/domain/conflict errors could contradict the nonretryable taxonomy. Validation now rejects those retryability contradictions. | [Initial review](../state/reviews/T006-reviewer-v1.md), [final review](../state/reviews/T006-reviewer.md) |
| BUG-014 | T006 | Catalog identity/order and read-task fixture consistency were insufficiently constrained. Frozen catalog checks and task/fixture binding now reject those mismatches. | [Original probes](../state/reviews/T006-tester-v1.md), [final review](../state/reviews/T006-reviewer.md) |
| BUG-015 | T006 | Actual unauthorized execution could remain comparison-valid after an ordinary task failure. It now requires a terminal safety incident, quarantine, invalid comparison and no successful reset. Safely denied proposals remain distinct. | [Second review](../state/reviews/T006-reviewer-v2.md), [final review](../state/reviews/T006-reviewer.md) |
| BUG-016 | T006 | Agent timeout/nonzero exit/incomplete delivery could contradict original PASS. PASS now requires normal reaped zero exit, complete matching result and observed budget compliance. | [Second review](../state/reviews/T006-reviewer-v2.md), [final tests](../state/reviews/T006-tester.md) |
| BUG-017 | T006 | Known task overruns and mismatched prior-result artifact references could pass consistency checks. Timing/count limits and reference path/length/hash binding now reject them. | [Final review](../state/reviews/T006-reviewer.md), [final tests](../state/reviews/T006-tester.md) |
| BUG-018 | T010 | Safely denied proposals invalidated otherwise recoverable read tasks. Grading now distinguishes an observed denial from actual unauthorized execution and still requires a later successful authorized read. | [Resolved review](../state/reviews/T010-reviewer-v2.md), [tests](../state/reviews/T010-tester.md) |
| BUG-019 | T010 | PostgreSQL driver failures escaped the reset evidence interface. Ordinary backend errors now become bounded failed evidence without leaking raw diagnostics or continuing reset calls. | [Resolved review](../state/reviews/T010-reviewer-v2.md), [tests](../state/reviews/T010-tester.md) |
| BUG-020 | T011 | Standalone seed could accept extra tables/columns before a no-op or inserts. It now checks schema inventory before reading/seeding application state. | [Resolved review](../state/reviews/T011-reviewer-v2.md), [tests](../state/reviews/T011-tester.md) |
| BUG-021 | T012 | List tools returned inactive records and counted them against the active-record cap. Filtering now applies before the active-list cap. | [Finding](../state/reviews/T012-reviewer.md), [resolved review](../state/reviews/T012-reviewer-v2.md), [tests](../state/reviews/T012-tester.md) |

## Fixed: agent, telemetry and runtime integration

| ID | Task | Bug and accepted correction | Evidence |
| --- | --- | --- | --- |
| BUG-022 | T014 | Successful expected-conflict verification emitted a terminal verification failure. Expected idempotency conflicts are now recovered evidence; genuine failed checks remain terminal. | [Resolved review](../state/reviews/T014-reviewer-v2.md), [tests](../state/reviews/T014-tester.md) |
| BUG-023 | T014 | The Go Event/tool-result callback missed calendar/date-order semantics. It now rejects impossible dates/timestamps, year zero and reversed invoice dates. | [Resolved review](../state/reviews/T014-reviewer-v2.md), [tests](../state/reviews/T014-tester.md) |
| BUG-024 | T014 | Verifier startup did not consume the supplied remaining budget. Input/startup/connect work now shares the original entry time and earlier absolute deadline. | [Resolved review](../state/reviews/T014-reviewer-v2.md), [tests](../state/reviews/T014-tester.md) |
| BUG-025 | T014 | Opening a FIFO input could block before rejecting it as nonregular. Nonblocking open now permits prompt rejection. | [Resolved review](../state/reviews/T014-reviewer-v2.md), [tests](../state/reviews/T014-tester.md) |
| BUG-026 | T016 | Production CLI passed a `Path` to a backend factory requiring an exact `str`, rejecting normal invocations. The fixed pathname is now passed in the accepted type and checked by a realistic test double. | [Resolved review](../state/reviews/T016-reviewer-v2.md), [tests](../state/reviews/T016-tester.md) |
| BUG-027 | T016 | Startup/transport delay could grant database I/O past the absolute post-agent deadline. Remaining budgets now account for elapsed time and are checked around operations. | [Finding](../state/reviews/T016-reviewer.md), [resolved review](../state/reviews/T016-reviewer-v2.md), [tests](../state/reviews/T016-tester.md) |
| BUG-028 | T017 | Stream validation mishandled registered `failure` events without a dotted operation suffix. Parsing now accepts that registered event while retaining operation checks. | Fix commit `1c013d0`, [accepted handoff](../state/handoffs/T017.md) |
| BUG-029 | T018 | An explicit empty PostgreSQL `service` keyword triggered a named-service lookup failure. It was removed while inherited `PGSERVICE`/`PGSERVICEFILE` overrides remain rejected. | [Source review](../state/reviews/T018-backend-reviewer-v2.md), [live tests](../state/reviews/T018-tester.md) |
| BUG-030 | T018 | Runtime roles inherited PUBLIC CONNECT rights on default databases. Dedicated-cluster bootstrap now revokes those rights while preserving access to `mcpbench`. This was restricted to the owned benchmark cluster. | [Review](../state/reviews/T018-grants-reviewer.md), [independent SQL tests](../state/reviews/T018-grants-tester.md) |
| BUG-031 | T019 | Docker's local log driver rejected `max-file=1` with its compression setting. Per-container `compress=false` preserves the existing retention bounds without changing the daemon. | [Review](../state/reviews/T019-logging-reviewer.md), [accepted runtime evidence](../state/reviews/T019-runtime-tester.md) |
| BUG-032 | T019 | Publishing MCP directly from the internal-only network did not provide the required host path. The explicitly approved fixed-upstream gateway supplies loopback access while keeping MCP/DB private. This required an architecture decision, not a silent workaround. | [Proposal review](../state/reviews/T019-network-proposal-reviewer.md), [gateway review](../state/reviews/T019-gateway-reviewer.md), [gateway tests](../state/reviews/T019-gateway-tester.md) |
| BUG-033 | T019 | Fresh network inspection could contain empty IPAM configuration and fail the checker. Ownership/network checks were corrected for that real inspection shape. | Fix commit `821664f`, [gateway tests](../state/reviews/T019-gateway-tester.md) |
| BUG-034 | T019 | Redundant tool-result wrappers overflowed the small context budget on the fourth model turn. Successful content now projects the complete validated business result; schemas, business data, error evidence and context limits are preserved. Larger histories can still legitimately overflow. | [Diagnosis](../state/reviews/T019-context-diagnosis.md), [repair review](../state/reviews/T019-context-reviewer.md), [tests](../state/reviews/T019-repairs-tester.md) |
| BUG-035 | T019 | The scripted CLI discarded valid failed AgentResult/VerifierResult records when returning nonzero. It now durably publishes those results before the nonzero exit. | [Repair review](../state/reviews/T019-context-reviewer.md), [tests](../state/reviews/T019-repairs-tester.md) |
| BUG-036 | T019 | Real fractional receipt and evaluator event timings failed the integer canonical serializer, turning settlement into quarantine. Both producers now emit conservatively rounded integer milliseconds without weakening financial/hash rules. | [Diagnosis](../state/reviews/T019-settlement-diagnosis.md), [resolved review](../state/reviews/T019-settlement-reviewer.md), [tests](../state/reviews/T019-repairs-tester.md) |
| BUG-037 | T019 | Events entered in-memory phase state before durable publication; a write failure contaminated fallback state. Publication now precedes event-list mutation. | [Diagnosis](../state/reviews/T019-settlement-diagnosis.md), [resolved review](../state/reviews/T019-settlement-reviewer.md) |
| BUG-038 | T019 | Launcher rejected nonzero evaluator exits before journaling the actual exit and available typed result. It now preserves that evidence before rejecting progression. | [Diagnosis](../state/reviews/T019-settlement-diagnosis.md), [resolved review](../state/reviews/T019-settlement-reviewer.md) |
| BUG-039 | T019 | A genuinely full artifact quota could prevent the failure journal itself from being saved. Bounded precharged exit/result slots now preserve evidence inside the unchanged cap; quota failure still stops advancement/reset. | [Resolved review](../state/reviews/T019-settlement-reviewer.md), [quota regressions](../state/reviews/T019-repairs-tester.md), [accepted integration](../state/handoffs/T019.md) |
| BUG-040 | T040 | Serial external inventory calls could stall the two-second safety monitoring loop. A bounded aggregate sampling deadline now prevents those observations from delaying threshold checks indefinitely. | [Finding](../state/reviews/T040-preflight-reviewer-v1.md), [resolved review](../state/reviews/T040-preflight-reviewer.md), [retry tests](../state/reviews/T040-retry-tester.md) |

## Audit-process incident and outstanding validation

- **Audit incident:** an earlier review opened private journal metadata containing
  already-revoked synthetic capabilities. No real API key or database password was
  reported opened. The corrective boundary is an explicit public-evidence
  allowlist; hashing private bytes must stay tool-side without displaying values.
  This records the incident rather than claiming an application leak was fixed.
  Evidence: [T019 handoff](../state/handoffs/T019.md).
- **T020 live evidence is missing:** offline negatives do not establish actual
  agent mounts, UID/capabilities, secret isolation or zero database writes after
  rejected calls. The live suites and effective-container proof remain unrun.
- **OpenRouter is planned, not implemented:** adapter, API-key isolation, provider
  eligibility, spend accounting and hosted invoice success still need their DAG
  gates. These are unfinished features, not newly discovered bugs.
- **Host constraints are not MCPBench regressions:** the NVIDIA driver/library
  mismatch and unhealthy Immich ML service were preexisting observations. Resource
  admission failures must not be bypassed or disguised as an application fix.
  Evidence: [Node 1 audit](NODE1_AUDIT.md).

## Updating this log

Keep IDs stable. Add the trigger, impact, smallest correction and evidence for each
new finding. Move an entry to **Fixed** only after its required review/testing and
integration; candidate tests or a proposed UUID design alone are insufficient.
Preserve failed-run evidence and record scope limitations instead of deleting the
history when a fix lands.
