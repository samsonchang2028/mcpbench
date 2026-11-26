# MCPBench bugs: fixed and open

Last reconciled: 2026-11-19. This is the bug history, not a replacement for the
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

## Telemetry repairs now integrated

| ID | Task / status | Problem and correction | Evidence and limits |
| --- | --- | --- | --- |
| BUG-003 | T021 / **Fixed in source** | Copied named traces doubled usage (11/3 became 22/6). New Event v2 writers assign UUIDv4 stream IDs once per invocation; validation scopes identity/sequence/clocks/calls to the stream and rejects duplicated inputs/conflicts before aggregation. Distinct invocations and genuine retries remain counted. | Candidate `b4e6a9b`, integrated through `825380f`; independent [review](../state/reviews/T021-stream-review.md) APPROVE and [40 telemetry tests](../state/reviews/T021-stream-tester.md) PASS. Historical v1 remains readable; equivalent complete legacy copies are detected, but arbitrarily modified/partial legacy copies cannot prove UUID identity. No historical evidence was rewritten. |
| BUG-004 | T021 / **Fixed in source** | Trace evidence with 30/8 tokens previously produced zero summaries; known-zero/unknown distinctions and missing-component counts were wrong. Aggregation now derives counters from observed events with explicit missing-data handling. | Metrics helper integrated at `a8393be`; cumulative candidate `b4e6a9b` independently reviewed/tested. [Core results](../state/reviews/T021-stream-core-tester.md), [independent telemetry results](../state/reviews/T021-stream-tester.md). Live hosted usage remains unproven. |
| BUG-005 | T021 / **Fixed in source** | Integer-only artifact encoding rejected valid fractional metrics. A finite JSON wire encoder now accepts schema-valid fractions while financial/hash canonicalization stays strict. | Helper integrated at `a8393be`; independent review and tests cover fractions, NaN/Infinity rejection and preserved integer financial/hash inputs. [Core results](../state/reviews/T021-stream-core-tester.md). |
| BUG-041 | T021 / **Fixed in source** | Partitioning traces by source detached interruption markers from operations; recursive metrics failure could lose the terminal summary/control result. Correlation-complete groups now survive MCP refresh; corrupt metric inputs persist explicit incomplete/quarantined failure evidence before cleanup. | Original P1 at `1373130`, corrected `b4e6a9b`, integrated `825380f`. [Independent review and recheck](../state/reviews/T021-stream-review.md), [three independent lifecycle regressions](../state/reviews/T021-stream-tester.md) PASS. No successful comparison is inferred from invalid telemetry. |

Evidence for BUG-001/002: [T020 task](../state/task-context/T020.md),
[current DAG acceptance](TASK_GRAPH.md), and the saved candidate
[security test](../.worktrees/T020/tests/security/negative_test.go).
Evidence for BUG-003/004/005: [T021 task and reproduced gaps](../state/task-context/T021.md),
[metrics candidate](../.worktrees/T021-metrics/eval/runner/metrics.py), and
[independent telemetry tests](../.worktrees/T021/tests/telemetry/).
Worktree links are local development evidence and may move after integration.

The original UUID candidate `1373130` passed tests but failed source review on
BUG-041. Corrective candidate `b4e6a9b` then passed independent source review,
40 telemetry tests, three targeted lifecycle regressions and 187 core Python
checks. All Go packages passed on its unchanged Go source; integrated main also
passed the security Go suite, 40 telemetry tests and five security Python tests.

These are source/offline fixes. The live security suites remain UNRUN, and no
OpenRouter adapter, hosted usage/cost or live-model success is established here.
Details and exact candidate/test revisions remain in the linked reports.

## Current hosted-contract findings

| ID | Task / status | Problem and correction required | Evidence and limits |
| --- | --- | --- | --- |
| BUG-042 | T042 / **Fixed in source** | Flooring raw capacities before checking the lifetime ceiling hid amounts such as `$10.0000000001` and raw remaining-balance fractions above their key limit. Exact raw comparisons now precede flooring. | Original `df00835`; corrected `a449880`, integrated `60db967` as part of accepted `eceb345`. [Independent tests](../state/reviews/T042-tester.md) and [review](../state/reviews/T042-review.md) preserve the original failure and passing regressions. No real provider request/charge was involved. |
| BUG-043 | T042 / **Fixed in source** | Unconditional identity equality discarded failed drift records and lacked typed malformed-token evidence. Terminal invalid-response records now retain actual identity, known costs and bounded observations while excluding invalid token metrics and comparison eligibility. | Original `a449880`; corrected `eceb345`, integrated `c6ff8e0`. [Review/recheck](../state/reviews/T042-review.md) and [independent regressions](../state/reviews/T042-tester.md) PASS. Invalid outcomes cannot authorize subsequent calls. Runtime enforcement remains T043/T044. |
| BUG-044 | T042 / **Fixed in source** | Requiring every call to succeed rejected completed workflows after a charged transient failure and successful retry. Completion now allows only genuine immediate bounded recovery with final success, preserving every call and charge. | Original `a449880`; corrected `eceb345`, integrated `c6ff8e0`. [Review/recheck](../state/reviews/T042-review.md) and [independent regressions](../state/reviews/T042-tester.md) PASS; permanent, unknown-charge and invalid-response failures cannot become completion. |

## Reopened hosted input boundary

| ID | Task / status | Problem and correction required | Evidence and limits |
| --- | --- | --- | --- |
| BUG-045 | T042 / **Fixed in source after reopening** | The fixed launch supplied only config/admission hashes, not the actual pre-call values. A closed HostedInvocation now carries concrete request/config/admission and one reserved grant through the existing request file; pure validation works before calls/results exist and binds launch/bundle/hash/size. | Original eceb345; corrected ae5449f integratedd1b27f9. [Independent review](../state/reviews/T042-review.md) APPROVE, [23 independent tests](../state/reviews/T042-tester.md) and209 core Python PASS. No additional mount, global ledger history, secret value or implicit local fallback; actual runtime remains T043/T044. |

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
- **T020 fixture prerequisite:** live cross-tenant proof needs two independently
  valid tenants. The existing trusted `db.manage.fixture()` singleton and metadata
  checks intentionally reject a second tenant. This is unfinished test support,
  not a demonstrated isolation breach. Do not relabel a fixture or bypass the
  check; review an allowlisted fixture extension before execution.
- **T020 live evidence is missing:** offline negatives do not establish actual
  agent mounts, UID/capabilities, secret isolation or zero database writes after
  rejected calls. The live suites and effective-container proof remain unrun.
- **OpenRouter implementation is in progress:** adapter, API-key isolation, provider
  eligibility, spend accounting and hosted invoice success still need their DAG
  gates. These are unfinished features, not newly discovered bugs.
- **Host constraints are not MCPBench regressions:** the NVIDIA driver/library
  mismatch and unhealthy Immich ML service were preexisting observations. Resource
  admission failures must not be bypassed or disguised as an application fix.
  Evidence: [Node 1 audit](NODE1_AUDIT.md).

## T043 findings and scoped corrections

| ID | Status | Trigger, impact and correction | Evidence / remaining gate |
| --- | --- | --- | --- |
| BUG-046 | Fixed contract | Requiring directory `st_nlink == 1` rejects ordinary Linux output directories. Record actual positive directory counts; retain exactly one link for regular files. | Candidate `8fc6adb` integrated `05488af`; independent [review](../state/reviews/T043-contract-errata-review.md) APPROVE and [91 checks](../state/reviews/T043-contract-errata-tester.md) PASS. Actual runtime mount proof remains gated. |
| BUG-047 | Fixed in source | ArtifactRef validation of bare child-output/proof filenames rejects valid collection and private configuration. Use guarded file readers without weakening general artifact references. | Integrated `e4dbf6a`; independent host review and actual file-boundary/collector checks PASS. |
| BUG-048 | Fixed in source | Equating global retry count to model retries rejects a valid tool retry. Bound the model component and reconcile tool retry markers against actual core events. | Contract `8fc6adb` integrated `05488af` after independent review and 91 checks; runtime reconciliation integrated `e4dbf6a` with independent retry-provenance checks PASS. |
| BUG-049 | Fixed fixture | Synthetic Go sample changed admission/grant bindings while retaining an old reserved-ledger hash. The host correctly rejects it. Regenerate consistent fictional inputs and ledger receipts; never repair recorded run evidence silently. | Fresh sample `/tmp/mcpbench-t043-go-sample-20261119-resume` independently passed actual Go-artifact collection/metrics and evaluator-conjunct checks; source integrated `e4dbf6a`; all offline T043 gates passed. |
| BUG-058 | T044 / **Fixed in source** | Five paid T044 probe attempts (2026-11-22 00:53–16:50Z) ended `protocol_error` with 0 model calls and **$0 spend**. Without `--exposure`, the hosted agent uses the legacy `smoke3` exposure, which admits only the three smoke tools; `baseline-project` grants nine read tools, so the agent's own catalog check failed closed before the first model request. Reproduced unpaid: scripted `smoke-invoice` passes, scripted `baseline-project` (read_only) fails identically. The probe now passes a trusted `--retrieval` selection (`full_context`, catalog 10, `reported=false`). Also: launcher stderr detail is limited to digit-free lowercase phrases so key-shaped text is never printed. | Attempts under `artifacts/private/t044-probe-20261122-*`; unpaid repro `artifacts/private/t044-diag-smoke-1657`. After the fix, four attempts (17:03–17:17Z) got HTTP 429 `Provider returned error` from the pinned `deepinfra/bf16` endpoint on the first call ($0). With the operator's approval the pin moved to `amazon-bedrock/eu-west-1` (ZDR, tools+reasoning supported, $0.07/$0.15 per M); every benchmark run must use the same pin. |
| BUG-059 | T044 / **Fixed in source; operator-approved rule change** | (1) OpenRouter generation records carry no `provider_endpoint_slug` (observed 2026-11-22), so the agent's identity check rejected every reply. Approved rule: accept when `provider_name` equals the pinned endpoint's listed provider, the final `provider_responses` entry succeeded (non-BYOK, UUID `endpoint_id`), and the slug is the request's `provider.only` pin; the host requires one `endpoint_id` across all settled runs (`openrouter-ledger/endpoint-pin.json`). **Limitation:** Bedrock regions share one provider name, so the `eu-west-1` region is pinned by request, not proven; the record reports `data_region: global`. (2) `join_core` rejected an empty MCP stream, stranding grants for runs that end before any tool call; MCP may now be empty when the agent stream is present. (3) Per-run ledgers made every run after the first charge fail `hosted_key_other_consumer`; all paid runs now share `artifacts/private/openrouter-ledger`. The stranded 20:35Z grant ($0.00003479) was settled by `scripts/t044-probe/reconcile_attempt.py` through the live host verifier (dry-run proof first) and adopted as the shared ledger. | Proof `6e5d91bc…`, ledger `e249e24b…`. |
| BUG-060 | T044 / **Fixed in source** | `Launcher.quota()` walked the attempt tree with `stat()` while the evaluator child published by temp file + link + unlink; an entry vanishing mid-walk raised `FileNotFoundError`, the transport killed the healthy finalize child (exit 137, `timed_out` after 1.5 s) and the launcher quarantined a run whose settlement was already verified (T044 20261123-0220: 4 model / 3 tool calls, `settlement_verified: true`). The walk now uses `lstat` and skips vanished entries; symlinks and non-regular files are still rejected. Separately, generation records lag completion by >5 s, so agent identity waits up to 30 s. | Attempt `artifacts/private/t044-probe-20261123-0220`; regression `launcher.test_run.test_quota_tolerates_entry_unlinked_during_walk`. |
| BUG-061 | T045 / **Fixed in source (grader false negative)** | `grade_replay` compared the served invoice to the snapshot with exact string equality; the Go server trims trailing fractional zeros in `created_at` (`.78138Z`) while the snapshot keeps six digits (`.781380Z`), so ~1 in 10 replays falsely failed. `created_at` now compares as an instant; every other field still compares exactly. T045 attempt `run-t045-dev-004` (agent, server and verifier all correct) is retained with its immutable `replay_pass=false` verdict and reported as a grader false negative, not regraded. | `eval.grading.test_oracle.SameInvoiceTest`. |
| BUG-062 | T045 / **Fixed in source** | Export marked `routing_verified=false` / `routing_mismatch` when a usage row's provider identity was simply unreported (lagging generation record). Unreported identity is now `routing_verified=null` with null reason `not_reported`; schema v1 regenerated (one added null reason). | `run-t045-dev-007`. |
| BUG-063 | T045 / **Fixed in source (operator-approved contract change, 2026-11-23)** | OpenRouter generation records can lag the completion by minutes (observed ~13 min); the agent required in-loop identity, so 3 of 10 T045 attempts failed for infrastructure reasons. Now: after a 5 s wait the agent accepts the reply with `identity_missing_reason`/`provider_missing_reason` = `identity_pending` (contract: allowed only on `success` with a generation id, both fields together); join_evaluation no longer bakes settlement into the evaluator verdict; the export (single comparison authority) requires host-verified settlement, live or late. A grant held `unknown` can move to `settled` only via `HostedLedger.reconcile_held` with a host proof matching the proposed settlement (generation records, exact charge, key usage, endpoint pin); `reconcile_attempt.py` then writes `evidence/hosted-settled-late.json`, which the export verifies against the bundle's grant. Schema v1 +1 enum value (two fields), manifest hash updated. | Go `TestLaggingIdentityIsPendingNotFailure`; `contracts.tests.test_hosted_contracts.IdentityPendingTest`; `launcher.test_hosted_ledger.test_held_grant_reconciles_only_with_matching_proof`; `eval.export.test_export.test_late_settlement_proof_verifies_held_attempt`. |
| BUG-064 | T024 / **Fixed in source** | A quarantined launch never stopped its receipted MCP/gateway containers, which kept loopback :18081 bound and broke the next stack start. The quarantine handler now calls `DockerTransport.abandon`: keep each service log when readable, then kill and remove exactly the receipted CIDs (never volumes); quarantine stands regardless. | `launcher.test_run.test_quarantine_abandons_receipted_services`, `test_abandon_kills_only_receipted_service_cids`. |
| BUG-065 | T033 / **Fixed in source (wiring; contract limit raised)** | The hosted launcher refused the integrated 100/1000-tool catalogs (`hosted_retrieval_catalog_unserved`), never passed `--catalog-size` to the MCP server, capped indexes at 1 MiB (the 1000-tool production index is ~4.5 MB) and mounted indexes through the 1 MiB artifact writer. Now: sizes 10/100/1000 select, indexes are discovered in `catalog/v1` and `catalog/scaled` and bound to the size's hash-pinned catalog (scaled manifest = served manifest), the MCP server starts with `--catalog-size`, the index copy is an owner-only exclusive file re-verified through the held descriptor, and the HostedLaunch mount `size_bytes` maximum is 8 MiB (v1 and its v3 copy; manifest hashes updated). Request/auth/key mounts keep their exact-size checks. | `launcher.test_hosted_pinned.test_scaled_catalog_selections`, stale-index rejections, tampered-copy test. |
| BUG-066 | T033 / **Fixed in source** | Two more ten-tool assumptions on the scaled path, each found by pilot v1 attempt 1 at $0: the v2 runtime manifest restricted `index_file` to `catalog/v1/` (`hosted runtime shape`, pre-reservation), and both the launcher and the evaluator stamped every agent request with the ten-tool `billing-baseline` catalog id/hash, so the agent rejected the scaled listing as `index_stale` before any model call. The runtime pattern now allows `catalog/(v1|scaled)/`; `eval.runner.hosted.request_catalog(size)` supplies the served catalog identity (pinned to the served manifests by test) to the launcher request, the evaluator's independent request rebuild and the evaluation row. Pilot v1 (`docs/benchmark/pilot/t033-pilot-v1.json`, one attempt) is retained as the wiring-failure record; pilot v2 uses fresh ids with the same seeded design. | `eval.runner.test_hosted.RequestCatalogTest`; `artifacts/private/t033-runs/attempts/run-t033-pilot-001`. |
| BUG-067 | T044–T033 / **Fixed in source** | The launcher copies an empty trace as the one-byte placeholder `\n`, but `Artifacts.read_jsonl` parsed that line as JSON and raised, so every hosted run that ended before its first tool call failed bundle collection (`hosted_evidence_incomplete`), was quarantined and stranded its grant `reserved`. This, not only the empty-MCP join rule (BUG-059), stranded T044 20:35Z/02:16Z and pilot v2 attempt 1. `read_jsonl` now reads exactly that whole-file placeholder as an empty stream; any other blank or malformed line still fails. | `eval.runner.test_artifacts.EmptyStreamPlaceholderTest`; `run-t033-pilot2-001`. |
| BUG-068 | T033 / **Fixed in source (operator reconciliation path)** | A dispatched request whose reply is lost (`response_lost`, no generation id) holds its grant `unknown`, and the generation-record verifier cannot prove anything, so the pilot cohort stalled (`run-t033-pilot2-006`). `HostedLedger.reconcile_lost` + `scripts/t044-probe/reconcile_lost.py` settle such a grant only after ≥10 min, from three identical host-fetched key-usage readings 60 s apart, at exactly usage − prior settled (within the grant); bodies and proof are retained. The pilot runner tries it after the generation verifier. | `launcher.test_hosted_ledger.test_lost_response_reconciles_within_grant_only`. |
| BUG-069 | T033 / **Fixed in source** | The MCP server opens its trace file on the first tool call, so an attempt that ends before any tool call (context overflow, hierarchical routing failure, early protocol error) has no MCP trace; the launcher counted the missing file as `trace_error` and quarantined the attempt right after settle-grade (`original_trace_incomplete`), before finalize. ~20 of the first 38 pilot v2 attempts were quarantined this way; their agent outcomes are intact and they are retained as quarantined rows. A missing MCP trace is now an empty stream; a missing agent trace is still incomplete evidence. | `launcher.test_run.test_absent_mcp_trace_is_an_empty_stream_not_quarantine` (fails on the old code). |
| BUG-070 | T033 / **Fixed in source** | The launcher capped each post-agent evaluator step (settle-grade, finalize) at 5 s. A 1000-tool finalize takes ~4.4 s when it succeeds (`run-t033-pilot2-045`) and exceeded 5 s for full-context 1000 (`run-t033-pilot2-042/043`: evaluation written, result not delivered, quarantined). Those steps now get up to 10 s, still bounded by the contract's 30 s post-agent window; the verifier stays at 5 s. | `launcher.test_run` timeout assertion. |
| BUG-071 | T033 / **Fixed in source (contract rule narrowed too far)** | The BUG-063 rule allowed `identity_pending` only on `success`, but the agent truthfully marks any row with a generation id whose record is unpublished. `run-t033-pilot2-070` had an `invalid_response` row (Bedrock reported reasoning 396 > completion 392 tokens) with pending identity, so bundle collection failed and its grant was stranded `reserved`. `identity_pending` now requires a generation id on any status; comparison validity is unaffected (invalid rows already invalidate). | `contracts.tests.test_hosted_contracts.IdentityPendingTest`. |
| BUG-072 | T024–T034 / **Fixed in source before any held-out attempt** | The agent never populated `final_answer.record_ids`, which `grade_answer` requires for read tasks (`read_result_ids`). Every read task was therefore graded a wrong answer regardless of the model's reply: e.g. T044 and a post-amendment hierarchical check both answered the correct `PRJ-7F3A` and failed. Rule now: with no saved draft, record_ids are the business IDs written in the final answer text (whole tokens, order of first appearance, deduplicated) that the agent actually received as a `*_id` value in a successful tool result during the run. Recorded as preregistration Deviation 1. T044/T025/T045/T033 read-task answer verdicts are retained as recorded and noted as affected. | `internal/agent/answer_test.go`. |
| BUG-073 | T034 / **Fixed in source (reconciliation path)** | `run-t034-005` had two replies with generation records and one lost reply (`response_lost`); the generation verifier needs every cost and the BUG-068 path needed no generation ids, so neither could settle it and the campaign stopped (`ledger_blocked`) after attempt 5. `reconcile_lost.py` now verifies each generation-bearing reply exactly as host settlement does (identity, BYOK, endpoint pin, charge) and settles the stable key-usage delta, required to lie in [verified charges, grant]; `HostedLedger.reconcile_lost` accepts generation ids only with `verified_generations=True`. Host-side only: campaign images unchanged. | `launcher.test_hosted_ledger.test_mixed_lost_response_requires_verified_generations`. |
| BUG-074 | T034 / **Fixed in source (launcher + ControlChain rule)** | BUG-070 widened the settle-grade/finalize transport timeout to 10 s but the launcher (`launcher/run.py`) and `contracts/validate.py` still compared the child's host wall clock (container start + teardown included) with `operation_timeout_ms` = 5 s. 1000-tool finalizes took 5.24, 6.02 and 5.48 s, so `run-t034-011`, `-012`, `-027` were quarantined (`evaluator_deadline` → `launcher_incomplete`) after grading and verified settlement. Both checks now use the 10 s post-agent step allowance (`POST_AGENT_STEP_MS`); the per-operation timeout inside the evaluator is unchanged. Preregistration Deviation 3. | `launcher.test_run.test_slow_finalize_within_step_allowance_completes`; `overdue` subtest now 11 s. |
| BUG-075 | T034 / **Fixed in source (runner)** | The campaign runner exited with a traceback when the pre-launch `/api/v1/credits` check hit a transient DNS failure (`BudgetUnavailable: transport error gaierror`) before attempt 28. `hosted_runner.credits_ok` retries transport errors 10 × 30 s (before admission, reservation or any artifact) and re-raises other errors. | Inline check: two `gaierror` then success → True; HTTP 401 → raised. |
| BUG-076 | T034 / **Fixed in source (ledger verification)** | `HostedLedger.snapshot()` re-validated (JSON Schema + canonical hash + transition rules) every stored snapshot on every open and snapshot; each snapshot holds all grants, so cost was quadratic (542 rows, 39 MB, ~14 s per call at 260 grants). The pre-agent delay crossed the agent's 60 s key-freshness bound and `run-t034-167`'s agent refused its invocation (exit 2, no output). Snapshot now keeps a verified-prefix cache (`verified.json`, 0600, per-row sequence/hash/SHA-256 of raw bytes); byte-identical cached rows skip re-validation, changed/removed cached rows or a malformed cache fail closed, new rows are fully verified. Preregistration Deviation 4. | `launcher.test_hosted_ledger.test_verified_prefix_cache_skips_only_byte_identical_rows`, `test_cache_removal_reverifies_and_corrupt_cache_fails_closed`; real ledger open 13.9 s → 0.13 s. |
| BUG-077 | T034 / **Fixed in source (reconciliation path)** | An agent that exits before creating its model client leaves the grant 'reserved' with no hosted result, which no reconciler accepted, so the runner stopped (`ledger_blocked`). `reconcile_unstarted.py` + `HostedLedger.reconcile_unstarted` settle such a grant at exactly zero only if the agent exited non-zero with an empty output directory, the grant has no request/generation ids, and three stable key readings equal the prior settled total; added to the runner's reconcile chain. | `launcher.test_hosted_ledger.test_unstarted_reservation_settles_at_zero_only_when_reserved`. |
| BUG-078 | T034 / **Documented rule (no code change)** | The campaign runner's resume rule was implicit: it skips only attempts that have a run directory, so a pre-launch abort (no run directory, no grant, no model call) runs on the next resume, possibly out of order. Adopted explicitly in PREREGISTRATION Deviations 3–5 as the not-started rule; it applied to attempts 15, 28, 111 and the 25 endpoint-outage refusals (274, 275, 278–300). Each executed exactly once; the planned order index is kept and execution position is visible in plan timestamps. | All 450 run_ids have exactly one settled grant (ledger check 2026-11-25); export rows 450, one per planned order. |
| BUG-079 | T034 / **Candidate fix in source (worktree branch, pending review); T034 rows unchanged** — `GenerationSettlement` now has a 10 s whole-call wall-clock deadline (`SETTLEMENT_DEADLINE_S`, injectable clock) across all generation-id and key-usage lookups, never starts a retry wait that would end past it, never starts a lookup unless its 5 s fetch timeout still fits (live lookups use a 5 s socket timeout), and raises `hosted_generation_unavailable`. The ledger turns the raise into a held grant and `reconcile_attempt.py` writes late proof. What holds: if every lookup answers within its 5 s timeout the verifier ends within 10 s and settle-grade/finalize keep at least 20 s of the 30 s window; the socket timeout is per blocking operation, so a lookup that stalls in several operations (connect, TLS, read) can still overrun the deadline. `reconcile_attempt.py` inherits the same 10 s per-invocation deadline; the T033/T034/T048 reconcile chain re-invokes it every 60 s for up to 1500 s, so a record that lags longer than 10 s is settled on a later pass. Regression: `launcher.test_hosted_profiles.SettlementDeadlineTest`. Original finding: | When generation records lag, the host's settlement wait runs inside the 30 s post-agent window, so settle-grade starts with `remaining_ms` 0 and the launcher quarantines `launcher_incomplete`; the cost later settles (reconcile_attempt.py) but no grade exists. 20 T034 rows (017, 018, 025, 045, 077, 078, 108, 159, 168–170, 208, 261, 264, 265, 267, 271, 273, 285, 427) are `evaluation_missing`, comparison-invalid, failures in the all-planned set. Proposed fix for future campaigns: settle after grading, or exclude the settlement wait from the evaluator budget. | settle-grade-request.json `elapsed_ms` 31 347–73 753 across all 20 rows (e.g. 169 = 73 753), `remaining_ms` 0 in every one. |
| BUG-080 | T048 / **Fixed in source** | OpenRouter generation records for Gemma name the dated snapshot `google/gemma-4-31b-it-20260402` while the chat response names `google/gemma-4-31b-it`; host settlement required exact equality, so every P2 grant stayed held and the probe stopped `ledger_blocked` after attempt 1 (no wrong settlement; fail closed). `GENERATION_MODEL_SNAPSHOTS` accepts exactly that snapshot for P2 only; P1 still requires its own id. | `launcher.test_hosted_profiles.test_p2_generation_snapshot_name_accepted_only_exactly`, `test_p1_generation_snapshot_suffix_still_rejected`. |
| BUG-081 | T051 / **Fixed in source** | `contracts/hosted-runtime/v2/schema.json` `HostedRuntimeManifestV2.index_file` allowed only `catalog/(v1|scaled)/…`, so every ranked catalog-v2 attempt was refused before launch with `hosted runtime shape` (attempt `run-t051-001`: no run directory, no model call, no spend; runner stopped). T049 offline tests never drove the hosted lifecycle with a v2 selection. Pattern now admits `catalog/scaled-v2/`; schema hash updated in `contracts/manifest.json`. | `launcher.test_hosted_retrieval_v2.HostedLifecycleV2` (fails on the old schema, passes on the new). |

## Additional T043 findings — accepted offline corrections

- **BUG-050 — Fixed in source:** JSON-escaped secrets could enter a response hash before
  literal redaction. Go candidate `86229cf` hashes recursively sanitized parsed
  JSON, or a closed failure projection when parsing fails. Final source integrated `e4dbf6a` after independent review and tests;
  live credential boundary remains T044 UNRUN.
- **BUG-051 — Fixed regression:** accepting Unicode object keys in Go
  canonicalization contradicted the frozen ASCII-key rule in `contracts/PROTOCOL.md`
  and Python validator. Independent tester retained the specified rejection;
  repair `321a9d4` restores it while retaining correct negative-zero normalization;
  integrated `e4dbf6a`, independent Go checks PASS.
- **BUG-052 — Fixed P2:** after a valid known-cost ledger settlement, an acknowledgment
  write failure reports `reservation_released=False` even though settlement
  succeeded. Independent static review found the durable validated bundle and
  exact cost settlement prevent a spending-cap bypass; error-status truthfulness
  is corrected in candidate `8637939` with focused failure-injection coverage and independent static recheck. No new durable spending guard is required for this alone.

- **BUG-053 — Fixed P1:** the shared hosted loop increments `model_calls` before
  the adapter can reject an oversized payload without HTTP. A valid failed result
  then disagrees with zero (or fewer prior) call/usage records, so host settlement
  rejects it and holds the grant even when dispatched charges are known. Correct
  actual-dispatch accounting without decrementing ambiguous transport failures;
  test initial and later-turn preflight rejection. Independent finding:
  [Go review](../state/reviews/T043-go-review.md). Repair `79f9480` integrated `e4dbf6a`; final independent review APPROVE and
  actual zero/known-cost release versus unknown hold/next-admission tests PASS.
  [Independent evidence](../state/reviews/T043-integration-tester.md).

## Open operator monitoring issue

- **BUG-054 — Fixed (6199aa2, integrated 2026-11-21):** was open P2: the ad hoc outer runtime monitor checks
  completion only before sleeping. It can record an abort and attempt a signal
  after the runner has completed. The T021 retry exited0 with complete artifacts
  but retains its late resource flag; exact signal timing is unproved. Independent
  review accepts functional trace verification and excludes this diagnostic from
  research comparisons. Future monitoring must repoll, record trigger/exit/signal
  outcomes, and preserve the existing thresholds before live model probes.
  [Resource review](../state/reviews/T021-runtime-resource-review.md),
  [independent functional tests](../state/reviews/T021-runtime-tester.md).

## T046 candidate finding

- **BUG-055 — Resolved (reviewed `6d7b7a5`, integrated `2ac7d13`; actual PG proof state/reviews/T046-runtime.md — cleanup reachable only after all five settled snapshots are captured and compared):** was open P1 / candidate only: security harness cleanup at candidate
  `6c8ea27` checks diagnostic before/after snapshots, then seals and resets without
  comparing settled state. A late write committed after the diagnostic capture
  could be erased and falsely pass the no-write test. Independent review requires
  acknowledged fencing and complete, identity-bound settled snapshots for ALL
  five runs, compared before ANY reset. Any late change or uncertain capture must
  preserve every run and evidence. No PG deployment occurred. Source repair and
  independent late-on-seal/misbound-final-snapshot regressions are in progress.
  [Review](../state/reviews/T046-review.md).

- **BUG-056 — Resolved (`6d7b7a5`; actual peer PG proof PASS, state/reviews/T046-runtime.md):** was P1 candidate compatibility fix: initial peer fixture version
  security-peer-1 violated the unchanged control-table CHECK fixture_version='1'.
  Offline fakes and baseline-only PG tests missed peer insertion compatibility.
  First real PG trial prepared/activated baseline then failed peer preparation;
  evidence is retained and authority is being positively fenced. Source6d7b7a5
  uses peer's own version1 with new literal full/seed pins, preserving its distinct
  fixture ID/tenant and all bootstrap/migration/oracle bytes. Independent tests
  now read/pin actual bootstrap constraints; fresh actual peer PG proof remains.

## T044 finding

- **BUG-057 — Fixed (verified live 2026-11-23, T044 run 20261123-0223: four TLS calls succeeded):** was open P1 / pre-probe: the agent image runtime stage (debian
  bookworm-slim) has no CA bundle and the Go OpenRouter client embeds no roots,
  so the first hosted call would fail TLS verification after the grant is
  committed, holding it for operator reconciliation. Found by inspecting image
  sha256:499d0db… (`/etc/ssl/certs/ca-certificates.crt` absent). Candidate fix
  copies the builder's pinned bookworm CA bundle into the agent stage only;
  verification never relaxes. Needs a rebuilt agent image and the T044 probe.

## Updating this log

Keep IDs stable. Add the trigger, impact, smallest correction and evidence for each
new finding. Move an entry to **Fixed** only after its required review/testing and
integration; candidate tests or a proposed UUID design alone are insufficient.
Preserve failed-run evidence and record scope limitations instead of deleting the
history when a fix lands.
