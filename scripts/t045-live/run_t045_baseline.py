#!/usr/bin/env python3
"""T045 repeated full-context invoice baseline (development cohort only).

  freeze  write the committed run plan (before any paid call of this cohort)
  run     execute the planned attempts serially, in plan order, retaining all
  export  write versioned CSV/JSON rows for every planned attempt

The plan is frozen first and never edited afterwards; attempts that already have
an artifact directory are not re-run. A blocked ledger (reserved/unknown grant)
stops the cohort instead of spending around it.
"""
import dataclasses
import json
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'scripts/t044-probe'))

from contracts.validate import canonical_bytes, load_bytes  # noqa: E402
from eval.export.plan import check_plan_against_ledger, validate_plan  # noqa: E402
from hosted_runner import SHARED_LEDGER, HostedRunConfig, run  # noqa: E402

PLAN = ROOT / 'eval/export/plans/t045-dev-baseline-invoice-v1.json'
RUNS = ROOT / 'artifacts/private/t045-runs'
EXPORT = ROOT / 'artifacts/exports/t045-dev-baseline-invoice-v1'
COUNT = 10
# Per-attempt reservation the launcher grants for the frozen config (observed on
# every Bedrock admission: 8 calls x call bound). The real charge is far lower.
GRANT_NANO_USD = 356_513_920
# HostedConfig settings hash without per-run evidence hashes (eval.export.plan.
# frozen_config_hash), identical across the accepted T044/T023 admissions.
FROZEN_CONFIG_HASH = 'b823f5a5c361a8ea4b99099692af7d75165753fffa26308b6899c6a9b0d1f911'
CFG = HostedRunConfig(
    out_dir=ROOT / 'artifacts/admission/t045-live-latest',
    image_tag='paid-live',
    task_id='baseline-invoice',
    admit_scope='T045 repeated full-context baseline-invoice (development)',
    private_dir_prefix='t045-live',
    budgets=dict(context_tokens=8192, completion_tokens=1024, reasoning_effort='low', temperature=0,
                 model_requests=8, tool_calls=12, transient_retries=1, model_timeout_ms=120000,
                 task_timeout_ms=300000),
    retrieval=dict(schema_version=1, kind='mcpbench.hosted-retrieval-selection', strategy='full_context',
                   catalog_size=10, k=None, index_file=None, reported=False),
    artifacts_parent=RUNS / 'attempts',
)


def ledger_snapshot():
    db = sqlite3.connect(SHARED_LEDGER / 'ledger.sqlite')
    try:
        return load_bytes(db.execute('SELECT body FROM snapshots ORDER BY sequence DESC LIMIT 1').fetchone()[0])
    finally:
        db.close()


def freeze():
    if PLAN.exists():
        raise SystemExit('plan already frozen; never edit a frozen plan')
    ledger = ledger_snapshot()
    from eval.export.plan import ledger_remaining_nano_usd
    tranche, remaining = ledger_remaining_nano_usd(ledger)
    plan = dict(kind='mcpbench.run-plan', schema_version=1, plan_id='t045-dev-baseline-invoice-v1',
                frozen_at=datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'), purpose='development',
                held_out=False, strategy='full_context', task_id=CFG.task_id, model_id='openai/gpt-oss-20b',
                provider_slug='amazon-bedrock/eu-west-1', hosted_config_hash=FROZEN_CONFIG_HASH, tranche_id=tranche,
                remaining_tranche_nano_usd=remaining, spend_upper_bound_nano_usd=COUNT * GRANT_NANO_USD,
                per_attempt_grant_upper_bound_nano_usd=GRANT_NANO_USD, attempt_count=COUNT,
                attempts=[dict(order_index=i, run_id=f'run-t045-dev-{i:03d}', attempt_id=f'attempt-t045-dev-{i:03d}')
                          for i in range(1, COUNT + 1)])
    plan_hash = validate_plan(plan)
    check_plan_against_ledger(plan, ledger)
    PLAN.parent.mkdir(parents=True, exist_ok=True)
    PLAN.write_bytes(canonical_bytes(plan) + b'\n')
    print(json.dumps(dict(plan=str(PLAN.relative_to(ROOT)), plan_hash=plan_hash, attempts=COUNT,
                          spend_upper_bound_usd=COUNT * GRANT_NANO_USD / 1e9)))


def run_all():
    plan = load_bytes(PLAN.read_bytes())
    validate_plan(plan)
    results = []
    for row in plan['attempts']:
        if (CFG.artifacts_parent / row['run_id']).exists():
            results.append(dict(run_id=row['run_id'], skipped='artifacts_exist'))
            continue
        if any(g['state'] != 'settled' for g in ledger_snapshot()['grants']):
            results.append(dict(run_id=row['run_id'], stopped='ledger_blocked'))
            break
        cfg = dataclasses.replace(CFG, planned_run=dict(run_id=row['run_id'], attempt_id=row['attempt_id']))
        code = run(cfg)
        results.append(dict(run_id=row['run_id'], returncode=code))
        print(json.dumps(results[-1]), flush=True)
    print(json.dumps(dict(results=results)))


def export():
    cmd = [str(ROOT / '.venv/bin/python'), '-m', 'eval.export', 'export', '--plan', str(PLAN),
           '--artifacts', str(CFG.artifacts_parent), '--out', str(EXPORT)]
    raise SystemExit(subprocess.call(cmd, cwd=ROOT, env={'PATH': '/usr/bin:/bin', 'PYTHONPATH': str(ROOT)}))


if __name__ == '__main__':
    mode = sys.argv[1] if len(sys.argv) > 1 else ''
    {'freeze': freeze, 'run': run_all, 'export': export}.get(mode, lambda: sys.exit(__doc__))()
