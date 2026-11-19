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
