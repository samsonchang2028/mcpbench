# Independent T042 hosted contract tests

This reserved surface contains offline Python `unittest` checks owned by the
independent tester. It contains synthetic data only. No test authorizes network,
credential access, adapter execution, SQL, containers or model calls.

## Threat and acceptance matrix (prepared before API freeze)

| Boundary | Required negative or boundary case | Expected result |
| --- | --- | --- |
| Version compatibility | Historical v1 and Event v2 bytes and accepted semantics | Unchanged; new hosted contracts must be separately versioned |
| Route identity | Alternate backend, URL, model, endpoint slug, redirects, proxy, fallback, native tools/plugins/BYOK | Reject; exact OpenRouter route only |
| Policy | Missing/false ZDR, Safety Retention exclusion, parameter support, collection deny or account evidence | Reject; synthetic positive never proves external eligibility |
| Finite settings | Context/output over 8192/1024, reasoning disabled/changed, temperature drift, seed/Ollama fields | Reject; no silent parameter omission |
| Shared counters | Ninth call including retry, thirteenth tool call, second retry, extended deadlines | Reject; retry consumes ordinary call budget |
| Secret boundary | AuthInput/env/args/prompt/output leakage; evaluator/MCP/verifier mount; writable/linkable/wrong owner/mode/path/size key | Reject wherever represented; no input values in errors |
| Held-out separation | Oracle expectations/private controls attached to hosted public request | Reject |
| Aggregate spend | Wrong $10 lifetime tranche, float/negative/boolean monetary amount, reset/key rotation, inconsistent totals | Reject; exact integer nano-USD |
| Grant admission | Missing durable host prefunding, aggregate overflow, inadequate provider remaining limit, unknown unreserved fee | Reject before attempt/call admission |
| Per-call envelope | Missing subreservation, parallel dispatch, call/retry overgrant, bound excluding known fee classes | Reject |
| Money parsing | Malformed/exponent/signed/nonfinite decimal text, fractional nano-USD, upward rounding boundary | Strict decimal parsing; conservative upward debit |
| Usage completeness | Missing counts/cost without reasons, unknown-cost success, bad integer counts, reasoning/cache double counting | Reject inconsistent assertions; preserve explicit unknowns |
| Binding | Config/evidence/rate/request/attempt/stream/generation identity mismatch; provider display-name substitution | Reject admission or comparison when exact identity unproved |
| Deduplication | Duplicate request/usage/settlement, conflicting duplicate generation | Reject double settlement or inconsistent repeats |
| Ledger lifecycle | Impossible transitions, release of timeout/unknown charge, crash losing outstanding grant, reset restoring tranche | Reject; hold uncertain charge until authenticated reconciliation |
| Freshness | Public proof >3600s old, key proof >60s old, future/contradictory timestamps, hash mismatch | Reject; exact limit accepted if contract specifies inclusive boundary |
| Closed objects/wire | Unknown keys, duplicate JSON keys, unsupported types, oversized/nonfinite documents | Reject using bounded offline contract parser |

API-dependent tests wait for the production interface freeze. Execution waits for
root resource admission and a fixed production candidate. Run with the pinned
cached Python, `PYTHONDONTWRITEBYTECODE=1`, and production-candidate working
directory while passing this directory as the discovery start path. Tests must
import the production candidate's `contracts`, never this worktree's baseline.

Actual endpoint eligibility, paid usage, key enforcement, effective file mounts,
durability and runtime isolation remain **UNRUN** by these contract tests.

## Execution

From the frozen production candidate's working directory:

```bash
PYTHONDONTWRITEBYTECODE=1 /home/sfkim/projects/mcpbench/.worktrees/T008/.venv/bin/python -m unittest discover -s /home/sfkim/projects/mcpbench/.worktrees/T042-tests/tests/hosted_contracts -v
```

The import-origin assertion prevents accidentally validating the test worktree's
baseline. The tests use only standard-library test infrastructure and the
candidate's existing pinned validator dependency. Root's admission receipt is
`artifacts/admission/t042-offline-20261116.json`; final acceptance requires the
recorded production commit and an unchanged candidate.

The first expanded 17-method inflight run found that a raw lifetime key limit of
`10.0000000001` USD was accepted after capacity flooring to 10 billion nano-USD.
The independent regression requires rejection of the raw amount above the fixed
$10 lifetime ceiling. This failure was reported to root before source freeze.
