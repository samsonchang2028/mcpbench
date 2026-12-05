#!/usr/bin/env python3
"""T052 follow-up (held-out v3 tasks, catalog v2 at 1000 tools, profile P2), registered by
docs/benchmark/PREREGISTRATION-v2.md Addendum B.

  freeze   write the T052 manifest (seeded order); commit it before run
  verify   check the T052 index against the Addendum B machine block
  run      execute planned attempts serially in manifest order; never re-run a launched one
  summary  one CSV/JSON row per planned attempt from immutable artifacts

Design: 6 held-out v3 tasks x catalog 1000 x {full_context, semantic_top_k k=10, hierarchical
k=10} = 18 cells, r = 1 (T051 outcomes were deterministic at temperature 0: 0 of 90 cell x task
groups varied across repetitions), 18 attempts run-t052-001..018 in one seeded shuffle.

Everything else is T051's tested machinery (scripts/t051-campaign/run_t051.py): launch,
per-key ledger settlement and its auto-reconcile chain, outage guard, not-started rule,
admission. This module only rebinds that module's campaign definition; run_t051's functions
read these globals at call time. Run detached (setsid nohup). Offline tests: test_run_t052.py.
"""
import dataclasses
import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import run_t051 as base  # noqa: E402

ROOT = base.ROOT
CAMPAIGN_ID = 't052-v3'
SIZES = (1000,)
STRATEGIES = ('full_context', 'semantic_top_k', 'hierarchical')
KS = (10,)
TASKS = ('launch-project-by-name-alt-b', 'consult-timesheet-by-minutes-alt-d', 'longest-timesheet-project-id-alt',
         'workshop-project-id-alt-j', 'refresh-project-timesheet-ids-alt-b', 'draft-workshop-consulting-invoice-alt-d')
REPETITIONS = 1
SEED = 20261204
INDEX_MARKER = 't052-campaign-indexes'


def index_file(size):
    return f'catalog/scaled-v2/{size}.t052.prod-index.json'


def cells():
    out = []
    for task in TASKS:
        for size in SIZES:
            out.append(('full_context', size, task, None))
            for strategy in STRATEGIES[1:]:
                for k in KS:
                    out.append((strategy, size, task, k))
    return out


def planned_attempts():
    attempts, n = [], 0
    for block in range(1, REPETITIONS + 1):
        order = cells()
        base.random.Random(SEED + block).shuffle(order)
        for strategy, size, task, k in order:
            n += 1
            attempts.append(dict(order_index=n, block=block, run_id=f'run-t052-{n:03d}', attempt_id=f'attempt-t052-{n:03d}',
                                 strategy=strategy, catalog_size=size, k=k, task_id=task, repetition=block,
                                 selection=base.selection(strategy, size, k)))
    return attempts


def heldout_v3_only(task_ids):
    from eval.fixtures.heldout import HELDOUT_V3_TASKS, validate_heldout_corpus
    validate_heldout_corpus(version='3')
    if set(TASKS) != set(HELDOUT_V3_TASKS) or not set(task_ids) <= set(TASKS):
        raise SystemExit('campaign tasks are not exactly the held-out v3 corpus')


def preregistration_published():
    """PREREGISTRATION-v2.md must be committed unmodified and register every held-out v3 file hash."""
    rel = str(base.PREREG.relative_to(ROOT))
    tracked = base.subprocess.run(['git', 'ls-files', '--error-unmatch', '--', rel], cwd=ROOT, capture_output=True)
    clean = base.subprocess.run(['git', 'diff', '--quiet', 'HEAD', '--', rel], cwd=ROOT, capture_output=True)
    if tracked.returncode or clean.returncode:
        raise SystemExit('PREREGISTRATION-v2.md is not published (committed unmodified)')
    manifest = json.loads((ROOT / 'eval/fixtures/heldout-v3/manifest.json').read_text())
    text = base.PREREG.read_text()
    if not all(digest in text for digest in manifest['files'].values()):
        raise SystemExit('PREREGISTRATION-v2.md does not register every held-out v3 task file hash')


def registered_index_hashes(text=None):
    """{index_file: index_sha256} from Addendum B's machine block."""
    text = base.PREREG.read_text() if text is None else text
    m = base.re.search(r'<!-- ' + INDEX_MARKER + r'\n(.*?)\n-->', text, base.re.S)
    if not m:
        raise SystemExit('Addendum B (T052 index hash) not published; refusing to run held-out v3 attempts')
    return json.loads(m.group(1))


def heldout_query_hashes():
    """{task_id: sha256(prompt)} for the held-out v3 tasks (the agent's index lookup key)."""
    from eval.fixtures.heldout import task_path
    return {task: hashlib.sha256(json.loads(task_path(task).read_text())['prompt'].encode('utf-8')).hexdigest()
            for task in TASKS}


def verify():
    from launcher.hosted_retrieval import index_body_sha256, read_index
    want, queries = registered_index_hashes(), heldout_query_hashes()
    if set(want) != {index_file(size) for size in SIZES}:
        raise SystemExit('Addendum B must register exactly the T052 index')
    for size in SIZES:
        name = index_file(size)
        digest, _ = index_body_sha256(read_index(ROOT / name))
        if want.get(name) != digest:
            raise SystemExit(f'{name}: index hash differs from Addendum B')
        manifest = json.loads((ROOT / name.replace('-index.json', '-index.manifest.json')).read_text())
        if manifest.get('index_sha256') != digest:
            raise SystemExit(f'{name}: index manifest does not describe the committed index')
        base.check_index_manifest(manifest, name, queries)
    print(json.dumps(dict(verified=sorted(want))))


def bind():
    """Point run_t051's campaign definition at T052 (its functions read these globals at call time)."""
    base.CAMPAIGN_ID, base.SIZES, base.STRATEGIES, base.KS = CAMPAIGN_ID, SIZES, STRATEGIES, KS
    base.TASKS, base.REPETITIONS, base.SEED = TASKS, REPETITIONS, SEED
    base.MANIFEST = ROOT / 'docs/benchmark/campaign/t052-v3.json'
    base.RUNS = ROOT / 'artifacts/private/t052-runs/attempts'
    base.SUMMARY = ROOT / 'artifacts/exports/t052-v3'
    base.PRIVATE_PREFIX = 't052-campaign'
    base.BASE = dataclasses.replace(base.BASE, out_dir=ROOT / 'artifacts/admission/t052-latest', image_tag='t052-v3',
                                    admit_scope='T052 follow-up', private_dir_prefix=base.PRIVATE_PREFIX,
                                    artifacts_parent=base.RUNS)
    base.index_file, base.cells, base.planned_attempts = index_file, cells, planned_attempts
    base.heldout_v2_only = heldout_v3_only
    base.preregistration_published = preregistration_published
    base.registered_index_hashes, base.heldout_query_hashes, base.verify = (
        registered_index_hashes, heldout_query_hashes, verify)
    return base


if __name__ == '__main__':
    b = bind()
    mode = sys.argv[1] if len(sys.argv) > 1 else ''
    raise SystemExit({'freeze': b.freeze, 'verify': b.verify, 'run': b.run_all, 'summary': b.summary}
                     .get(mode, lambda: sys.exit(__doc__))() or 0)
