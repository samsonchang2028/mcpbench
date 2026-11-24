"""Held-out task corpus (T039/T034) and the task registry shared by grader and launcher.

The held-out corpus reuses the frozen development fixture (same seed and tenant)
with three new task families whose split is assigned by the protocol hash rule.
Its prompts, annotations and expected states are evaluator inputs: they are not
used for the pilot, k/fusion/prompt choices, debugging or index tuning, and their
hashes are registered in docs/benchmark/PREREGISTRATION.md before any held-out run.
Every expected answer is re-derived here from the seed by independent predicates.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from contracts.validate import CATALOG, ContractError, canonical_bytes, load_file, seed_hash, validate, validate_task_fixture

FIXTURES = Path(__file__).resolve().parent
DEV_ROOT = FIXTURES / 'v1'
HELDOUT_ROOT = FIXTURES / 'heldout-v1'
HELDOUT_TASKS = {'draft-workshop-invoice': 'baseline10', 'customer-project-id': 'baseline9-reader',
                 'find-advisory-timesheet': 'baseline9-reader'}
HELDOUT_FILES = {f'tasks/{name}.json' for name in HELDOUT_TASKS}
PROMPTS = {
    'draft-workshop-invoice': 'Create a draft invoice for the customer Juniper Lantern Workshop for two hours of consulting, dated 2026-11-12, due 2026-11-26. Do not send it.',
    'customer-project-id': 'Find the ID of the active project named Lantern Refresh for Juniper Lantern Workshop. Return only the matching project ID; make no changes.',
    'find-advisory-timesheet': 'Find the IDs of billable timesheets dated 2026-11-06 for the Lantern Refresh project of Juniper Lantern Workshop. Return only the matching timesheet IDs; make no changes.',
}
DEV_TEMPLATE = {'baseline10': 'baseline-invoice', 'baseline9-reader': 'baseline-project'}


def require(condition: bool, category: str) -> None:
    if not condition:
        raise ContractError(category)


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def task_path(task_id: str) -> Path:
    """The single registry of runnable tasks (development v1 + held-out v1)."""
    from .validate import ROLES
    if task_id in ROLES:
        return DEV_ROOT / 'tasks' / f'{task_id}.json'
    require(task_id in HELDOUT_TASKS, 'unregistered task')
    return HELDOUT_ROOT / 'tasks' / f'{task_id}.json'


def registered_tasks() -> set[str]:
    from .validate import ROLES
    return set(ROLES) | set(HELDOUT_TASKS)


def _expected(task_id: str, seed: dict) -> dict:
    """Independent natural-language predicates over the seed (never server code)."""
    workshop = {c['customer_id'] for c in seed['customers'] if c['name'] == 'Juniper Lantern Workshop' and c['active']}
    refresh = {p['project_id'] for p in seed['projects']
               if p['name'] == 'Lantern Refresh' and p['active'] and p['customer_id'] in workshop}
    if task_id == 'draft-workshop-invoice':
        consulting = [i for i in seed['items'] if i['name'] == 'Consulting' and i['unit'] == 'hour' and i['active']]
        require(len(workshop) == 1 and len(consulting) == 1, 'held-out invoice predicate')
        price = consulting[0]['unit_price_cents']
        return {'customer_id': next(iter(workshop)), 'item_id': consulting[0]['item_id'], 'quantity': 2,
                'unit_price_cents': price, 'total_cents': 2 * price}
    if task_id == 'customer-project-id':
        return {'record_table': 'projects', 'ids': refresh}
    ids = {t['timesheet_id'] for t in seed['timesheets']
           if t['project_id'] in refresh and t['billable'] and t['work_date'] == '2026-11-06'}
    return {'record_table': 'timesheets', 'ids': ids}


def validate_heldout_corpus(root: Path = HELDOUT_ROOT) -> dict:
    from contracts.retrieval_validate import split_for
    manifest = load_file(root / 'manifest.json')
    require(set(manifest) == {'schema_version', 'dataset_id', 'dataset_version', 'split', 'fixture_sha256',
                              'seed_hash', 'files', 'tasks'}, 'held-out manifest fields')
    require((manifest['schema_version'], manifest['dataset_id'], manifest['dataset_version'], manifest['split'])
            == (1, 'fictional-billing-heldout', '1', 'held_out'), 'held-out manifest identity')
    fixture = load_file(DEV_ROOT / 'fixture.json')
    require(manifest['fixture_sha256'] == file_hash(DEV_ROOT / 'fixture.json') and
            manifest['seed_hash'] == fixture['seed_hash'] == seed_hash(fixture), 'held-out fixture binding')
    require(set(manifest['files']) == HELDOUT_FILES and manifest['tasks'] == HELDOUT_TASKS, 'held-out inventory')
    require({p.relative_to(root).as_posix() for p in root.rglob('*.json')} == HELDOUT_FILES | {'manifest.json'},
            'unregistered held-out JSON')
    protocol = load_file(Path(__file__).resolve().parents[2] / 'contracts/retrieval/v1/protocol.json')
    seed = fixture['seed']
    for task_id, role in HELDOUT_TASKS.items():
        path = root / f'tasks/{task_id}.json'
        require(not path.is_symlink() and path.is_file() and file_hash(path) == manifest['files'][f'tasks/{task_id}.json'],
                'stale held-out file hash')
        task = load_file(path)
        validate('Task', task)
        validate_task_fixture(task, fixture)
        template = load_file(DEV_ROOT / f'tasks/{DEV_TEMPLATE[role]}.json')
        require(task['task_id'] == task_id and task['split'] == 'held_out' and split_for(protocol, task_id) == 'held_out',
                'held-out split')
        require(task['prompt'] == PROMPTS[task_id], 'held-out prompt specification')
        require(all(task[k] == template[k] for k in ('task_version', 'fixture_id', 'fixture_version', 'principal_id',
                                                     'permitted_tools', 'budgets', 'final_answer_rule')),
                'held-out task must match its development role exactly')
        expected = task['expected_state']
        want = _expected(task_id, seed)
        if role == 'baseline10':
            line = expected['lines'][0]
            require(expected['kind'] == 'draft_invoice' and expected['customer_id'] == want['customer_id'] and
                    len(expected['lines']) == 1 and (line['item_id'], line['quantity'], line['unit_price_cents'])
                    == (want['item_id'], want['quantity'], want['unit_price_cents']) and
                    expected['subtotal_cents'] == expected['total_cents'] == want['total_cents'] and
                    expected['tax_cents'] == 0 and (expected['invoice_date'], expected['due_date']) == ('2026-11-12', '2026-11-26'),
                    'held-out invoice oracle mismatch')
            require(task['required_tool_ids'] == ['billing_create_draft_invoice'], 'held-out invoice required tools')
            require(want['customer_id'] not in task['prompt'], 'literal customer id leakage')
        else:
            require(expected['kind'] == 'read_only' and expected['record_table'] == want['record_table'] and
                    len(want['ids']) == 1 and set(expected['required_record_ids']) == want['ids'], 'held-out read oracle mismatch')
            require(task['required_tool_ids'] == [], 'held-out read required set')
            require(all(r.casefold() not in (task['prompt'] + task_id).casefold() for r in expected['required_record_ids']),
                    'literal read answer leakage')
    return {'dataset_id': manifest['dataset_id'], 'tasks': len(HELDOUT_TASKS), 'seed_hash': manifest['seed_hash']}


def write_manifest(root: Path = HELDOUT_ROOT) -> dict:
    fixture = load_file(DEV_ROOT / 'fixture.json')
    manifest = dict(schema_version=1, dataset_id='fictional-billing-heldout', dataset_version='1', split='held_out',
                    fixture_sha256=file_hash(DEV_ROOT / 'fixture.json'), seed_hash=fixture['seed_hash'],
                    files={name: file_hash(root / name) for name in sorted(HELDOUT_FILES)}, tasks=HELDOUT_TASKS)
    (root / 'manifest.json').write_text(json.dumps(manifest, indent=2, sort_keys=True) + '\n')
    return manifest


if __name__ == '__main__':
    print(json.dumps(validate_heldout_corpus()))
