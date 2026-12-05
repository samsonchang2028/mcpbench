#!/usr/bin/env python3
"""Offline re-grade of the T051 export after BUG-087 (no inference, no evidence rewritten).

BUG-087: grade_state compared a draft invoice line total with the v1 baseline constant
(ASSERTIONS original line_total_cents = 25000), so the v2 held-out draft task
(3 x SVC-ADVISORY = 52500) could never pass. The fix derives the total from the task.

For every comparison-valid row this re-runs the fixed grade_state on the evidence the
evaluator saved (evaluator/private/settle-grade-state.json: task, fixture, mapping,
fence receipt, agent-only snapshot, idempotency key). It refuses unless the recomputed
DB verdict equals the stored one everywhere except draft-invoice rows flipping
False -> True. For a flipped row, task success is recomputed with the evaluator's own
rule (lifecycle.settle_grade) after removing only the grading/state_incorrect failure
the old verdict added. Per-attempt evidence and the original export stay untouched;
a new export is written next to the original with a regrade record.

Caveat recorded per flip (verification_skipped): flipped rows never ran the replay
verifier (the evaluator skipped it because the original failed), so they carry no
verifier calls or cost, and their comparison_valid was computed without a replay.

usage: regrade_bug087.py <source export dir> <new export dir>
"""
import hashlib
import json
import sys
from copy import deepcopy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from eval.export import campaign, export as v1  # noqa: E402
from eval.fixtures.validate import ASSERTIONS  # noqa: E402
from eval.grading import RunScope, grade_state  # noqa: E402

RUNS = ROOT / 'artifacts/private/t051-runs/attempts'
TERMINAL_STAGES = {'admission', 'prepare', 'retrieval', 'agent', 'execution', 'grading'}


def regrade_row(row):
    """(new_row, flipped) for one export row; SystemExit on any unexpected disagreement."""
    if not row['comparison_valid']:
        return row, False
    state = json.loads((RUNS / row['run_id'] / 'evaluator/private/settle-grade-state.json').read_text())
    snap = state['snapshot']
    scope = RunScope(snap['run_id'], snap['attempt_id'], state['config']['idempotency_key'])
    db = grade_state(state['task'], state['fixture'], ASSERTIONS, snap, state['mapping'], state['receipt'], scope).passed
    if db == state['db_pass']:
        if row['db_oracle_pass'] is not db:
            raise SystemExit(f"{row['run_id']}: export db_oracle_pass disagrees with saved state")
        return row, False
    if not (db and not state['db_pass'] and state['task']['expected_state']['kind'] == 'draft_invoice'):
        raise SystemExit(f"{row['run_id']}: unexpected verdict change {state['db_pass']} -> {db}")
    failures = deepcopy(state['failures'])
    drop = next(i for i, f in enumerate(failures) if (f['stage'], f['code']) == ('grading', 'state_incorrect'))
    failures.pop(drop)
    agent = state['agent']
    original = bool(db and state['answer_pass'] and state['budget_pass'] and agent and agent['status'] == 'completed'
                    and not state['unauthorized']
                    and not any(f['disposition'] == 'terminal' and f['stage'] in TERMINAL_STAGES for f in failures))
    new = dict(row, db_oracle_pass=True, task_success=original,
               overall_status='passed' if original and row['comparison_valid'] else 'failed')
    terminal = [f for f in failures if f['disposition'] == 'terminal']
    first = (terminal or failures or [None])[0]
    reasons = dict(row['null_reasons'])
    new['failure_count'] = len(failures)
    if first is None:
        new.update(failure_stage=None, failure_code=None)
        reasons['failure_stage'] = reasons['failure_code'] = 'no_failure_recorded'
    else:
        new.update(failure_stage=first['stage'], failure_code=first['code'])
        reasons.pop('failure_stage', None), reasons.pop('failure_code', None)
    new['null_reasons'] = reasons
    return new, True


def main(argv):
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    src, out = Path(argv[0]), Path(argv[1])
    if out.exists():
        raise SystemExit(f'{out} exists; refusing to overwrite')
    raw = (src / 'attempts.v2.json').read_bytes()
    doc = json.loads(raw)
    rows, flips = [], []
    for row in doc['rows']:
        new, flipped = regrade_row(row)
        rows.append(new)
        if flipped:
            flips.append(dict(run_id=row['run_id'], strategy=row['strategy'], catalog_size=row['catalog_size'],
                              k=row['k'], task_id=row['task_id'], task_success=new['task_success'],
                              verification_skipped=True))
    doc['rows'] = rows
    doc['summary'] = campaign.summary(rows)  # same aggregate the campaign exporter writes
    out.mkdir(parents=True)
    saved = v1.COLUMN_NAMES
    try:  # exactly as eval/export/campaign.write: v1 csv_text over the v2 column list
        v1.COLUMN_NAMES = campaign.COLUMN_NAMES
        csv = v1.csv_text(rows)
    finally:
        v1.COLUMN_NAMES = saved
    (out / campaign.CSV_NAME).write_text(csv)
    (out / campaign.JSON_NAME).write_text(json.dumps(doc, indent=2, sort_keys=True, allow_nan=False) + '\n')
    record = dict(kind='mcpbench.regrade', bug='BUG-087', source_export=str(src / 'attempts.v2.json'),
                  source_sha256=hashlib.sha256(raw).hexdigest(), rows=len(rows), flipped_db_verdicts=len(flips),
                  new_successes=sum(f['task_success'] for f in flips), flips=flips)
    (out / 'regrade.json').write_text(json.dumps(record, indent=1))
    print(json.dumps({k: record[k] for k in ('rows', 'flipped_db_verdicts', 'new_successes')}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
