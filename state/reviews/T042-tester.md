# T042 independent tester evidence

Status: **REOPENED / BUG045 ingress repair pending**. Root identified that the
four-mount launch supplied hashes without concrete hosted runtime inputs. The
20-test PASS on `eceb345270282980bf9957aabc763ec58932c4f6` does not cover or clear
this new P1 gap. Earlier PASS and FAIL observations remain recorded below.
No runtime or paid-call claim.

## Scope and identity

- Tester branch `task/T042-tests`; independent tests confined to
  `tests/hosted_contracts/` in `.worktrees/T042-tests`.
- Initial test candidate `b586eaf`; follow-up adds a hidden fractional-capacity
  regression. The test worktree baseline is `7936cc9`.
- Production target `.worktrees/T042-contracts` was explicitly still mutable.
  No frozen source hash is claimed for the inflight runs.
- Root admitted cached offline Python checks in
  `artifacts/admission/t042-offline-20261116.json`.

## Observed inflight results

Command, run from production candidate CWD:

```bash
PYTHONDONTWRITEBYTECODE=1 /home/sfkim/projects/mcpbench/.worktrees/T008/.venv/bin/python -m unittest discover -s /home/sfkim/projects/mcpbench/.worktrees/T042-tests/tests/hosted_contracts -v
```

Earlier progressive runs observed PASS 10, PASS 12 and PASS 13 test methods.
The expanded 17-method run observed **FAIL**: 16 passed; one failed because
`HostedAdmission` accepted `key_limit_decimal_usd="10.0000000001"` while its
integer capacity was `10000000000`. The raw lifetime key limit exceeds $10;
flooring capacity must not erase that policy violation. Reported to root as
BUG042/P1 before source freeze. The test remains strict and unchanged.

An additional regression requires raw remaining capacity not exceed the raw key
limit even when both floor to the same integer nano-USD: raw limit
`9.0000000001`, raw remaining `9.0000000002`, both integer `9000000000`.
Its execution result will be recorded after the source fix/freeze.

## Acceptance coverage and limits

Independent checks cover exact route/model/policy/settings/counters; agent-only
key mount/env/argv permissions; public request/private-field separation; integer
and strict decimal costs with upward debits and downward capacities; explicit
missing reasons and token subsets; TTL boundaries; request/usage/trace bindings;
charged retry within eight total serial calls; unknown/crashed-call holds;
intermediate host-prefunding snapshots; prospective lifetime envelopes; preserved
prior attempts; duplicate generations; sanitized errors; and ten independently
captured historical schema/invoice fixture SHA-256 values.

Actual route eligibility, strict retention enforcement, credential mounts,
provider key enforcement, durable runtime recovery and paid usage remain
**UNRUN**, belonging to T043/T044. Offline fixtures use fictional providers and
prices; schema acceptance does not prove external truth or readiness.

## Frozen-candidate acceptance — 2026-11-16

- Production candidate: `a44988051c62ec6859fdc138097536443aa744d8`, parent
  `df00835` (root supplied parent; full candidate independently resolved).
- Independent test revision: `9ea50adf0887932416620bfcba63f572b9cc36d1`.
- Production and test worktrees were clean. Production HEAD and clean status
  checked immediately before and after execution; both unchanged.
- Exact command: the discovery command above, with working directory
  `/home/sfkim/projects/mcpbench/.worktrees/T042-contracts`.
- Actual result: **17 tests PASS**, unittest reported `Ran 17 tests in 0.419s`,
  `OK`; process exit 0. Import-origin assertion confirms the production module
  was used. No test or source modifications were needed after source freeze.
- BUG042 regressions now PASS: raw lifetime limit `10.0000000001` is rejected,
  and raw remaining `9.0000000002` above raw limit `9.0000000001` is rejected
  even though both floor to the same nano-USD capacity. The prior observed
  failure is preserved, not relabeled as passing.

| Criterion | Result | Evidence |
| --- | --- | --- |
| Historical v1/Event v2 and invoice bytes | PASS | Ten captured SHA-256 values match |
| Fixed route/model/privacy/settings/global budgets | PASS | Positive fixtures plus targeted adversarial mutations |
| Agent-only secret delivery and public input separation | PASS | Mount/env/argv/role/private-field adversaries rejected |
| Strict usage/cost/missing reasons and binding | PASS | Decimal/count/subset/rounding, route drift, dedup and correlation cases |
| Exact lifetime/key capacity ceilings | PASS | BUG042 regressions, floor/debit boundaries and prior-spend admission |
| Prefunding, call bounds, crash holds and ledger transitions | PASS | Required intermediate snapshot, eight calls including retry, seriality, unknown/crash/release tests |
| Freshness and offline validation/error hygiene | PASS | Exact TTL boundary accepted; stale/future rejected; network guard and sanitized error assertions |
| Real provider/key/mount/durability/inference readiness | UNRUN | Explicitly outside T042 contract acceptance |

This independent suite supports T042 static contract acceptance only. Root owns
core-suite evidence, review disposition, integration and task status.

## Expanded review regressions — original candidate rejected

Source review identified completion-after-retry and retention-of-failed-response
gaps not covered by the original 17 tests. Those earlier passing checks do not
clear the new findings.

Executed the same pinned-Python discovery command against still-clean frozen
candidate `a44988051c62ec6859fdc138097536443aa744d8` after adding two methods.
Actual result: `Ran 19 tests in 0.426s`, `FAILED (errors=4)`, exit 1. The earlier
17 methods still passed. Regression details:

- A completed attempt with two serial charged calls, first transient failure and
  second same-payload successful retry, is incorrectly rejected as
  `hosted completed attempt lacks complete calls`. Both 220-nanoUSD charges
  remain in usage and the settled ledger totals 440 nanoUSD.
- Three terminal charged failure subcases preserve the actual provider, model
  or pinned-upstream-version mismatch, mark the attempt failed and comparison
  invalid, and retain the 220-nanoUSD charge. All are incorrectly rejected as
  `hosted reported identity drift` or `hosted upstream version drift`.

The initial drift regression uses the existing `permanent` error classification;
the production author owns the forthcoming typed failed-response representation.
Tests will adapt to that exact schema while retaining observed identity and cost,
rejecting false success/comparison and preventing later calls. Malformed and
over-cap token response preservation checks await that frozen interface.

### Typed repair test candidate

Independent tests frozen at `c9d3c35` (on top of `9ea50ad`) adapt to the agreed
`status=invalid_response`, `error_kind=invalid_response` and `invalid_response`
evidence object. The expanded suite has 20 methods. An inflight repaired-source
run observed PASS 20 in 0.770s, exit 0; final acceptance awaits its source freeze.
This feedback run is not claimed as a frozen-source acceptance result.

The new checks preserve actual provider/model/version facts, settle known charges
and hold unknown charges, reject subsequent calls and false completion/comparison,
and permit completed charged transient retry recovery. Raw over-cap, negative,
string, boolean, fractional and null token observations remain exact scalar text;
all six validated token metrics are null with `invalid_response` reasons.
Malformed-response evidence is also represented, and fake validated metrics,
non-scalar/NaN lexemes and unknown token evidence keys are rejected.

## Repaired frozen-candidate acceptance — 2026-11-16

- Production candidate independently resolved:
  `eceb345270282980bf9957aabc763ec58932c4f6`.
- Frozen independent test revision:
  `c9d3c35bad0525c5f283d13dfd9bbb27926ba3d1`.
- Production HEAD and clean status checked immediately before and after the
  same pinned-Python discovery command above, run from production CWD
  `/home/sfkim/projects/mcpbench/.worktrees/T042-contracts`; unchanged and clean.
  Independent test worktree was also clean at its recorded revision.
- Actual result: **20 tests PASS**, `Ran 20 tests in 0.762s`, `OK`, exit 0.
  No test or production edits occurred after this source freeze.
- Completed attempts now preserve both charged transient failure and successful
  same-payload retry; terminal typed invalid responses preserve observed drift
  and malformed token facts with settled cost or an unknown-charge hold. False
  success/comparison, invalid validated metrics and later calls are rejected.
- All prior acceptance categories, BUG042 regressions and ten immutable hashes
  still pass. Earlier failing evidence remains historical and unchanged.

Independent verdict for T042's static contract/test surface: **PASS**. This does
not establish exhaustive correctness, authenticated external evidence, real key
or file enforcement, runtime durability, provider eligibility or live success;
those checks remain **UNRUN**. Root owns core-suite results, review disposition,
integration and task status.

## BUG045 ingress repair — reopened acceptance

Root found that the four-mount launch provided hosted hashes without the concrete
configuration/admission/reserved-grant inputs required before the first call.
The earlier 20-test PASS was insufficient for this new gap and is not used as
evidence that ingress was executable.

Renewed offline execution admission:
`artifacts/admission/t042-offline-reopen-20261116.json` (root supplied PASS:
60.257-second sample, minimum 24.17 GiB available RAM, disk thresholds met, no
swap activity during the sample, existing 27-container baseline unchanged).

Independent tests add three ingress methods and include the new invocation in
positive/offline/closed-object checks. Coverage includes standalone validation
before outputs/calls/results exist; required concrete request/config/admission
and single reserved grant; exact hosted discriminator; amount/identity/hash
cross-binding; exclusion of oracle/secret/full-ledger-history/output extras;
and bundle/launch/request-mount byte/hash binding while retaining four mounts.
Existing positive fixture helpers synchronize the invocation only when they
legitimately modify its inputs; negative assertions remain strict.

Inflight repaired-source feedback run: same command and production CWD above,
**23 tests PASS**, `Ran 23 tests in 1.102s`, exit 0. This run does not claim a
frozen production candidate. Final expanded acceptance awaits source freeze.

## BUG045 frozen ingress acceptance — 2026-11-17

Independent tester verdict: **PASS for the required T042 static contract surface**.
This supersedes the reopened/pending status for that surface only; all earlier
observed failures and inflight results above remain historical evidence.

- Frozen production HEAD: `ae5449ff8ecbba0dc1b794f8958a2701b84c0aa3` in
  `/home/sfkim/projects/mcpbench/.worktrees/T042-contracts`.
- Frozen independent test HEAD: `a8330f6fd7ea0078487f9d3797221f78de1736ca` in
  `/home/sfkim/projects/mcpbench/.worktrees/T042-tests`.
- Both exact HEADs and empty `git status --short` were independently verified
  immediately before and after all three commands. Neither source nor tests
  changed. No test/production edits were made for this acceptance run.
- Execution waited for root's fresh PASS admission at
  `artifacts/admission/t042-offline-20261117.json`, timestamp
  `2026-11-17T19:23:34.598503+00:00`: 60.335-second sample, minimum 24.11 GiB
  available RAM, project/Docker disk above 20 GiB, unchanged swap counters and
  unchanged 27-container baseline. The receipt was read before execution.

Exact commands, all run from production CWD
`/home/sfkim/projects/mcpbench/.worktrees/T042-contracts`:

```bash
PYTHONDONTWRITEBYTECODE=1 /home/sfkim/projects/mcpbench/.worktrees/T008/.venv/bin/python -W error::ResourceWarning -m unittest discover -s /home/sfkim/projects/mcpbench/.worktrees/T042-tests/tests/hosted_contracts -v
PYTHONDONTWRITEBYTECODE=1 /home/sfkim/projects/mcpbench/.worktrees/T008/.venv/bin/python -W error::ResourceWarning -m contracts.validate HostedInvocation contracts/hosted/v1/invocation.example.json
PYTHONDONTWRITEBYTECODE=1 /home/sfkim/projects/mcpbench/.worktrees/T008/.venv/bin/python -W error::ResourceWarning -m contracts.validate HostedBundle contracts/hosted/v1/bundle.example.json
```

Actual results: **23 tests PASS**, `Ran 23 tests in 1.126s`, `OK`, exit 0;
Invocation CLI `VALID: HostedInvocation`, exit 0; Bundle CLI
`VALID: HostedBundle`, exit 0. ResourceWarning was promoted to an error in all
three invocations. The import-origin assertion passed against production CWD.

| Criterion | Result | Observed evidence and limit |
| --- | --- | --- |
| Complete pre-call ingress | PASS | Standalone invocation validates before outputs/calls/results exist; missing concrete inputs, wrong discriminator, and private/history/output extras reject |
| Config/admission/grant binding and prefunding | PASS | Identity, hashes, evidence, amounts and fresh single reserved receipt mutations reject |
| Existing request mount binds actual invocation | PASS | Bundle substitution, invocation hash, reserved-ledger hash and canonical byte-size mutations reject; four mounts retained |
| Historical contract/invoice compatibility | PASS | All ten independently pinned historical SHA-256 values match |
| Route/policy/settings, secrets, exact lifetime money, usage, retry/crash and TTL contracts | PASS | All previous independent adversarial methods pass, including BUG042 and typed invalid-response/retry regressions |
| CLI registration and offline examples | PASS | Both documented invocation/bundle CLI checks accept; positive fixture checks run with socket creation forbidden |
| Actual credentials, provider/key/privacy enforcement, file mounts, runtime dispatch/storage/durability and live inference | UNRUN | T043/T044; static acceptance cannot establish external truth or runtime enforcement |

No new defect was observed. This run does not claim exhaustive correctness or
actual pre-call execution by a wired agent. Source review is separate, and the
core Python suite is root-owned; this tester does not claim the stopped prior
209-test job produced a final result. Root owns integration and task status.
