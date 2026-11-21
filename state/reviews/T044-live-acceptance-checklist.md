# T044 live probe — acceptance checklist (post-run)

Apply after `scripts/t044-probe/run_t044_probe.py` exits 0 and monitor did not
interrupt (exit ≠ 6). Independent R/V per DAG; user delegated gate judgement.

## Artifacts (private + admission)

| Item | Location |
|---|---|
| Admission passed | `artifacts/admission/t044-probe-latest/admission.json` |
| Supervisor record | `artifacts/admission/t044-probe-latest/monitor-<stamp>.json` |
| Attempt summary | `artifacts/admission/t044-probe-latest/attempt-<stamp>.json` |
| Live plan | `artifacts/private/t044-probe-<stamp>/live-plan.json` (0700 tree) |
| Evidence store | plan `evidence_root` / ledger per hosted collector output |

## Must prove (no billing-success claim without all)

1. **Provider identity:** `openai/gpt-oss-20b`, provider slug `deepinfra/bf16`, no fallback.
2. **ZDR / privacy:** strict ZDR receipts; `data_collection=deny`.
3. **Real usage:** generation IDs + usage fields present; charges retained on failure.
4. **Settlement:** ledger release only with generation + key-usage proof; nanoUSD ceiling ≤ $10 aggregate.
5. **Agent boundary:** same isolation class as T044 code review (UID, mounts, CA bundle image used).
6. **Task scope:** `baseline-project` read-only; no write tools executed successfully.
7. **Monitor:** BUG054 provenance present; `supervision_ended=child_exited` unless documented abort.

## UNRUN after T044

- T022 O/R/V bundle (add probe evidence to readiness review).
- T023 first payable draft invoice (different task/fixture than probe if DAG requires).

## Failures

Retain stdout/stderr, partial evidence, and OpenRouter charges. Do not substitute scripted success.