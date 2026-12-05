#!/usr/bin/env python3
"""T051 campaign v2 (held-out v2 tasks, breadth catalog v2, profile P2), registered by
docs/benchmark/PREREGISTRATION-v2.md.

  freeze   write the campaign manifest (seeded, block-randomized order); commit it before run
  verify   check the v2 campaign indexes against the preregistration's Addendum A machine block
  run      execute planned attempts serially in manifest order; never re-run a launched one
  summary  one CSV/JSON row per planned attempt from immutable artifacts

Design: 3 held-out v2 tasks x 3 catalog sizes x (full_context + {semantic_top_k, hybrid,
hierarchical} x k in {3,5,10}) = 90 cells per repetition, r = 3, 270 attempts. Each repetition is
one block containing every cell once, shuffled with random.Random(SEED + block). Every selection
names protocol mcpbench-retrieval-v2 (catalog/scaled-v2, real-tool description overlay).

Outage guard (scripts/t044-probe/outage_guard.py): after a launched attempt that never got a
successful model call with a transport/provider failure, launches pause until the pinned endpoint
is healthy; if the guard gives up the campaign stops. The affected attempt stays a row. Attempts
refused before launch (no run directory) are retried once, after the main pass, in manifest order
(not-started rule, BUG-078). Run detached (setsid nohup) so it survives SSH loss.

Running `freeze` or `run` is gated (published preregistration, AGENTS.md resource admission,
rebuilt images, paid OpenRouter calls). Offline tests: test_run_t051.py.
"""
import dataclasses
import hashlib
import json
import random
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'scripts/t044-probe'))
sys.path.insert(0, str(ROOT / 'scripts/t048-gemma-probe'))
from contracts.validate import canonical_bytes, canonical_hash, load_bytes  # noqa: E402
from hosted_runner import run  # noqa: E402
import outage_guard  # noqa: E402
import run_probe as probe  # noqa: E402  (P2 base config, ledger reconcile)

CAMPAIGN_ID = 't051-v2'
MANIFEST = ROOT / 'docs/benchmark/campaign/t051-v2.json'
PREREG = ROOT / 'docs/benchmark/PREREGISTRATION-v2.md'
RUNS = ROOT / 'artifacts/private/t051-runs/attempts'
SUMMARY = ROOT / 'artifacts/exports/t051-v2'
PRIVATE_PREFIX = 't051-campaign'
PROTOCOL = 'mcpbench-retrieval-v2'
STRATEGIES = ('full_context', 'semantic_top_k', 'hybrid', 'hierarchical')
SIZES = (10, 100, 1000)
KS = (3, 5, 10)
TASKS = ('draft-studio-advisory-invoice-alt-f', 'advisory-timesheet-project-id', 'studio-billable-timesheet-ids')
REPETITIONS = 3
SEED = 20261126
# frozen_config_hash (eval/export/plan.py) of the P2 HostedConfig; equal in all 31 T048 probe bundles.
P2_CONFIG_HASH = '6cda5692b7a5a921cf1878f9628ecf6a4f96d1c09a2576ee395d0e245862372a'
BASE = dataclasses.replace(probe.BASE, out_dir=ROOT / 'artifacts/admission/t051-latest', image_tag='t051-v2',
                           admit_scope='T051 campaign', private_dir_prefix=PRIVATE_PREFIX, artifacts_parent=RUNS)


def index_file(size):
    return f'catalog/scaled-v2/{size}.prod-index.json'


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
                k=k if ranked else None, index_file=index_file(size) if ranked else None, reported=ranked,
                protocol=PROTOCOL)


def planned_attempts():
    attempts, n = [], 0
    for block in range(1, REPETITIONS + 1):
        order = cells()
        random.Random(SEED + block).shuffle(order)
        for strategy, size, task, k in order:
            n += 1
            attempts.append(dict(order_index=n, block=block, run_id=f'run-t051-{n:03d}', attempt_id=f'attempt-t051-{n:03d}',
                                 strategy=strategy, catalog_size=size, k=k, task_id=task, repetition=block,
                                 selection=selection(strategy, size, k)))
    return attempts


def manifest_document(frozen_at):
    attempts = planned_attempts()
    return dict(schema_version=1, kind='mcpbench.campaign-manifest', campaign_id=CAMPAIGN_ID, frozen_at=frozen_at,
                purpose='campaign', held_out=True, seed=SEED, model_id=probe.MODEL_ID, provider_slug=probe.PROVIDER_SLUG,
                hosted_config_hash=P2_CONFIG_HASH,
                protocol=PROTOCOL, ks=list(KS), strategies=list(STRATEGIES), catalog_sizes=list(SIZES), tasks=list(TASKS),
                repetitions=REPETITIONS, cells_per_repetition=len(cells()), budgets=BASE.budgets,
                attempt_count=len(attempts), attempts=attempts)


def heldout_v2_only(task_ids):
    from eval.fixtures.heldout import HELDOUT_V2_TASKS, validate_heldout_corpus
    validate_heldout_corpus(version='2')
    if set(TASKS) != set(HELDOUT_V2_TASKS) or not set(task_ids) <= set(TASKS):
        raise SystemExit('campaign tasks are not exactly the held-out v2 corpus')


def preregistration_published():
    """PREREGISTRATION-v2.md must be committed unmodified and register every held-out v2 file hash."""
    rel = str(PREREG.relative_to(ROOT))
    tracked = subprocess.run(['git', 'ls-files', '--error-unmatch', '--', rel], cwd=ROOT, capture_output=True)
    clean = subprocess.run(['git', 'diff', '--quiet', 'HEAD', '--', rel], cwd=ROOT, capture_output=True)
    if tracked.returncode or clean.returncode:
        raise SystemExit('PREREGISTRATION-v2.md is not published (committed unmodified)')
    manifest = json.loads((ROOT / 'eval/fixtures/heldout-v2/manifest.json').read_text())
    text = PREREG.read_text()
    if not all(digest in text for digest in manifest['files'].values()):
        raise SystemExit('PREREGISTRATION-v2.md does not register every held-out v2 task file hash')


def freeze():
    if MANIFEST.exists():
        raise SystemExit('campaign manifest already frozen')
    preregistration_published()
    heldout_v2_only(TASKS)
    doc = manifest_document(datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'))
    MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    MANIFEST.write_bytes(canonical_bytes(doc) + b'\n')
    print(json.dumps(dict(manifest=str(MANIFEST.relative_to(ROOT)), manifest_hash=canonical_hash(doc), attempts=len(doc['attempts']))))


def check_manifest(doc):
    preregistration_published()
    if doc != manifest_document(doc['frozen_at']):
        raise SystemExit('campaign manifest differs from its seeded derivation')
    heldout_v2_only(list(doc['tasks']) + [row['task_id'] for row in doc['attempts']])
    if not probe.manifest_committed(MANIFEST):
        raise SystemExit('campaign manifest is not committed unmodified; commit it before running')


def registered_index_hashes(text=None):
    """{index_file: index_sha256} from the preregistration's Addendum A machine block."""
    text = PREREG.read_text() if text is None else text
    m = re.search(r'<!-- campaign-indexes\n(.*?)\n-->', text, re.S)
    if not m:
        raise SystemExit('Addendum A (campaign index hashes) not published; refusing to run held-out attempts')
    return json.loads(m.group(1))


def heldout_query_hashes():
    """{task_id: sha256(prompt)} for the held-out v2 tasks (the agent's index lookup key)."""
    from eval.fixtures.heldout import task_path
    return {task: hashlib.sha256(json.loads(task_path(task).read_text())['prompt'].encode('utf-8')).hexdigest()
            for task in TASKS}


def check_index_manifest(manifest, name, queries):
    """A campaign index must be a protocol-v2 index holding every held-out v2 query vector."""
    if manifest.get('index_file') != name or manifest.get('protocol_id') != PROTOCOL:
        raise SystemExit(f'{name}: not a {PROTOCOL} index manifest')
    have = {q['query_sha256']: set(q['task_ids']) for q in manifest.get('queries', [])}
    for task, digest in queries.items():
        if task not in have.get(digest, set()):
            raise SystemExit(f'{name}: missing held-out query vector for {task}; rebuild with the v2 addendum command')


def verify():
    from launcher.hosted_retrieval import index_body_sha256, read_index
    want, queries = registered_index_hashes(), heldout_query_hashes()
    for size in SIZES:
        name = index_file(size)
        digest, _ = index_body_sha256(read_index(ROOT / name))
        if want.get(name) != digest:
            raise SystemExit(f'{name}: index hash differs from Addendum A')
        manifest = json.loads((ROOT / name.replace('.prod-index.json', '.prod-index.manifest.json')).read_text())
        if manifest.get('index_sha256') != digest:
            raise SystemExit(f'{name}: index manifest does not describe the committed index')
        check_index_manifest(manifest, name, queries)
    print(json.dumps(dict(verified=sorted(want))))


def run_root_of(run_id):
    for plan in sorted((ROOT / 'artifacts/private').glob(PRIVATE_PREFIX + '-*/live-plan.json'), reverse=True):
        if json.loads(plan.read_text()).get('planned_run', {}).get('run_id') == run_id:
            return plan.parent
    return None


def reconcile(run_id):
    original = probe.run_root_of
    probe.run_root_of = run_root_of
    try:
        return probe.reconcile(run_id)
    finally:
        probe.run_root_of = original


def launch(row, *, runner=run, log=print):
    cfg = dataclasses.replace(BASE, task_id=row['task_id'], retrieval=row['selection'],
                              admit_scope=f"{CAMPAIGN_ID} {row['order_index']}: {row['strategy']}/{row['catalog_size']}/k{row['k']}/{row['task_id']}",
                              planned_run=dict(run_id=row['run_id'], attempt_id=row['attempt_id']))
    code = runner(cfg)
    log(json.dumps(dict(order=row['order_index'], run_id=row['run_id'], strategy=row['strategy'], size=row['catalog_size'],
                        k=row['k'], task=row['task_id'], returncode=code)), flush=True)
    return code


def run_all(*, runner=run, blocked=None, settle=None, guard=None, log=print):
    """Serial manifest-order execution. Injectable seams keep the control flow testable offline."""
    blocked = blocked or probe.ledger_blocked
    settle = settle or reconcile
    guard = guard or (lambda: outage_guard.wait_until_healthy(probe.MODEL_ID, probe.PROVIDER_SLUG,
                                                              log=lambda m: log(m, flush=True)))
    if runner is run:
        if not (ROOT / '.venv/bin/python').is_file():  # host reconcilers run from ROOT/.venv
            raise SystemExit('run from the main checkout: ROOT/.venv/bin/python is missing')
        verify()
        check_manifest(load_bytes(MANIFEST.read_bytes()))
    doc = load_bytes(MANIFEST.read_bytes())
    # previous = the attempt launched most recently (its grant is the one to settle),
    # never merely the last existing directory in manifest order (BUG-084).
    existing = [RUNS / r['run_id'] for r in doc['attempts'] if (RUNS / r['run_id']).exists()]
    previous = max(existing, key=lambda d: d.stat().st_mtime).name if existing else None
    not_started = []

    def one(row):
        nonlocal previous
        if blocked() and not (previous and settle(previous)):
            log(json.dumps(dict(run_id=row['run_id'], stopped='ledger_blocked')), flush=True)
            return False
        launch(row, runner=runner, log=log)
        if not (RUNS / row['run_id']).exists():
            return None
        previous = row['run_id']
        if outage_guard.attempt_hit_outage(RUNS / row['run_id']) and not guard():
            log(json.dumps(dict(run_id=row['run_id'], stopped='outage_guard_gave_up')), flush=True)
            return False
        return True

    for row in doc['attempts']:
        if (RUNS / row['run_id']).exists():
            continue
        outcome = one(row)
        if outcome is False:
            return 1
        if outcome is None:
            not_started.append(row)
    for row in not_started:  # not-started rule: once more, at the end, in manifest order
        outcome = one(row)
        if outcome is False:
            return 1
        if outcome is None:
            log(json.dumps(dict(run_id=row['run_id'], not_started_final=True)), flush=True)
    if blocked() and previous:
        settle(previous)
    return 0


def summary():
    original = (probe.MANIFEST, probe.RUNS, probe.SUMMARY)
    probe.MANIFEST, probe.RUNS, probe.SUMMARY = MANIFEST, RUNS, SUMMARY
    try:
        probe.summary()
    finally:
        probe.MANIFEST, probe.RUNS, probe.SUMMARY = original
    # Self-describing rows: every campaign row names its protocol and catalog family.
    doc = json.loads((SUMMARY / 'probe.json').read_text())
    for row in doc['rows']:
        row.update(protocol=PROTOCOL, catalog_family='2')
    (SUMMARY / 'campaign.json').write_text(json.dumps(doc, indent=1))
    import csv
    with open(SUMMARY / 'campaign.csv', 'w', newline='') as f:
        cols = list(dict.fromkeys(k for r in doc['rows'] for k in r))
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(doc['rows'])
    (SUMMARY / 'probe.json').unlink()
    (SUMMARY / 'probe.csv').unlink()


if __name__ == '__main__':
    mode = sys.argv[1] if len(sys.argv) > 1 else ''
    raise SystemExit({'freeze': freeze, 'verify': verify, 'run': run_all, 'summary': summary}.get(mode, lambda: sys.exit(__doc__))() or 0)
