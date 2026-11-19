# T043 hosted Python lane — independent review

Reviewed 2026-11-19. Implementation: `fc4740977f31176c34e12cdc93d3da8a9b7c8e19`; reviewed clean integrated tree: `9647609` in `.worktrees/T043-host`; base: `5a7a77f`. The latter commit incorporates the separately accepted BUG046/BUG048 errata, reviewed here only for integration.

Verdict: **BLOCKED for acceptance pending independent execution evidence**. Static source review found no P0/P1 issues. The P2 observation below does not require an additional spending guard. Full T043 remains incomplete.

## Findings

**P2 — Post-settlement acknowledgment failure is recorded as an unreleased reservation.** `launcher/hosted.py:299–302`: if `ledger.settle(bundle)` returns successfully and publication of `evidence/hosted-settled.json` then fails (quota, filesystem error, existing immutable destination), the catch writes `reservation_released=False`. The durable ledger has already transitioned to settled, including release of unused capacity, and a later fresh admission can reserve against that settled balance. This marker and the nearby blanket hold/quarantine comment misdescribe the actual outcome and can mislead operator reconciliation.

This is **not an unknown-charge or unaccounted-spend finding**: collection first validates the complete bundle and core evidence; immutable bundle and metrics publication precede settlement; settlement independently validates the bundle against the exact reserved snapshot and its predecessor; committed settlement retains all known charges. Missing acknowledgment prevents evaluator eligibility. There is no contract reason to hold known, fully accounted costs merely because an eligibility receipt failed to publish. A crash within ledger commit/tip publication separately fails closed on reopen.

Smallest useful fix: distinguish completed durable settlement from acknowledgment publication in the error record and documentation. Set a local settlement-completed flag only after `settle` returns; represent a failing settlement operation as unconfirmed rather than asserting rollback. Record acknowledgment failure separately. Preallocating the acknowledgment slot can reduce this failure window, but a new cross-run spending guard is not needed solely for this case.

## Reviewed boundaries

- Host-only SQLite sessions serialize admission across processes, require existing provisioned storage, pin key/tranche identity, validate chained snapshots, retain reserved/unknown holds, and use FULL synchronous commits plus a separately fsynced tip. The documented privileged rollback of both trusted artifacts remains an explicit limit.
- Reservations precede evaluator preparation. Admission binds config/proofs/ledger/grant, checks raw decimal capacity before conversion, and repeats proof freshness and exact reserved-state checks before agent launch. Production proof pins attest operator review/integrity rather than falsely claiming independent provider authentication.
- Key sources are opened without reading key contents, checked for fixed UID/GID1000, mode0400, regular type, single link, size and private containment; sources remain open through child completion. Only agent/run receives the key mount; the inherited verifier command remains model-free. Effective Docker descriptor binds and isolation require T044 verification.
- Runtime metadata preserves historical oracle task bytes and records hosted budgets explicitly, with distinct hosted and private evaluator hash domains. Hosted validity is joined as a conjunct; independent business grading remains authoritative.
- Collection requires the fixed result/core/hosted artifacts, exact embedded AgentResult agreement, model/core stream linkage and tool retry reconciliation. Parent confirmed the Go lane exports the approved `hosted-calls.jsonl` journal through the existing output mount. Missing or malformed artifacts leave the reserved grant intact before settlement.

## Missing evidence and limits

No tests, application execution, Docker, network operations, credential reads, or production changes were performed in this review. Existing test source was inspected, including synthetic lifecycle, artifact boundary and ledger reopen/rollback cases; inspecting those tests is not a passing result.

Independent cached Python and cross-language integration results for this exact host candidate are still required. Focused execution should include a valid marked tool retry, combined retry rejection, settlement acknowledgment publication failure, missing/crashed-agent evidence and unknown holds, concurrent admission, rollback/corrupt/missing ledger state, proof freshness/pin rejection, source permissions/alias rejection, and legacy evaluator/launcher regressions. Runtime mounts, actual provider provenance/key ceilings, DB isolation and live compatibility remain T044 UNRUN.

No production files were changed by the reviewer; this report is the only review write.
