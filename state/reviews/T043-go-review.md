# T043 Go lane — independent source review

Reviewed 2026-11-19. Candidate: `321a9d425319abdb96e4edc11a47c6f30d20a4c1` in `.worktrees/T043-agent`, against `5a7a77f`. The accepted contract errata synchronization is included and was checked only for integration. Untracked `tests/openrouter/` is outside the frozen source identity and was not treated as executed evidence.

Verdict: **CHANGES REQUIRED**. One P1 correctness/reliability finding blocks this candidate. No P0 finding. Full T043 remains incomplete.

## P1 — A rejected preflight attempt is counted as a dispatched model request

Locations: `internal/agent/run.go:147–150`; `internal/openrouter/client.go:217–239`; frozen bundle count invariant in `contracts/hosted_validate.py`.

Concrete trigger: pass a valid HostedInvocation whose permitted prompt makes the fully serialized provider payload exceed the adapter's conservative byte bound. A prompt containing 7168 ASCII characters suffices: the hosted request schema allows it, but payload plus its 512-byte framing allowance exceeds 7168. The shared runner increments `AgentResult.counts.model_calls` before invoking `Complete`. The adapter then returns from its payload check without writing a HostedCall/trace record or issuing HTTP. The runner emits a failed AgentResult with model_calls=1; hosted usage and calls are both empty. Shape-only HostedResult validation permits publication, but the required HostedBundle invariant `counts.model_calls == len(usages)` rejects it.

The same mismatch occurs when a later tool turn or retained reasoning makes a subsequent payload too large: already dispatched requests and their exact known charges remain in the evidence, but the final counter includes an additional nonexistent request. Host collection rejects the entire bundle, retains the grant and prevents later admissions. This turns an ordinary bounded context failure into an unrecoverable accounting hold even though dispatch and charges are fully known. The pre-dispatch refusal itself is correct; the counter and final failure artifacts are inconsistent.

The frozen contracts explicitly permit calls=[], usage=[], and an empty hosted trace for a fully observed failed run. The correct zero-dispatch outcome is a real failed AgentResult with model_calls=0, empty hosted request/usage evidence, unchanged actual tool/global-retry counts, and zero known charge; the host can then validate the failed bundle and settle unused capacity. For a later refusal, preserve every actual dispatch and charge exactly once and exclude only the rejected attempt. Do not fabricate HTTP calls, usage, cost or a local model event.

Smallest useful fix: add a narrow dispatch-accounting distinction at the existing Caller seam so the shared loop can distinguish a proven pre-dispatch refusal from a dispatched failed/unknown request. Correct the hosted model-call count before emitting its terminal AgentResult; retain the native path's existing behavior. Avoid blindly decrementing on all errors: transport failures after durable dispatch must still count, and journal/crash uncertainty must continue to hold safely. Preserve the single global retry budget and actual retry semantics. Alternatively return authoritative dispatched-count information from the hosted caller through that same small seam.

Required regression evidence: exercise HostedRunner plus the actual hosted adapter with an initially oversized prompt and with an oversized second turn after one known charged response. Assert no extra HTTP/journal/usage row, exact matching AgentResult counters, a contract-valid failed bundle and correct durable host settlement. Contrast with a lost reply after dispatch, which must count the request and retain an unknown-charge hold. Existing direct adapter oversize tests verify no network dispatch but do not traverse the shared runner's counter or bundle settlement.

## Other reviewed boundaries

- Hosted discriminator/schema validation precedes fixed-path key access and never falls back to native inference; verifier execution does not instantiate the hosted client or read the key.
- Fixed HTTPS endpoints disable configured proxies and redirects. Each paid call fsyncs its call intent and reservation/dispatch trace records before HTTP; lost response or unknown charge stops further requests. Charged transient retry uses a new request identity, the same payload and the shared loop's finite global retry budget.
- Decimal money conversion retains exact numeric lexemes, normalizes bounded exponents and rounds debits upward. Grant/call bounds use integer/big-integer arithmetic; no float is used to authorize spend.
- Response JSON is parsed with duplicate/Unicode/depth/size checks before decoded strings and numeric lexemes are sanitized. Evidence hashes use sanitized projections; malformed JSON is not raw-hashed. Reasoning remains in bounded private conversation state.
- Production identity collection requires exact generation/model/endpoint-slug metadata and fails closed when that optional upstream field is absent. Its availability and authenticated semantics remain T044 UNVERIFIED; provider display names are not accepted as endpoint proof.
- Embedded hosted and historical schema bytes match their source contract files by sha256sum. Canonicalization handles Unicode values, ASCII keys and negative zero as documented. The native adapter retains its existing request settings and verifier behavior by inspection.

## Evidence and limits

No tests, builds, application execution, network calls, Docker operations or credential reads were performed. Parent reports author checks passed; an independent exact-candidate rerun is pending. Source inspection is not test execution or live proof. Required independent Go/Python parity, legacy regression, retry/charge/secret and crash/journal tests remain acceptance evidence to collect after fixing P1. Runtime mount enforcement, provider/key/privacy truth and live compatibility remain T044 UNRUN.

## Focused host P2 recheck requested by parent

Separately inspected commit `863793913312cd5de79a6dbb577dd77ace2873c2` statically. It addresses the prior host review's acknowledgment-window P2: settlement starts as not_attempted, is explicitly unknown while `settle` is in progress, becomes committed only after it returns, and reports acknowledgment failure without falsely asserting an unreleased reservation. A returned unknown ledger state correctly keeps reservation_released=False. The misleading blanket publication-hold comment is corrected. No additional spending guard is needed for that known-cost window. This recheck did not execute its added regression test or review the entire combined `6b0b9c0` candidate.

This report is the reviewer's only write for this assignment.

## BUG053 affected re-review — 2026-11-19

Reviewed repair `79f94807bee2bd55f2dc5c568983d31ef05e95a2` against the original frozen Go candidate `321a9d425319abdb96e4edc11a47c6f30d20a4c1`. Parent identifies combined candidate `83a76a1`; this affected review covers the four-file repair, not a fresh whole-tree review of that combined candidate.

**Static repair verdict: APPROVE. P1 acceptance closure remains BLOCKED pending independent execution and host bundle/settlement evidence.** No new source findings in the affected patch. The original review verdict above records the original candidate and is superseded for this repair's source correctness only.

The new `agent.NotDispatched` marker is returned only from proven preflight refusal paths before any call-intent write: cap/deadline refusal, payload rejection, invalid retry admission, insufficient call bound, UUID failure or call shape failure. Existing stopped/broken paths remain untyped and conservative. Once `c.write(c.calls, call)` begins, journal, phase-record and HTTP failures never return this marker. Lost HTTP replies retain an actual usage row classified unknown and remain counted.

The shared loop corrects its provisional model_calls increment only for hosted calls implementing that marker. A refused model retry also removes only that provisional retry increment. The real prior call, charges and any already observed tool retry remain in their existing counters. Native execution does not take this correction branch. The narrow seam fixes the original initial and later-turn counter mismatch without inventing a request or charge, broad refactoring or weakened unknown-charge handling.

The new test source traverses HostedRunner and the actual adapter for initial refusal (0 dispatched calls), later refusal after one known 220-nanoUSD call and tool selection (1 dispatched call), and lost reply (1 unknown dispatched call). It checks final counters, HTTP sends, usage/call/trace lengths, known charge retention, unknown classification and HostedResult shape, and optionally exports the actual five output artifacts for independent Python validation. These are appropriate targeted checks, but Shape validation alone does not prove HostedBundle or durable settlement acceptance.

No tests or application execution were performed in this re-review. Parent reports author focused and all-Go checks PASS; those reports do not replace the pending independent run. Before closing BUG053/P1, independently validate and settle the exported initial and later failed bundles, assert zero/220 exact charges and released unused capacity, and verify the lost-reply bundle retains its unknown hold and blocks another admission. Preserve exact candidate identities in that evidence. Full T043 and T044 runtime proof remain incomplete.

## Independent test quality review — combined `08cd69c`

Read-only review of exact combined candidate `08cd69c81903847e09d9c395ed9bb5c3fe15dc1e`, comparing its two changed independent tests with `83a76a1`. The changes are limited to `tests/openrouter/workflow_test.go` and `tests/hosted_runtime/test_go_artifact_join.py`. Local Git comparisons show the reviewed Go directories/observability source match repair `79f94807`, and launcher/evaluator/hosted-runtime source match host fix `8637939`.

**Test-quality verdict: APPROVE for validating the BUG053 counter repair and durable settlement/hold state, with the next-admission evidence limit below. Execution and P1 closure remain pending.**

The independent Go cases invoke the real HostedRunner and hosted adapter with injected fake HTTP and synthetic tools, checking actual HTTP send count, final model-call count and usage length for initial and later preflight refusal, retaining the earlier 220-nanoUSD cost. They do not patch production counters or inject a replacement Caller implementation to bypass the affected code.

The Python cases read the exported Go invocation, result, hosted result, HostedCall journal, hosted trace and agent core events through production readers/collector. They preserve all recorded Go bytes: test setup hashes every input file and teardown verifies those hashes unchanged. Reconstruction changes only explicitly synthetic trusted launch and ledger metadata, with exact reserved-ledger/admission hash assertions; it does not repair the invocation, recorded calls, result counters or core events. Collection validates the real AgentResult equality and core linkage. The test then uses a real temporary HostedLedger to reserve the matching grant, settle the collected bundle, close, reopen and compare the persisted state. Expected outcomes are zero calls/zero settled charge, one call/220 settled nanoUSD, and one unknown lost-reply call/full outstanding grant respectively.

This is an offline artifact interoperability and durability test. Its temporary host reservation occurs after the Go fake-transport artifact generation, so it does **not** establish that the actual Go sample ran behind a durable pre-Go host reservation. Synthetic mount/proof metadata and fake provider identity do not establish T044 boundaries. Those limits are compatible with the focused BUG053 regression scope and must remain explicit in acceptance claims.

Remaining bounded evidence gap: `test_actual_go_accounting_settles_durably_with_correct_hold` asserts reopened unknown state/full outstanding capacity but never attempts another admission. Thus it proves the durable hold state, not execution of the subsequent-admission rejection branch on that sample-derived state. To claim that specific behavior, add a fresh correctly rebound admission attempt against the reopened unknown ledger and assert rejection without changing the snapshot; a corresponding settled-case admission can demonstrate released capacity is usable. Parent was notified before execution evidence was finalized.

The test classes are gated by sample-directory environment variables, and the derived classes also inherit the base class's unittest skip marker if the base sample variable is absent. The independent run must set the base variable plus all three scenario variables and report that all intended cases ran; a skipped case is not passing evidence. This review executed no tests, application code, credentials, network or Docker operations, and did not alter the frozen candidate.

## Final affected review — combined `68c9a465`

Reviewed exact combined candidate `68c9a465c943477afcc5c0c9053ce744bb9bbb02` against `08cd69c81903847e09d9c395ed9bb5c3fe15dc1e`. The only change is the independent Python test extension from `ac18d2c`; production source and prior reviewed test paths remain unchanged.

**Final scoped static verdict: APPROVE for the reviewed T043 offline implementation and integration changes. No unresolved P0/P1 source findings remain in this review. Acceptance execution is still conditional on the independent exact-candidate results; this is not a declaration that T043 is DONE.**

The extension closes the identified test-quality gap. After settling and reopening each sample-derived ledger, it builds a new synthetic admission with distinct run/attempt/grant identities, fresh timestamps and the exact current ledger hash. It validates config/admission shapes and checks key, config hash, evidence bindings and identifier non-reuse before reserve. Known-cost cases must successfully reserve a next grant while preserving all prior grants; the lost-reply unknown case must raise LedgerError and leave the reopened snapshot unchanged. These positive controls and binding assertions prevent stale ledger hashes or duplicate grant identities from silently standing in for the intended unknown-charge rejection.

These are trusted synthetic ledger test receipts, not newly authenticated provider proofs. The previous limits remain: artifact bytes stay unchanged, temporary reservation follows fake Go execution, and no live pre-Go host admission/mount/provider boundary is established. The extension does not broaden production permissions or alter accounting.

The parent reports the independent tester is now executing the intended 12 cross-language cases. This reviewer performed no execution and makes no PASS claim for them. BUG053's independent acceptance evidence must record those actual results against this exact candidate, including zero-charge and 220-nanoUSD settlement/reopen/next-admission success and lost-reply unknown hold/rejection. A failure or skip leaves acceptance unresolved. All T044 live checks—effective mounts/UID/key exclusion, actual DB/runtime isolation, authenticated endpoint identity, provider privacy/key ceilings, usage mapping and compatibility—remain UNRUN and gated.

### Independent execution evidence received

The orchestrator subsequently relayed the independent tester's final result for exact `68c9a465c943477afcc5c0c9053ce744bb9bbb02`: **12 sample cases PASS in 0.790 seconds, zero skips, clean frozen HEAD**. The execution verified fresh next admission after settled costs of 0, 220 and 880 nanoUSD, and rejection with unchanged snapshot after the lost-reply unknown hold. The orchestrator also reports the preceding `08cd69c` all-Go and 54 Python checks passed, alongside prior 239+5 unchanged Python regression checks. These are independently executed results relayed to this reviewer, not executions performed by this reviewer; the independent tester's report remains the detailed execution record.

Together with the approved repair and test-quality reviews above, this evidence closes **BUG053 / the P1 raised in this review** for candidate `68c9a465c943477afcc5c0c9053ce744bb9bbb02`. Final reviewed T043 offline source/integration verdict: **APPROVE**, with no open P0/P1 findings in this review scope. This does not mark the full DAG task complete or authorize live activity. All stated T044 live proof limits remain unchanged and UNRUN.
