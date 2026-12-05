import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import regrade_bug087 as rg  # noqa: E402


def state(kind='draft_invoice', db_pass=False, failures=None):
    return dict(snapshot=dict(run_id='run-x', attempt_id='att-x'), config=dict(idempotency_key='idem-x'),
                task=dict(expected_state=dict(kind=kind)), fixture={}, mapping={}, receipt={}, db_pass=db_pass,
                answer_pass=True, budget_pass=True, agent=dict(status='completed'), unauthorized=0,
                failures=failures if failures is not None else
                [dict(stage='grading', code='state_incorrect', disposition='terminal')])


ROW = dict(run_id='run-x', comparison_valid=True, db_oracle_pass=False, task_success=False, overall_status='failed',
           failure_stage='grading', failure_code='state_incorrect', failure_count=1, null_reasons={})


class RegradeRowTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        rg.RUNS = Path(self.tmp.name)
        (rg.RUNS / 'run-x/evaluator/private').mkdir(parents=True)

    def tearDown(self):
        self.tmp.cleanup()

    def run_row(self, st, verdict, row=ROW):
        (rg.RUNS / 'run-x/evaluator/private/settle-grade-state.json').write_text(json.dumps(st))
        with mock.patch.object(rg, 'grade_state', return_value=mock.Mock(passed=verdict)):
            return rg.regrade_row(dict(row))

    def test_draft_flip_recomputes_success_and_failure_fields(self):
        new, flipped = self.run_row(state(), True)
        self.assertTrue(flipped)
        self.assertEqual((new['task_success'], new['overall_status'], new['failure_code'], new['failure_count']),
                         (True, 'passed', None, 0))
        self.assertEqual(new['null_reasons']['failure_code'], 'no_failure_recorded')

    def test_flip_with_other_terminal_failure_stays_failed(self):
        fails = [dict(stage='agent', code='budget_exhausted', disposition='terminal'),
                 dict(stage='grading', code='state_incorrect', disposition='terminal')]
        new, flipped = self.run_row(state(failures=fails), True)
        self.assertTrue(flipped)
        self.assertEqual((new['task_success'], new['failure_code'], new['failure_count']), (False, 'budget_exhausted', 1))

    def test_refuses_unexpected_changes(self):
        with self.assertRaisesRegex(SystemExit, 'unexpected verdict change'):
            self.run_row(state(kind='read_only'), True)
        with self.assertRaisesRegex(SystemExit, 'unexpected verdict change'):
            self.run_row(state(db_pass=True), False)

    def test_unchanged_and_invalid_rows_pass_through(self):
        self.assertEqual(self.run_row(state(), False), (ROW, False))
        invalid = dict(ROW, comparison_valid=False)
        self.assertEqual(rg.regrade_row(invalid), (invalid, False))


if __name__ == '__main__':
    unittest.main()
