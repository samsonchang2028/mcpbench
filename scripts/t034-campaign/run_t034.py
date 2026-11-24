#!/usr/bin/env python3
"""T034 controlled benchmark campaign (held-out tasks), registered by T039.

  freeze   write the committed campaign manifest (seeded, block-randomized order)
  verify   check the campaign indexes against PREREGISTRATION.md Addendum A
  run      execute planned attempts serially in manifest order; never re-run one
  summary  one row per planned attempt from immutable artifacts

Design (docs/benchmark/PREREGISTRATION.md): 3 held-out tasks x 3 catalog sizes x
(full_context + {semantic_top_k, hybrid, hierarchical} x k in {3,5,10}) = 90 cells per
repetition, r = 5 repetitions, 450 attempts. Each repetition is one block containing every
cell once, shuffled with seed SEED + block. reported=true: production indexes only.
Run detached (setsid nohup) so it does not depend on an interactive session.
"""
import dataclasses
import hashlib
import json
import random
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'scripts/t044-probe'))
sys.path.insert(0, str(ROOT / 'scripts/t033-pilot'))
from contracts.validate import canonical_bytes, canonical_hash, load_bytes  # noqa: E402
from hosted_runner import HostedRunConfig, run  # noqa: E402
import run_t033_pilot as pilot  # noqa: E402  (ledger_blocked / reconcile helpers)

MANIFEST = ROOT / 'docs/benchmark/campaign/t034-v1.json'
PREREG = ROOT / 'docs/benchmark/PREREGISTRATION.md'
RUNS = ROOT / 'artifacts/private/t034-runs/attempts'
SUMMARY = ROOT / 'artifacts/exports/t034-v1'
STRATEGIES = ('full_context', 'semantic_top_k', 'hybrid', 'hierarchical')
SIZES = (10, 100, 1000)
KS = (3, 5, 10)
TASKS = ('draft-workshop-invoice', 'customer-project-id', 'find-advisory-timesheet')
REPETITIONS = 5
SEED = 20261124
BASE = dataclasses.replace(pilot.BASE, out_dir=ROOT / 'artifacts/admission/t034-latest', admit_scope='T034 campaign',
                           private_dir_prefix='t034', artifacts_parent=RUNS)


def index_file(size):
    return pilot.index_file(size)


def cells():
    out = []
    for task in TASKS:
        for size in SIZES:
            out.append(('full_context', size, task, None))
            for strategy in STRATEGIES[1:]:
                for k in KS:
                    out.append((strategy, size, task, k))
    return out


def selection(strategy, size, k):
    ranked = strategy != 'full_context'
    return dict(schema_version=1, kind='mcpbench.hosted-retrieval-selection', strategy=strategy, catalog_size=size,
                k=k if ranked else None, index_file=index_file(size) if ranked else None, reported=ranked)


def freeze():
    if MANIFEST.exists():
        raise SystemExit('campaign manifest already frozen')
    from eval.fixtures.heldout import HELDOUT_TASKS, validate_heldout_corpus
    validate_heldout_corpus()
    assert set(TASKS) == set(HELDOUT_TASKS)
    attempts, n = [], 0
    for block in range(1, REPETITIONS + 1):
        order = cells()
        random.Random(SEED + block).shuffle(order)
        for strategy, size, task, k in order:
            n += 1
            attempts.append(dict(order_index=n, block=block, run_id=f'run-t034-{n:03d}', attempt_id=f'attempt-t034-{n:03d}',
                                 strategy=strategy, catalog_size=size, k=k, task_id=task, repetition=block,
                                 selection=selection(strategy, size, k)))
    doc = dict(schema_version=1, kind='mcpbench.campaign-manifest', campaign_id='t034-v1',
               frozen_at=datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'), purpose='campaign', held_out=True,
               seed=SEED, model_id='openai/gpt-oss-20b', provider_slug='amazon-bedrock/eu-west-1', ks=list(KS),
               strategies=list(STRATEGIES), catalog_sizes=list(SIZES), tasks=list(TASKS), repetitions=REPETITIONS,
               cells_per_repetition=len(cells()), budgets=BASE.budgets, attempt_count=len(attempts), attempts=attempts)
    MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    MANIFEST.write_bytes(canonical_bytes(doc) + b'\n')
    print(json.dumps(dict(manifest=str(MANIFEST.relative_to(ROOT)), manifest_hash=canonical_hash(doc), attempts=len(attempts))))


def registered_index_hashes():
    """{index_file: index_sha256} from PREREGISTRATION.md Addendum A (machine block)."""
    text = PREREG.read_text()
    m = re.search(r'<!-- campaign-indexes\n(.*?)\n-->', text, re.S)
    if not m:
        raise SystemExit('Addendum A (campaign index hashes) not published; refusing to run held-out attempts')
    return json.loads(m.group(1))


def verify():
    from launcher.hosted_retrieval import index_body_sha256, read_index
    want = registered_index_hashes()
    for size in SIZES:
        name = index_file(size)
        digest, _ = index_body_sha256(read_index(ROOT / name))
        if want.get(name) != digest:
            raise SystemExit(f'{name}: index hash differs from Addendum A')
    print(json.dumps(dict(verified=sorted(want))))


def run_all():
    verify()
    doc = load_bytes(MANIFEST.read_bytes())
    previous = None
    for row in doc['attempts']:
        if (RUNS / row['run_id']).exists():
            previous = row['run_id']
            continue
        if pilot.ledger_blocked() and not (previous and reconcile(previous)):
            print(json.dumps(dict(run_id=row['run_id'], stopped='ledger_blocked')), flush=True)
            return 1
        cfg = dataclasses.replace(BASE, task_id=row['task_id'], retrieval=row['selection'],
                                  admit_scope=f"T034 {row['order_index']}: {row['strategy']}/{row['catalog_size']}/k{row['k']}/{row['task_id']}",
                                  planned_run=dict(run_id=row['run_id'], attempt_id=row['attempt_id']))
        code = run(cfg)
        print(json.dumps(dict(order=row['order_index'], run_id=row['run_id'], strategy=row['strategy'], size=row['catalog_size'],
                              k=row['k'], task=row['task_id'], returncode=code)), flush=True)
        previous = row['run_id']
    if pilot.ledger_blocked() and previous:
        reconcile(previous)
    return 0


def run_root_of(run_id):
    for plan in sorted((ROOT / 'artifacts/private').glob('t034-*/live-plan.json'), reverse=True):
        if json.loads(plan.read_text()).get('planned_run', {}).get('run_id') == run_id:
            return plan.parent
    return None


def reconcile(run_id):
    original = pilot.run_root_of
    pilot.run_root_of = run_root_of
    try:
        return pilot.reconcile(run_id)
    finally:
        pilot.run_root_of = original


def summary():
    original = (pilot.MANIFEST, pilot.RUNS, pilot.SUMMARY)
    pilot.MANIFEST, pilot.RUNS, pilot.SUMMARY = MANIFEST, RUNS, SUMMARY
    try:
        pilot.summary()
    finally:
        pilot.MANIFEST, pilot.RUNS, pilot.SUMMARY = original


if __name__ == '__main__':
    mode = sys.argv[1] if len(sys.argv) > 1 else ''
    raise SystemExit({'freeze': freeze, 'verify': verify, 'run': run_all, 'summary': summary}.get(mode, lambda: sys.exit(__doc__))() or 0)
