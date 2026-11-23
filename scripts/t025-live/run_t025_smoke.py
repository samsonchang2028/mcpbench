#!/usr/bin/env python3
"""T025 ten-tool full-context baseline: three serial development-only attempts.

One attempt each on baseline-invoice, baseline-project, baseline-time (all
split=development; no held-out task is opened). Same frozen model/budget/config
as T045, pinned full-context exposure. Every outcome is reported; none retried.
"""
import dataclasses
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts/t044-probe'))
from hosted_runner import HostedRunConfig, run  # noqa: E402

TASKS = ('baseline-invoice', 'baseline-project', 'baseline-time')
BASE = HostedRunConfig(
    out_dir=ROOT / 'artifacts/admission/t025-live-latest', image_tag='paid-live', task_id='',
    admit_scope='T025 ten-tool full-context development smoke', private_dir_prefix='t025-live',
    budgets=dict(context_tokens=8192, completion_tokens=1024, reasoning_effort='low', temperature=0,
                 model_requests=8, tool_calls=12, transient_retries=1, model_timeout_ms=120000,
                 task_timeout_ms=300000),
    retrieval=dict(schema_version=1, kind='mcpbench.hosted-retrieval-selection', strategy='full_context',
                   catalog_size=10, k=None, index_file=None, reported=False),
    artifacts_parent=ROOT / 'artifacts/private/t025-runs/attempts')


def main():
    for task in TASKS:
        task_doc = json.loads((ROOT / f'eval/fixtures/v1/tasks/{task}.json').read_text())
        assert task_doc['split'] == 'development'
        code = run(dataclasses.replace(BASE, task_id=task, admit_scope=f'{BASE.admit_scope}: {task}'))
        print(json.dumps(dict(task=task, returncode=code)), flush=True)


if __name__ == '__main__':
    main()
