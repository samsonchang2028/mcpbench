# Paid path progress log

**Last verified (UTC):** 2026-11-22 (local checks on host)

**Overall:** 34 / 46 DONE. **12 WAITING** on serial paid chain starting at T044 live.

## Hard blocker

| Check | Evidence |
|---|---|
| OpenRouter account prepaid balance | `total_credits=0`, usage ≈ $0.20, `effective_remaining_usd=0` |
| Key limit $5 | Does not override $0 account (`budget.snapshot()` = min(account, key, cap)) |

**Operator action:** add credits at https://openrouter.ai/credits (stay within $10 aggregate cap).

## Ready (no spend)

- Preflight: all checks **PASS** except `credits_available`.
- `mcpbench-*:paid-live` images built; `images.json` recorded @ commit `23ff66a` (docs drift to `a21f930` OK via tag match).
- Scripts: `run_t044_probe.py`, `run_t023_invoice.py`, `verify_attempt.py`, `budget.py`.
- Reviews: T044 build/runbook/acceptance, T022 draft, T023/T045 runbooks.

## WAITING tasks (DAG)

T044 → T022 → T023 → (T045, T024, T025) → T033 → T039 → T034 → (T036) → T037 → T038.

T020/T046: DONE on main; T020 UNRUN: model-driven denials only.

## Next commands (after credits)

```bash
cd ~/projects/mcpbench
.venv/bin/python3 scripts/t044-probe/preflight.py
.venv/bin/python3 scripts/t044-probe/run_t044_probe.py
.venv/bin/python3 scripts/t044-probe/verify_attempt.py
```

## UNRUN

Live T044 probe, ledger/settlement proof, all OpenRouter spend tasks, pilot/campaign/analysis on real attempts.