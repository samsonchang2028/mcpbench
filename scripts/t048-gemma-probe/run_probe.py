#!/usr/bin/env python3
"""T048 Gemma 262K probe: four strategies x catalog sizes 10/100/1000 x three development tasks.

  freeze   write the committed probe manifest (seeded order) before any probe call
  run      execute planned attempts serially in manifest order; never re-run one
  summary  one CSV/JSON row per planned attempt from immutable artifacts

Hosted inference profile P2 (contracts/HOSTED_PROTOCOL.md "Inference profiles"):
google/gemma-4-31b-it via deepinfra/fp8, 262144 context tokens, 4096 completion
tokens, reasoning effort low, temperature 0, input bound provider_context_limit
(the agent refuses a wire request over 1,000,000 bytes as context_overflow and
sends "transforms": [] so OpenRouter never trims the prompt), model timeout
300000 ms per call. Every other budget equals T033's (task timeout 300000 ms).
Before the first attempt `run` requires the manifest to be committed unmodified,
re-derivable from SEED, and to name only TASKS, each re-checked as development. Development tasks only (split=development); no held-out task is
opened. Ranked strategies use the protocol primary k=5 with the size's
production index; reported=false (probe, not a benchmark finding). A ledger
blocked by a lagging generation record is reconciled through the live host
verifier (reconcile_attempt.py, then reconcile_lost.py, reconcile_unstarted.py)
before the next attempt; nothing is spent around it.

Running `freeze` or `run` is gated (orchestrator approval, AGENTS.md resource and
connectivity admission, a rebuilt agent image, paid OpenRouter calls). Offline
tests: test_run_probe.py.
"""
import csv
import dataclasses
import json
import random
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'scripts/t044-probe'))
from contracts.validate import canonical_bytes, canonical_hash, load_bytes  # noqa: E402
from hosted_runner import SHARED_LEDGER, HostedRunConfig, run  # noqa: E402

PROBE_ID = 't048-gemma-probe-v1'
MANIFEST = ROOT / 'docs/benchmark/pilot/t048-gemma-probe-v1.json'
RUNS = ROOT / 'artifacts/private/t048-runs/attempts'
SUMMARY = ROOT / 'artifacts/exports/t048-gemma-probe-v1'
PRIVATE_PREFIX = 't048-gemma-probe'
MODEL_ID = 'google/gemma-4-31b-it'
PROVIDER_SLUG = 'deepinfra/fp8'
STRATEGIES = ('full_context', 'semantic_top_k', 'hybrid', 'hierarchical')
SIZES = (10, 100, 1000)
TASKS = ('baseline-invoice', 'baseline-project', 'baseline-time')
REPETITIONS = 1
SEED = 20261126
K = 5
BASE = HostedRunConfig(
    out_dir=ROOT / 'artifacts/admission/t048-gemma-probe-latest', image_tag='t048-gemma', task_id='',
    admit_scope='T048 Gemma probe', private_dir_prefix=PRIVATE_PREFIX,
    budgets=dict(context_tokens=262144, completion_tokens=4096, reasoning_effort='low', temperature=0,
                 model_requests=8, tool_calls=12, transient_retries=1, model_timeout_ms=300000,
                 task_timeout_ms=300000),
    artifacts_parent=RUNS, model_id=MODEL_ID, provider_slug=PROVIDER_SLUG)


def index_file(size):
    return 'catalog/v1/ten-tool.prod-index.json' if size == 10 else f'catalog/scaled/{size}.prod-index.json'


def selection(strategy, size):
    ranked = strategy != 'full_context'
    return dict(schema_version=1, kind='mcpbench.hosted-retrieval-selection', strategy=strategy, catalog_size=size,
                k=K if ranked else None, index_file=index_file(size) if ranked else None, reported=False)


def planned_attempts():
    """The seeded attempt order: every (strategy, size, task, repetition) cell once."""
    cells = [(s, n, t, r) for s in STRATEGIES for n in SIZES for t in TASKS for r in range(1, REPETITIONS + 1)]
    random.Random(SEED).shuffle(cells)
    return [dict(order_index=i, run_id=f'run-t048-gemma-{i:03d}', attempt_id=f'attempt-t048-gemma-{i:03d}',
                 strategy=s, catalog_size=n, task_id=t, repetition=r, selection=selection(s, n))
            for i, (s, n, t, r) in enumerate(cells, start=1)]


def manifest_document(frozen_at):
    attempts = planned_attempts()
    return dict(schema_version=1, kind='mcpbench.pilot-manifest', pilot_id=PROBE_ID, frozen_at=frozen_at, purpose='probe',
                held_out=False, seed=SEED, model_id=MODEL_ID, provider_slug=PROVIDER_SLUG, k=K,
                strategies=list(STRATEGIES), catalog_sizes=list(SIZES), tasks=list(TASKS), repetitions=REPETITIONS,
                budgets=BASE.budgets, attempt_count=len(attempts), attempts=attempts)


def freeze():
    if MANIFEST.exists():
        raise SystemExit('probe manifest already frozen')
    development_tasks_only(TASKS)
    doc = manifest_document(datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'))
    MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    MANIFEST.write_bytes(canonical_bytes(doc) + b'\n')
    shown = MANIFEST.relative_to(ROOT) if MANIFEST.is_relative_to(ROOT) else MANIFEST
    print(json.dumps(dict(manifest=str(shown), manifest_hash=canonical_hash(doc), attempts=doc['attempt_count'])))


def development_tasks_only(task_ids):
    for task in task_ids:
        if task not in TASKS:
            raise SystemExit('probe task is not a registered probe task: ' + str(task))
        if json.loads((ROOT / f'eval/fixtures/v1/tasks/{task}.json').read_text())['split'] != 'development':
            raise SystemExit('probe task is not a development task: ' + task)


def manifest_committed(path):
    """The frozen manifest must be git-tracked and identical to HEAD."""
    rel = str(path.relative_to(ROOT))
    tracked = subprocess.run(['git', 'ls-files', '--error-unmatch', '--', rel], cwd=ROOT, capture_output=True)
    clean = subprocess.run(['git', 'diff', '--quiet', 'HEAD', '--', rel], cwd=ROOT, capture_output=True)
    return tracked.returncode == 0 and clean.returncode == 0


def check_manifest(doc):
    """Refuse to spend unless the manifest is the committed, re-derivable P2 probe."""
    if (doc['model_id'], doc['provider_slug'], doc['budgets']) != (MODEL_ID, PROVIDER_SLUG, BASE.budgets):
        raise SystemExit('probe manifest does not name the P2 profile')
    development_tasks_only(list(doc['tasks']) + [row['task_id'] for row in doc['attempts']])
    # Every field, including the seeded order, must be what freeze() derives.
    if doc != manifest_document(doc['frozen_at']):
        raise SystemExit('probe manifest differs from its seeded derivation')
    if not manifest_committed(MANIFEST):
        raise SystemExit('probe manifest is not committed unmodified; commit it before running')


def ledger_blocked():
    # Read-only: never create an empty ledger.sqlite in an unprovisioned dir (BUG-083 review).
    db = sqlite3.connect(f"file:{SHARED_LEDGER / 'ledger.sqlite'}?mode=ro", uri=True)
    try:
        body = db.execute('SELECT body FROM snapshots ORDER BY sequence DESC LIMIT 1').fetchone()[0]
    finally:
        db.close()
    return any(g['state'] != 'settled' for g in load_bytes(body)['grants'])


def run_root_of(run_id):
    # Newest first: a plan whose launch failed before any attempt may share the id.
    for plan in sorted((ROOT / 'artifacts/private').glob(PRIVATE_PREFIX + '-*/live-plan.json'), reverse=True):
        if json.loads(plan.read_text()).get('planned_run', {}).get('run_id') == run_id:
            return plan.parent
    return None


def reconcile(run_id, *, wait_s=1500, every_s=60):
    """Settle the outstanding grant of run_id through the live host verifier."""
    root = run_root_of(run_id)
    if root is None:
        return False
    deadline = time.monotonic() + wait_s
    while time.monotonic() < deadline:
        # Generation-record proof first; a lost response (no generation id) can
        # only be proven from stable key usage (reconcile_lost.py waits for lag).
        # An agent that never created a model client settles at zero (BUG-077).
        # Settlement never ran (launcher killed or agent deadline-killed, BUG-085): the
        # --interrupted modes, which refuse unless their journal evidence holds.
        for tool, *flag in (('reconcile_attempt.py',), ('reconcile_lost.py',), ('reconcile_unstarted.py',),
                            ('reconcile_lost.py', '--interrupted'), ('reconcile_unstarted.py', '--interrupted')):
            r = subprocess.run([str(ROOT / '.venv/bin/python'), str(ROOT / 'scripts/t044-probe' / tool), *flag, str(root)],
                               cwd=ROOT, capture_output=True, text=True, env={'PATH': '/usr/bin:/bin', 'PYTHONPATH': str(ROOT)})
            if r.returncode == 0 and not ledger_blocked():
                print(json.dumps(dict(run_id=run_id, reconciled=True, via=' '.join([tool, *flag]))), flush=True)
                return True
        time.sleep(every_s)
    return False


def run_all():
    doc = load_bytes(MANIFEST.read_bytes())
    check_manifest(doc)
    previous = None
    for row in doc['attempts']:
        if (RUNS / row['run_id']).exists():
            previous = row['run_id']
            continue
        if ledger_blocked() and not (previous and reconcile(previous)):
            print(json.dumps(dict(run_id=row['run_id'], stopped='ledger_blocked')), flush=True)
            return 1
        cfg = dataclasses.replace(BASE, task_id=row['task_id'], retrieval=row['selection'],
                                  admit_scope=f"T048 probe {row['order_index']}: {row['strategy']}/{row['catalog_size']}/{row['task_id']}",
                                  planned_run=dict(run_id=row['run_id'], attempt_id=row['attempt_id']))
        code = run(cfg)
        print(json.dumps(dict(order=row['order_index'], run_id=row['run_id'], strategy=row['strategy'],
                              size=row['catalog_size'], task=row['task_id'], returncode=code)), flush=True)
        previous = row['run_id']
    if ledger_blocked() and previous:
        reconcile(previous)
    return 0


def summary():
    doc = load_bytes(MANIFEST.read_bytes())
    rows = []
    for row in doc['attempts']:
        A = RUNS / row['run_id']
        out = {k: row[k] for k in ('order_index', 'run_id', 'strategy', 'catalog_size', 'task_id', 'repetition')}
        out['k'] = row.get('k', row.get('selection', {}).get('k'))
        out.update(record='missing')
        if A.exists():
            def load(rel):
                p = A / rel
                return json.loads(p.read_text()) if p.exists() else None
            result, hosted, ev = load('agent-output/transport/result.json'), load('agent-output/transport/hosted-result.json'), load('evaluator/evidence/evaluation.json')
            settled, late = load('evaluator/evidence/hosted-settled.json'), load('evaluator/evidence/hosted-settled-late.json')
            usage = (hosted or {}).get('usage', [])
            out.update(record='quarantined' if (A / 'journal/quarantine.json').exists() else 'complete',
                       agent_status=(result or {}).get('status'), model_calls=(result or {}).get('counts', {}).get('model_calls'),
                       tool_calls=(result or {}).get('counts', {}).get('tool_calls'),
                       prompt_tokens=sum(u['prompt_tokens'] or 0 for u in usage), completion_tokens=sum(u['completion_tokens'] or 0 for u in usage),
                       max_prompt_tokens=max((u['prompt_tokens'] or 0 for u in usage), default=0),
                       cost_nano_usd=sum(u['cost_nano_usd'] or 0 for u in usage),
                       identity_pending=sum(u['identity_missing_reason'] == 'identity_pending' for u in usage),
                       failures=';'.join(f['code'] for f in (ev or {}).get('failures', [])),
                       context_overflow=any(f['code'] == 'context_overflow' for f in (ev or {}).get('failures', [])),
                       task_success=(ev or {}).get('task_success'), answer_pass=(ev or {}).get('answer_pass'),
                       db_oracle_pass=(ev or {}).get('db_oracle_pass'), evaluator_valid=(ev or {}).get('comparison_valid'),
                       settlement_verified=bool((settled or {}).get('settlement_verified') or (late or {}).get('settlement_verified')))
        rows.append(out)
    SUMMARY.mkdir(parents=True, exist_ok=True)
    cols = sorted({k for r in rows for k in r}, key=lambda c: list(rows[0]).index(c) if c in rows[0] else 99)
    with open(SUMMARY / 'probe.csv', 'w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=cols); w.writeheader(); w.writerows(rows)
    (SUMMARY / 'probe.json').write_text(json.dumps(dict(manifest_hash=canonical_hash(doc), rows=rows), indent=1))
    print(json.dumps(dict(rows=len(rows), out=str(SUMMARY))))


if __name__ == '__main__':
    mode = sys.argv[1] if len(sys.argv) > 1 else ''
    raise SystemExit({'freeze': freeze, 'run': run_all, 'summary': summary}.get(mode, lambda: sys.exit(__doc__))() or 0)
