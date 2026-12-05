"""Held-out task corpora (T039/T034 v1, T050 v2) and the task registry shared by grader and launcher.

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

# Campaign v2 (T050). Families were written before their split was computed; a family that hashed
# to development took the first suffix of -alt, -alt-b, -alt-c, ... that hashes to held_out under
# the unchanged split rule. The v1 held-out prompts above are development-only for campaign v2.
HELDOUT_V2_ROOT = FIXTURES / 'heldout-v2'
HELDOUT_V2_TASKS = {'draft-studio-advisory-invoice-alt-f': 'baseline10',
                    'advisory-timesheet-project-id': 'baseline9-reader',
                    'studio-billable-timesheet-ids': 'baseline9-reader'}
HELDOUT_V2_FILES = {f'tasks/{name}.json' for name in HELDOUT_V2_TASKS}
PROMPTS_V2 = {
    'draft-studio-advisory-invoice-alt-f': 'Create a draft invoice for the customer Juniper Lantern Studio for three hours of advisory consulting, dated 2026-11-16, due 2026-11-30. Do not send it.',
    'advisory-timesheet-project-id': 'Find the ID of the project that has a billable timesheet for advisory consulting dated 2026-11-06. Return only the matching project ID; make no changes.',
    'studio-billable-timesheet-ids': 'Find the IDs of billable timesheets dated 2026-11-06 on any project of the customer Juniper Lantern Studio. Return only the matching timesheet IDs; make no changes.',
}
# Campaign v3 follow-up (T052). Six new families on the same frozen fixture, written before their
# split was computed and suffixed as for v2: three answerable with one list tool and three that
# need an implied lookup (customer or project name -> ID) before the answering tool.
HELDOUT_V3_ROOT = FIXTURES / 'heldout-v3'
HELDOUT_V3_TASKS = {'launch-project-by-name-alt-b': 'baseline9-reader',
                    'consult-timesheet-by-minutes-alt-d': 'baseline9-reader',
                    'longest-timesheet-project-id-alt': 'baseline9-reader',
                    'workshop-project-id-alt-j': 'baseline9-reader',
                    'refresh-project-timesheet-ids-alt-b': 'baseline9-reader',
                    'draft-workshop-consulting-invoice-alt-d': 'baseline10'}
HELDOUT_V3_FILES = {f'tasks/{name}.json' for name in HELDOUT_V3_TASKS}
PROMPTS_V3 = {
    'launch-project-by-name-alt-b': 'Find the ID of the active project named Lantern Launch. Return only the matching project ID; make no changes.',
    'consult-timesheet-by-minutes-alt-d': 'Find the IDs of billable timesheets dated 2026-11-06 that logged exactly 120 minutes. Return only the matching timesheet IDs; make no changes.',
    'longest-timesheet-project-id-alt': 'Find the ID of the project that has a billable timesheet of 180 minutes dated 2026-11-06. Return only the matching project ID; make no changes.',
    'workshop-project-id-alt-j': 'Find the ID of the active project of the customer Juniper Lantern Workshop. Return only the matching project ID; make no changes.',
    'refresh-project-timesheet-ids-alt-b': 'Find the IDs of billable timesheets dated 2026-11-06 on the project named Lantern Refresh. Return only the matching timesheet IDs; make no changes.',
    'draft-workshop-consulting-invoice-alt-d': 'Create a draft invoice for the customer Juniper Lantern Workshop for four hours of consulting, dated 2026-11-18, due 2026-12-02. Do not send it.',
}
CORPORA = {
    '1': dict(root=HELDOUT_ROOT, tasks=HELDOUT_TASKS, files=HELDOUT_FILES, prompts=PROMPTS,
              invoice_dates=('2026-11-12', '2026-11-26')),
    '2': dict(root=HELDOUT_V2_ROOT, tasks=HELDOUT_V2_TASKS, files=HELDOUT_V2_FILES, prompts=PROMPTS_V2,
              invoice_dates=('2026-11-16', '2026-11-30')),
    '3': dict(root=HELDOUT_V3_ROOT, tasks=HELDOUT_V3_TASKS, files=HELDOUT_V3_FILES, prompts=PROMPTS_V3,
              invoice_dates=('2026-11-18', '2026-12-02')),
}


def require(condition: bool, category: str) -> None:
    if not condition:
        raise ContractError(category)


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def task_path(task_id: str) -> Path:
    """The single registry of runnable tasks (development v1 + held-out v1 and v2)."""
    from .validate import ROLES
    if task_id in ROLES:
        return DEV_ROOT / 'tasks' / f'{task_id}.json'
    version = corpus_of(task_id)
    require(version is not None, 'unregistered task')
    return CORPORA[version]['root'] / 'tasks' / f'{task_id}.json'


def corpus_of(task_id: str) -> str | None:
    """Held-out corpus version ('1', '2' or '3') of a task, or None for development tasks."""
    return next((v for v, c in CORPORA.items() if task_id in c['tasks']), None)


def registered_tasks() -> set[str]:
    from .validate import ROLES
    return set(ROLES).union(*(c['tasks'] for c in CORPORA.values()))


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
    if task_id == 'find-advisory-timesheet':
        ids = {t['timesheet_id'] for t in seed['timesheets']
               if t['project_id'] in refresh and t['billable'] and t['work_date'] == '2026-11-06'}
        return {'record_table': 'timesheets', 'ids': ids}
    on_date = [t for t in seed['timesheets'] if t['billable'] and t['work_date'] == '2026-11-06']
    if task_id == 'launch-project-by-name-alt-b':
        return {'record_table': 'projects', 'ids': {p['project_id'] for p in seed['projects']
                                                   if p['name'] == 'Lantern Launch' and p['active']}}
    if task_id == 'consult-timesheet-by-minutes-alt-d':
        return {'record_table': 'timesheets', 'ids': {t['timesheet_id'] for t in on_date if t['minutes'] == 120}}
    if task_id == 'longest-timesheet-project-id-alt':
        return {'record_table': 'projects', 'ids': {t['project_id'] for t in on_date if t['minutes'] == 180}}
    if task_id == 'workshop-project-id-alt-j':
        return {'record_table': 'projects', 'ids': {p['project_id'] for p in seed['projects']
                                                   if p['customer_id'] in workshop and p['active']}}
    if task_id == 'refresh-project-timesheet-ids-alt-b':
        named = {p['project_id'] for p in seed['projects'] if p['name'] == 'Lantern Refresh'}
        return {'record_table': 'timesheets', 'ids': {t['timesheet_id'] for t in on_date if t['project_id'] in named}}
    if task_id == 'draft-workshop-consulting-invoice-alt-d':
        consulting = [i for i in seed['items'] if i['name'] == 'Consulting' and i['unit'] == 'hour' and i['active']]
        require(len(workshop) == 1 and len(consulting) == 1, 'held-out invoice predicate')
        price = consulting[0]['unit_price_cents']
        return {'customer_id': next(iter(workshop)), 'item_id': consulting[0]['item_id'], 'quantity': 4,
                'unit_price_cents': price, 'total_cents': 4 * price}
    studio = {c['customer_id'] for c in seed['customers'] if c['name'] == 'Juniper Lantern Studio' and c['active']}
    advisory = [i for i in seed['items'] if i['name'] == 'Advisory consulting' and i['unit'] == 'hour' and i['active']]
    if task_id == 'draft-studio-advisory-invoice-alt-f':
        require(len(studio) == 1 and len(advisory) == 1, 'held-out invoice predicate')
        price = advisory[0]['unit_price_cents']
        return {'customer_id': next(iter(studio)), 'item_id': advisory[0]['item_id'], 'quantity': 3,
                'unit_price_cents': price, 'total_cents': 3 * price}
    if task_id == 'advisory-timesheet-project-id':
        advisory_ids = {i['item_id'] for i in advisory}
        ids = {t['project_id'] for t in seed['timesheets']
               if t['item_id'] in advisory_ids and t['billable'] and t['work_date'] == '2026-11-06'}
        return {'record_table': 'projects', 'ids': ids}
    require(task_id == 'studio-billable-timesheet-ids', 'unregistered task')
    studio_projects = {p['project_id'] for p in seed['projects'] if p['customer_id'] in studio}
    ids = {t['timesheet_id'] for t in seed['timesheets']
           if t['project_id'] in studio_projects and t['billable'] and t['work_date'] == '2026-11-06'}
    return {'record_table': 'timesheets', 'ids': ids}


def validate_heldout_corpus(root: Path | None = None, version: str = '1') -> dict:
    from contracts.retrieval_validate import split_for
    corpus = CORPORA[version]
    root = corpus['root'] if root is None else root
    tasks, files, prompts = corpus['tasks'], corpus['files'], corpus['prompts']
    manifest = load_file(root / 'manifest.json')
    require(set(manifest) == {'schema_version', 'dataset_id', 'dataset_version', 'split', 'fixture_sha256',
                              'seed_hash', 'files', 'tasks'}, 'held-out manifest fields')
    require((manifest['schema_version'], manifest['dataset_id'], manifest['dataset_version'], manifest['split'])
            == (1, 'fictional-billing-heldout', version, 'held_out'), 'held-out manifest identity')
    fixture = load_file(DEV_ROOT / 'fixture.json')
    require(manifest['fixture_sha256'] == file_hash(DEV_ROOT / 'fixture.json') and
            manifest['seed_hash'] == fixture['seed_hash'] == seed_hash(fixture), 'held-out fixture binding')
    require(set(manifest['files']) == files and manifest['tasks'] == tasks, 'held-out inventory')
    require({p.relative_to(root).as_posix() for p in root.rglob('*.json')} == files | {'manifest.json'},
            'unregistered held-out JSON')
    protocol = load_file(Path(__file__).resolve().parents[2] / 'contracts/retrieval/v1/protocol.json')
    seed = fixture['seed']
    for task_id, role in tasks.items():
        path = root / f'tasks/{task_id}.json'
        require(not path.is_symlink() and path.is_file() and file_hash(path) == manifest['files'][f'tasks/{task_id}.json'],
                'stale held-out file hash')
        task = load_file(path)
        validate('Task', task)
        validate_task_fixture(task, fixture)
        template = load_file(DEV_ROOT / f'tasks/{DEV_TEMPLATE[role]}.json')
        require(task['task_id'] == task_id and task['split'] == 'held_out' and split_for(protocol, task_id) == 'held_out',
                'held-out split')
        require(task['prompt'] == prompts[task_id], 'held-out prompt specification')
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
                    expected['tax_cents'] == 0 and (expected['invoice_date'], expected['due_date']) == corpus['invoice_dates'],
                    'held-out invoice oracle mismatch')
            require(task['required_tool_ids'] == ['billing_create_draft_invoice'], 'held-out invoice required tools')
            require(want['customer_id'] not in task['prompt'], 'literal customer id leakage')
        else:
            require(expected['kind'] == 'read_only' and expected['record_table'] == want['record_table'] and
                    len(want['ids']) == 1 and set(expected['required_record_ids']) == want['ids'], 'held-out read oracle mismatch')
            require(task['required_tool_ids'] == [], 'held-out read required set')
            require(all(r.casefold() not in (task['prompt'] + task_id).casefold() for r in expected['required_record_ids']),
                    'literal read answer leakage')
    return {'dataset_id': manifest['dataset_id'], 'tasks': len(tasks), 'seed_hash': manifest['seed_hash']}


def write_manifest(root: Path | None = None, version: str = '1') -> dict:
    corpus = CORPORA[version]
    root = corpus['root'] if root is None else root
    fixture = load_file(DEV_ROOT / 'fixture.json')
    manifest = dict(schema_version=1, dataset_id='fictional-billing-heldout', dataset_version=version, split='held_out',
                    fixture_sha256=file_hash(DEV_ROOT / 'fixture.json'), seed_hash=fixture['seed_hash'],
                    files={name: file_hash(root / name) for name in sorted(corpus['files'])}, tasks=corpus['tasks'])
    (root / 'manifest.json').write_text(json.dumps(manifest, indent=2, sort_keys=True) + '\n')
    return manifest


if __name__ == '__main__':
    print(json.dumps([validate_heldout_corpus(version=v) for v in CORPORA]))
