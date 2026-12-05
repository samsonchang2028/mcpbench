# Current state — deterministic vertical slice accepted

## T052 follow-up complete — 2026-12-05

18/18 attempts valid ($0.27); every preregistered prediction (Addendum B2) matched. Full context
6/6; semantic_top_k k10 and hierarchical k10 3/6 each: they pass the three direct one-tool tasks
and fail all three implied-lookup tasks (budget_exhausted), because one prompt-time retrieval
never exposes the lookup tool; the hierarchical router chose the right domains every time, and
within-domain ranking still missed it. Together with corrected T051 this is the main finding:
ranked retrieval fails exactly when a task needs a tool the prompt does not name. Exports and
analysis under artifacts/{exports,analysis}/t052-v3-*. qbittorrent stopped for the run (owner
restarts it); vm.swappiness still 1.

## Campaign v2 (T051) complete — 2026-12-04

All 270 attempts ran (runner exit 0, every grant settled; 257 comparison-valid; attempt cost $1.07). Export
`artifacts/exports/t051-v2-20261204-0616/attempts.v2.json` (270 rows); preregistered analysis
`artifacts/analysis/t051-v2-20261204-0616/` (seed 20261126, 10 000 resamples, 25 files).
Deviations 2–3 and BUG-082…086 cover the bundle cap, key rotation/per-key ledger, host swap and
RAM (swap emptied, `vm.swappiness=1`, qbittorrent stopped by the owner for the run) and
interrupted/deadline-killed settlement. Comparison-invalid attempts are infrastructure, not re-run.

**Superseded by the BUG-087 regrade (Deviation 4).** A forensic audit found the draft-invoice
task was unpassable (oracle compared line totals with the v1 constant 25000). Corrected primary
result, from `artifacts/exports/t051-v2-20261204-0616-regrade-bug087/` and
`artifacts/analysis/t051-v2-20261204-0616-regrade-bug087/` (no inference rerun): full_context
9/9 at every size (27/27); ranked strategies 42–48 % pooled over k, falling with catalog size
(hierarchical 18/27, 11/25, 9/27). Outcomes are fully deterministic (0 of 90 cell×task groups
vary across repetitions), so the effective sample is 3 tasks per cell and pair-level p-values
and bootstrap CIs overstate precision. Mechanism (audit, confirmed): every ranked failure on the
two read tasks lacked a needed tool in the single prompt-time retrieval (all studio-billable
failures miss `billing_list_customers`); every attempt exposing the needed tools passed.
Distractor competition comes from the 9/99 billing near-duplicates (60–76 % of top-k slots at
1000), not the breadth tools. Five agent timeouts (041, 073, 085, 210, 234) were classed
comparison-invalid rather than counted as timeout failures; outcome-neutral here. Next: the
follow-up with new tasks and an oracle-exposure control; owner restores `docker start
qbittorrent` and optionally `vm.swappiness=60`.

## Paused — 2026-12-01 (campaign v2, T051)

BUG-082 fixed (b5e31da; Deviation 2) and the OpenRouter key rotated ($5 cap). Resumed, then
stopped by PID after two attempts: the resource supervisor aborted both on `swap_sustained`
(exit 6). run-t051-013: no run directory (not started; retried at the end). run-t051-014: run
directory created and hosted grant reserved, agent never ran (launched, comparison-invalid, not
re-run; the runner reconciles it first on resume). Cause is the host, not MCPBench: idle node1
shows a 5-interval swap streak in 90 s (trip at 3), with qbittorrent-nox at ~9.9 GB RSS and 6.3 GB
swap used. Resume only once idle swap is quiet (e.g. qbittorrent paused by the owner); the swap
rule is an IMPLEMENTATION_PLAN safety threshold and was not changed.

## Earlier pause — 2026-11-29 (campaign v2, T051)

Runner stopped cleanly after `run-t051-012` (12/270 attempts; nothing in flight; no owned
containers). Stop reason: the hosted evidence bundle embeds full ledger snapshots (~590 grants),
so it exceeds the 1 MiB document limit and is not written; those attempts become
comparison-invalid (5/12 so far: 003, 008, 009, 010, 011; raw evidence preserved, every grant
reconciled). It worsens with every grant. Proposed fix (not applied; the user's 3 fix passes were
used and a 4th was declined): raise only the hosted-bundle document limit, log BUG-082 and prereg
Deviation 2. The OpenRouter key expired 2026-11-28T17:03Z, so resuming also needs a new key.
On resume the runner reconciles run-t051-012 first, then continues at run-t051-013.

## Active — 2026-11-26 (campaign v2)

T049 (breadth catalog v2 + protocol v2 + v2 description overlay + v2 wiring) and T050
(held-out v2 corpus) DONE, integrated at ad8cbf6 after independent review (APPROVE after one fix
pass). T051 IN_PROGRESS: runner ready; next publish PREREGISTRATION-v2.md, Addendum A indexes,
freeze, admission, detached run. Key: existing OpenRouter key, $4.71 left, expires
2026-11-28T17:03Z. Offline prediction (development tasks): ranked strategies cannot expose the
full needed set at 1000 tools (0/27); reported to the user before launch.

## Active resume — 2026-11-21

**34 / 46 DONE** per `docs/TASK_GRAPH.md`. T020 live proof, T046, T032, T035, LV2/SCALE
offline paths integrated. **Paid chain blocked:** OpenRouter `account_remaining=$0`
(effective spend $0 despite key limit $5); see `scripts/t044-probe/preflight.py`.

**T044:** code APPROVE; `build-only` PASS at `9051642` (`mcpbench-*:t044-probe`;
`state/reviews/T044-build-20261121.md`). Live probe UNRUN until credits. T023 runner
ready (`scripts/t023-live/run_t023_invoice.py`).

**Next operator sequence (after credits):** preflight (includes `images_head_sync`) →
`run_t044_probe.py build-only` if preflight images check fails → `run_t044_probe.py`
→ verify_attempt → T044 checklist → T022 → T023 →
T045/T024/T025 → T033→…→T038. Fresh 60s admission before every container/paid call.
Invariants: ≤$10 aggregate, `openai/gpt-oss-20b`, `deepinfra/bf16`, strict ZDR, no Ollama.

Full verify on `main` PASS; seed hash unchanged.

## Planning amendment — 2026-11-15

User confirmed GPT-OSS-20B via OpenRouter first; $10 aggregate initial ceiling,
strict ZDR, exact provider pin/no automatic fallback; Ollama optional and untouched,
Sonnet deferred. User owns Altair graphs; first collect repeated full-context invoice
data and sanitized CSV/JSON. See docs/OPENROUTER_MIGRATION.md. This is documentation
authorization only. The user subsequently resumed the goal and explicitly approved
integrating these documents only: "Integrate docs only; I’ll own the fixes."
This grants no runtime startup or paid-call authorization.

22/45 DONE: T001–T019,T040,T041,T042. Final BUG045 correction accepted. Reviewed T041 content integrated at 95ba670;
all 12 frozen file hashes matched independent R APPROVE/V PASS evidence, and root
rechecked all 45 DAG nodes/references/cycles before integration. See
state/reviews/T041-planning.md and state/handoffs/T041.md.
T020 BLOCKED on missing live evidence. The user subsequently requested the two
focused repairs. Source false-pass P1 and discovery coverage fixed by security_fix
at d71e257, integrated at 41adcb2 after independent R APPROVE and root offline V
PASS. Reports: state/reviews/T020-error-repair-{review,tester}.md. Three live
security suites remain SKIP/UNRUN; no startup or live proof is inferred.
T021 IMPLEMENTING only pending actual end-to-end v2 trace/summary acceptance.
Metrics helpera8393be, UUID Eventv261fc50a and interruption recovery825380f are
integrated; independent telemetry tests throughcf42679. Candidateb4e6a9b source
R APPROVE,40telemetry+3targetedlifecycle+187corePython PASS; all-Go PASS on unchanged
Go source. Main securityGo+40telemetry+5securityPython PASS after integration.
Original1373130 P1 and repaired recheck preserved in T021-stream-review.md; core
and independent reports in T021-stream-core-tester.md/T021-stream-tester.md.
BUG-003/004/005/041 are fixed in source; no runtime or hosted success inferred.
All source/test workers are frozen; reservations released after integration.
T042 DONE final: ingress correction ae5449ff8ecbba0dc1b794f8958a2701b84c0aa3
integratedd1b27f9; independent tests a8330f6 through4dcbcb7. Fresh2026-11-17 sample
60.335s/min24.11GiB/diskpass/zeroswap/27baselineunchanged admitted cached tests.
R APPROVE, independent23 adversarial+209 rootcorePython PASS, both CLIs VALID;
historical10hashes unchanged. Lost prior job1845 result was not assumed; fresh
209run completed23.857s. Go code unchanged from prior all-Go compatibility PASS.
Earlier premature acceptance/reopening and BUG042–045 findings remain documented.
T043 IMPLEMENTING offline adapter/hostledger/launcher in exclusive lanes; T044–T045 WAITING.
Actual credentials/mounts/durable storage/provider/privacy/spend enforcement and
inference remain UNRUN; no runtime evidence is inferred from fictional examples.
Source/review/test workers finished and reservations released.
The bug log is docs/BUGS.md; root owns metadata and all admission/integration.
The current wave completed contracts/offline fixtures; runtime remains gated. No inference
since T040 harmless native probe is claimed by the preserved evidence below.

## Historical accepted integration evidence

T019 source127e06a integrated through ecd5d89, application bytes identical.
Source R/V cleared all findings including real quota P1; full offline Go and190
Python plus96 affected/actual100MiB checks passed. Runtime independent auditPASS:
three actual CLI scenarios smoke/wrong-write/lost-reply, two direct SDK concurrency/
timeout-after-commit regressions, positive state assertions/expected failures,
replay unchanged, exact seed resets, five cleaned registries and revoked tokens.
Root checked all6 full manifests/57 raw logs tool-side without secret display.
Reports and scope limitations in state/handoffs/T019.md and state/reviews/T019*.

New owned front9a3f9a21/mcpbench_front172.20.0.0/24; gateway image6ee4a033,
updated MCPfd0db733/evaluator58d942dd/three scripted IDs in repairs-images.json.
Gateway alone published12718081, no mounts,64MiB/.1CPU; sampled1.992MiB notpeak.
All success services removed by exactCID after logs/fences/reset; owned DB86a17f3d5a78
healthy. Old quarantined MCP6ecae489 plusfailedMCPaecc219b/gatewaybe3f8233 stopped
and retained with schemas/volumes. No reset/reuse/deletion of quarantines.
Final19 baseline unchanged; nativeOllama/GPUdrivers untouched.

Audit read of private journal/mcp-execution andmcp-verification exposed already-
revoked synthetic capabilities to auditor context. No values in report; no DBpw/
productionAPIkey opened. Treat those files as private and exclude future reads.
Current-state verification proves all five completed scopes cleaned/revoked.
User edits docs/architecture-diagram.html deletion, WORKFLOW.md/assets are unrelated;
preserve, never stage them. Next source work uses disjoint tests/security and
telemetry lanes; root retains all shared code/runtime/status ownership.

## T043 dispatch
Shared wire/artifact interface and lanes frozen in state/task-context/T043.md.
Go owner: internal/openrouter, agent/cmd and narrow writer accessor. Host owner:
launcher/evaluator metrics and versioned hosted-only integration metadata.
Independent tester: tests/openrouter + tests/hosted_runtime. No paid/runtime work.

## Active resume — 2026-11-19

T043 remains IMPLEMENTING, 22/45 tasks DONE. No prior subagents survived at
revalidation; existing worktrees preserved. Fresh independent reviewer approved
contract errata `8fc6adb` (BUG046/048); tester assigned and Go/host authors resumed
with disjoint ownership. No candidate integration or T043 completion yet.
First admission `artifacts/admission/t043-offline-20261119.json` passed RAM/disk/
27-container stability but recorded nine swap-in pages, so tests held. A second
60-second sample is in progress. No paid inference, Docker changes or key access.
See state/agents/T043.md and docs/BUGS.md for pending findings.

Second resource sample `t043-offline-20261119-02.json` passed all gates with
minimum24.003GiB RAM, zero swap delta and stable27-container inventory. Admitted
cached offline checks only; independent contract tester running first. Both failed
and successful admission records retained. Real provider/runtime gates unchanged.

Scoped contract errata integrated `05488af` after independent R APPROVE/V91 PASS
(9 new +59 contract +23 adversarial). BUG046 contract fixed; BUG048 runtime join
still requires full T043 proof. Source work remains unintegrated, 22/45 DONE.

Latest isolated T043 candidate `83a76a1`: all prior combined Go/Python suites pass;
independent review then found BUG053 preflight dispatch count P1. Author repair
`79f9480` passes focused/all-Go checks, awaiting independent affected review and
host collection/settlement semantics. T043 remains IMPLEMENTING, 22/45 DONE;
main application code has not been integrated. See state/agents/T043.md.

## T043 accepted — 2026-11-19

23/45 DONE: T001–T019,T040–T043. Final offline candidate `68c9a465`
integrated `e4dbf6a`. Main application/contract/test bytes match that candidate
exactly (`git diff --exit-code` over cmd/internal/contracts/launcher/eval/
observability/tests/db/compose.yaml). Independent R APPROVE with no openP0/P1;
V all-Go and54 hosted Python PASS,12 final sample cases PASS/no skips; unchanged
239 core and5 transport regressions PASS. BUG053 closed after actual zero/220
settlement and reopened next-admission success versus unknown hold/rejection.

No paid inference, real key read, native Ollama modification or Docker mutation
in this wave. Hosted provider/privacy/key-ceiling/identity truth and effective
runtime isolation remain T044 UNRUN. Next: refresh admission for T020 live
security/T021 v2 trace proof; T044 waits these gates, then T022/T023 follow DAG.

## Next runtime gates — 2026-11-19

Fresh resource-only admission `artifacts/admission/t020-t021-resource-20261119.json`
PASS: min23.999GiB RAM, zero swap, disk>=20GiB,27baseline states unchanged;
Ollama tags available but no model loaded. OwnedDB86a17f3d5a78 and both owned
networks verified read-only; port18081 free. T020 blocked specifically because
trusted fixture preparation cannot make the required second valid tenant; no
relabeling/bypass performed. Proposed allowlisted fixture extension needs review
and the user's security-sensitive-change approval gate before implementation.

T021 runtime refresh proceeding independently. First bounded offline MCP image
build failed at locked module download because Docker builder had no module
cache; retained log artifacts/admission/t021-20261119/mcp-build.log. No image
startup, inference or service change resulted. This is not a passing build.

## T021 functional acceptance — 2026-11-19

24/45 DONE: T001–T019,T021,T040–T043. Fresh images built with oneCPU/2GiB limits
from0817be8 application bytes (same as current source). First diagnostic was
resource-aborted after6.164s; its fresh services stopped by exact receipts,
authority positively fenced verifying→final_sealed, data/containers retained.
Second distinct run40340ecae9436b4c88da1254 completedCLI0/oracle/replay/conflict/
reset, no new containers remaining. Its outer monitor recorded a late resource
flag: retain raw data and EXCLUDE it from research comparisons. No inference ran.

Independent V actual traces/metrics/UUID correlation and40 telemetry tests PASS;
root validated all39 final manifest refs and ControlChain tool-side, V linked
hashes plus public referents. R accepts functional proof with explicit resource
exclusion. Reports state/reviews/T021-runtime-{tester,resource-review}.md.
BUG054 monitoring provenance remains a pre-probe gate under T044; no threshold
relaxation. T020 blocked pending user approval of the independently reviewed
second-tenant proposal docs/T020_SECOND_TENANT_PROPOSAL.md. No other implementation
node has all dependencies/admission gates satisfied. Approval question is pending.

## User-authorized continuation — 2026-11-20

User approved the reviewed second-tenant fixture extension, agreed opaque tokens,
and explicitly requested continued execution of remaining tickets. This supersedes
the earlier pause for authorized work. T046 added as explicit T020 prerequisite;
24/46 DONE,22remaining. User approval is no longer a blocker. T046 READY, root
refreshing host/resource evidence before cached tests. No token-format, model,
permission, security-threshold or provider-policy change. Runtime stays gated.

T046 author6c8ea27 passed51 ownchecks and independent21; source review found
BUG055 P1 in candidate harness cleanup. Fix/test now in progress, no runtime
admission or deployment. The earlier green tests do not clear the new finding.
Baseline v0 compatibility and all fixed baseline/oracle bytes remain required.

T046 repaired harness4d95ed8 passed R/78focused/273broader, then live PG exposed
BUG056 peer-version SQL incompatibility. Fixedcandidate6d7b7a5 is R APPROVE and
80focusedPASS. No bootstrap/schema/oracle/permission change. Old baseline
registration is observed agent_sealed with cleared authority; peer registration
is absent after failed atomic prepare. Failedtrial evidence/data retained, no
reset/reuse. Corrected-source fresh image/PGproof remains required beforeDONE.
