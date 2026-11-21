# T045 — repeated invoice baseline + exports (live, post-T023)

**DAG:** T023 must produce real hosted attempts; offline export CLI already on main
(`eval/export`, T045 OFFLINE BUILD DONE).

## Before first paid serial run

1. Freeze run plan: `python -m eval.export validate-plan plan.json` (+ ledger snapshot if required).
2. Record `plan_hash` in version control / review doc (not private ledger bytes).
3. Set upper spend bound within remaining $10 effective tranche (`budget.snapshot()`).

## After each attempt

- Preserve immutable attempt directories under the launcher parent (0700).
- On failures, retain rows with null reasons per export schema.

## Export

```bash
.venv/bin/python -m eval.export export --plan plan.json --artifacts <runs-parent> --out <export-dir>
```

User owns Altair charts/notebooks; this repo supplies CSV/JSON only.

**UNRUN:** live collection, row reconciliation tests against real attempts, R/V.