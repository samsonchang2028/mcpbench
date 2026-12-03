import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import reconcile_lost  # noqa: E402


def lost_call(**kw):
    return dict(dict(status='unknown', generation_id=None, request_id='req-1'), **kw)


class InterruptedLostTest(unittest.TestCase):
    """--interrupted refusals happen before any key fetch or ledger open (BUG-085)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.attempt = root / 'runs/run-x'
        (self.attempt / 'journal').mkdir(parents=True)
        (self.attempt / 'agent-output/transport').mkdir(parents=True)
        (self.attempt / 'journal/reserved-hosted-agent-observation.json').write_text('{')
        self.plan = dict(planned_run=dict(run_id='run-x'), artifacts_parent=str(root / 'runs'))
        self.root = str(root)

    def tearDown(self):
        self.tmp.cleanup()

    def run_main(self, usage, *, plan=None, containers=(), argv=None):
        (self.attempt / 'agent-output/transport/hosted-result.json').write_text(json.dumps(dict(usage=usage)))
        with mock.patch.object(reconcile_lost, 'load_plan', return_value=plan or self.plan), \
                mock.patch.object(reconcile_lost, 'owned_containers', return_value=list(containers)), \
                mock.patch.object(reconcile_lost, 'OpenRouterFetch') as fetch, \
                mock.patch.object(reconcile_lost, 'HostedLedger') as ledger:
            try:
                return reconcile_lost.main(argv or ['--interrupted', self.root])
            finally:
                fetch.assert_not_called()
                ledger.open.assert_not_called()

    def test_usage_on_wrong_arg_count(self):
        self.assertEqual(reconcile_lost.main(['--interrupted']), 2)

    def deadline_killed(self, termination='timed_out', quarantine=True):
        (self.attempt / 'journal/hosted-agent-observation.json').write_text(
            json.dumps(dict(run_id='run-x', returncode=None, termination=termination, reaped=False)))
        if quarantine:
            (self.attempt / 'journal/quarantine.json').write_text(json.dumps(dict(reason='launcher_incomplete')))

    def test_deadline_killed_mixed_attempt_reaches_the_usage_lag_gate(self):
        self.deadline_killed()
        with self.assertRaisesRegex(SystemExit, 'wait at least'):
            self.run_main([lost_call(generation_id='gen-1', status='ok', request_id='req-0'), lost_call()])

    def test_deadline_killed_refuses_run_id_mismatch_and_symlink(self):
        (self.attempt / 'journal/hosted-agent-observation.json').write_text(
            json.dumps(dict(run_id='run-other', returncode=None, termination='timed_out', reaped=False)))
        (self.attempt / 'journal/quarantine.json').write_text(json.dumps(dict(reason='launcher_incomplete')))
        with self.assertRaisesRegex(SystemExit, 'not a deadline-killed agent'):
            self.run_main([lost_call()])
        obs = self.attempt / 'journal/hosted-agent-observation.json'
        obs.unlink(); obs.symlink_to(self.attempt / 'journal/quarantine.json')
        with self.assertRaisesRegex(SystemExit, 'without launcher quarantine'):
            self.run_main([lost_call()])

    def test_deadline_killed_refuses_when_settlement_evidence_exists(self):
        self.deadline_killed()
        (self.attempt / 'journal/hosted-incomplete.json').write_text('{}')
        with self.assertRaisesRegex(SystemExit, 'settlement evidence exists'):
            self.run_main([lost_call()])

    def test_deadline_killed_needs_quarantine(self):
        self.deadline_killed(quarantine=False)
        with self.assertRaisesRegex(SystemExit, 'without launcher quarantine'):
            self.run_main([lost_call()])

    def test_recorded_clean_exit_is_refused(self):
        self.deadline_killed(termination='exited')
        with self.assertRaisesRegex(SystemExit, 'not a deadline-killed agent'):
            self.run_main([lost_call()])

    def test_remaining_container_refused_for_deadline_kill(self):
        self.deadline_killed()
        with self.assertRaisesRegex(SystemExit, 'container still exists'):
            self.run_main([lost_call()], containers=['abc'])

    def test_refuses_remaining_container(self):
        with self.assertRaisesRegex(SystemExit, 'container still exists'):
            self.run_main([lost_call()], containers=['abc'])

    def test_refuses_recorded_agent_exit_without_quarantine(self):
        (self.attempt / 'journal/hosted-agent-observation.json').write_text('{}')
        with self.assertRaisesRegex(SystemExit, 'without launcher quarantine'):
            self.run_main([lost_call()])

    def test_refuses_plan_without_planned_run(self):
        with self.assertRaisesRegex(SystemExit, 'no planned run'):
            self.run_main([lost_call()], plan=dict(artifacts_parent='x'))

    def test_waits_for_provider_usage_lag(self):
        with self.assertRaisesRegex(SystemExit, 'wait at least'):
            self.run_main([lost_call()])


if __name__ == '__main__':
    unittest.main()
