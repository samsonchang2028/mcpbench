import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import reconcile_unstarted  # noqa: E402
from reconcile_unstarted import termination_evidence  # noqa: E402


class TerminationEvidenceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.attempt = Path(self.tmp.name) / 'run-x'
        (self.attempt / 'journal').mkdir(parents=True)

    def tearDown(self):
        self.tmp.cleanup()

    def put(self, name, body, mtime):
        p = self.attempt / 'journal' / name
        p.write_text(body)
        os.utime(p, (mtime, mtime))

    def test_exited_attempt_uses_observation(self):
        self.put('hosted-agent-observation.json',
                 json.dumps(dict(run_id='run-x', returncode=1, termination='exited')), 1000)
        self.assertEqual(termination_evidence(self.attempt, 'run-x', interrupted=False), (1, 1000))

    def test_exited_mode_refuses_missing_observation(self):
        self.put('reserved-hosted-agent-observation.json', '{"trunc', 1000)
        with self.assertRaises(FileNotFoundError):
            termination_evidence(self.attempt, 'run-x', interrupted=False)

    def test_interrupted_uses_newest_journal_entry(self):
        self.put('hosted-reserved.json', '{}', 900)
        self.put('reserved-hosted-agent-observation.json', '{"trunc', 1000)
        self.assertEqual(termination_evidence(self.attempt, 'run-x', interrupted=True), (None, 1000))

    def test_interrupted_refuses_when_exit_was_recorded(self):
        self.put('reserved-hosted-agent-observation.json', '{}', 900)
        self.put('hosted-agent-observation.json', '{}', 1000)
        with self.assertRaisesRegex(SystemExit, 'without --interrupted'):
            termination_evidence(self.attempt, 'run-x', interrupted=True)

    def test_interrupted_refuses_without_reservation_entry(self):
        self.put('hosted-reserved.json', '{}', 900)
        with self.assertRaisesRegex(SystemExit, 'no reservation journal entry'):
            termination_evidence(self.attempt, 'run-x', interrupted=True)

    def test_interrupted_refuses_dangling_observation_symlink(self):
        self.put('reserved-hosted-agent-observation.json', '{}', 900)
        (self.attempt / 'journal/hosted-agent-observation.json').symlink_to(self.attempt / 'missing')
        with self.assertRaisesRegex(SystemExit, 'without --interrupted'):
            termination_evidence(self.attempt, 'run-x', interrupted=True)


class MainGuardTest(unittest.TestCase):
    def test_usage_on_wrong_arg_count(self):
        self.assertEqual(reconcile_unstarted.main([]), 2)
        self.assertEqual(reconcile_unstarted.main(['--interrupted']), 2)

    def test_interrupted_refuses_while_owned_container_exists(self):
        with tempfile.TemporaryDirectory() as tmp:
            attempt = Path(tmp) / 'runs/run-x'
            (attempt / 'journal').mkdir(parents=True)
            (attempt / 'agent-output/transport').mkdir(parents=True)
            (attempt / 'journal/reserved-hosted-agent-observation.json').write_text('{')
            plan = dict(planned_run=dict(run_id='run-x'), artifacts_parent=str(Path(tmp) / 'runs'))
            with mock.patch.object(reconcile_unstarted, 'load_plan', return_value=plan), \
                    mock.patch.object(reconcile_unstarted, 'owned_containers', return_value=['abc']), \
                    mock.patch.object(reconcile_unstarted, 'HostedLedger') as ledger:
                with self.assertRaisesRegex(SystemExit, 'container still exists'):
                    reconcile_unstarted.main(['--interrupted', tmp])
                ledger.open.assert_not_called()


if __name__ == '__main__':
    unittest.main()
