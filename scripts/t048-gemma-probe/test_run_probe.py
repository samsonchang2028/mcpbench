"""Offline tests for the T048 Gemma probe runner. Never freezes, runs or spends.

No network, Docker, ledger or key access: module paths are redirected to a
temporary directory before any function that writes is called.
"""
import collections
import dataclasses
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT))
import run_probe  # noqa: E402
import hosted_runner  # noqa: E402
from contracts.hosted_validate import PROFILES  # noqa: E402
from contracts.validate import load_bytes  # noqa: E402
from launcher import hosted_evidence as he  # noqa: E402

P2 = PROFILES['p2-gemma-4-31b-262k']


class PlanTest(unittest.TestCase):
    def test_design_is_36_development_attempts(self):
        attempts = run_probe.planned_attempts()
        self.assertEqual(len(attempts), 36)
        self.assertEqual(collections.Counter((a['strategy'], a['catalog_size'], a['task_id']) for a in attempts),
                         collections.Counter({(s, n, t): 1 for s in run_probe.STRATEGIES for n in (10, 100, 1000)
                                              for t in run_probe.TASKS}))
        self.assertEqual(set(run_probe.STRATEGIES), {'full_context', 'semantic_top_k', 'hybrid', 'hierarchical'})
        for task in run_probe.TASKS:
            self.assertEqual(json.loads((ROOT / f'eval/fixtures/v1/tasks/{task}.json').read_text())['split'], 'development')
        self.assertEqual([a['order_index'] for a in attempts], list(range(1, 37)))
        self.assertEqual(len({a['run_id'] for a in attempts}), 36)
        for a in attempts:
            self.assertRegex(a['run_id'], r'^run-t048-gemma-\d{3}$')
            ranked = a['strategy'] != 'full_context'
            self.assertEqual(a['selection']['k'], 5 if ranked else None)
            self.assertIs(a['selection']['reported'], False)
            self.assertEqual(a['selection']['index_file'] is None, not ranked)
        self.assertEqual(attempts, run_probe.planned_attempts())  # seeded, deterministic

    def test_p2_budgets_and_profile(self):
        b = run_probe.BASE
        self.assertEqual((b.model_id, b.provider_slug), (P2['model_id'], P2['provider_slug']))
        self.assertEqual((b.budgets['context_tokens'], b.budgets['completion_tokens'], b.budgets['reasoning_effort'], b.budgets['temperature']),
                         (262144, 4096, 'low', 0))
        # T033 budgets except the P2 per-call model timeout (300 s, T033 120 s).
        self.assertEqual(b.budgets['model_timeout_ms'], 300000)
        t033 = dict(model_requests=8, tool_calls=12, transient_retries=1, task_timeout_ms=300000)
        self.assertEqual({k: b.budgets[k] for k in t033}, t033)
        self.assertEqual(run_probe.MANIFEST, ROOT / 'docs/benchmark/pilot/t048-gemma-probe-v1.json')
        self.assertEqual(run_probe.RUNS, ROOT / 'artifacts/private/t048-runs/attempts')
        self.assertEqual(run_probe.SUMMARY, ROOT / 'artifacts/exports/t048-gemma-probe-v1')
        self.assertEqual(run_probe.REPETITIONS, 1)
        self.assertNotEqual(run_probe.SEED, 20261123)  # not the T033 seed

    def test_manifest_document(self):
        doc = run_probe.manifest_document('2026-11-25T00:00:00Z')
        self.assertEqual((doc['pilot_id'], doc['model_id'], doc['provider_slug'], doc['held_out'], doc['attempt_count'], doc['k']),
                         ('t048-gemma-probe-v1', 'google/gemma-4-31b-it', 'deepinfra/fp8', False, 36, 5))


class OfflineWritesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def test_live_plan_passes_host_profile_check(self):
        """The plan write_plan would hand the launcher passes load_plan as P2."""
        os.chmod(self.dir, 0o700)
        ledger = self.dir / 'ledger'
        cfg = dataclasses.replace(run_probe.BASE, task_id='baseline-invoice', artifacts_parent=self.dir / 'attempts',
                                  planned_run=dict(run_id='run-t048-gemma-001', attempt_id='attempt-t048-gemma-001'))
        with mock.patch.object(hosted_runner, 'SHARED_LEDGER', ledger):
            path = hosted_runner.write_plan(cfg, {}, self.dir / 'run')
        plan = he.load_plan(path)
        self.assertEqual(he.plan_profile(plan), P2)
        self.assertEqual(he.endpoint_pin_path(plan['ledger_root'], plan['model_id'], plan['provider_slug']).parent, ledger)
        self.assertNotEqual(he.endpoint_pin_path(plan['ledger_root'], plan['model_id'], plan['provider_slug']).name, 'endpoint-pin.json')

    def test_default_runner_config_is_p1(self):
        os.chmod(self.dir, 0o700)
        cfg = hosted_runner.HostedRunConfig(out_dir=self.dir, image_tag='paid-live', task_id='baseline-invoice', admit_scope='x',
                                            private_dir_prefix='x', artifacts_parent=self.dir / 'attempts',
                                            budgets=dict(context_tokens=8192, completion_tokens=1024, reasoning_effort='low', temperature=0,
                                                         model_requests=8, tool_calls=12, transient_retries=1, model_timeout_ms=120000,
                                                         task_timeout_ms=300000))
        with mock.patch.object(hosted_runner, 'SHARED_LEDGER', self.dir / 'ledger'):
            plan = he.load_plan(hosted_runner.write_plan(cfg, {}, self.dir / 'run'))
        self.assertEqual((plan['model_id'], plan['provider_slug']), ('openai/gpt-oss-20b', 'amazon-bedrock/eu-west-1'))

    def test_freeze_refuses_overwrite_and_summary_reads_artifacts(self):
        manifest, runs, out = self.dir / 'm.json', self.dir / 'runs', self.dir / 'summary'
        with mock.patch.multiple(run_probe, MANIFEST=manifest, RUNS=runs, SUMMARY=out), mock.patch('builtins.print'):
            run_probe.freeze()
            doc = load_bytes(manifest.read_bytes())
            self.assertEqual(doc['attempt_count'], 36)
            with self.assertRaises(SystemExit):
                run_probe.freeze()
            first = doc['attempts'][0]
            transport = runs / first['run_id'] / 'agent-output/transport'
            transport.mkdir(parents=True)
            (transport / 'result.json').write_text(json.dumps(dict(status='completed', counts=dict(model_calls=1, tool_calls=2))))
            (transport / 'hosted-result.json').write_text(json.dumps(dict(usage=[dict(prompt_tokens=200000, completion_tokens=300,
                                                                                       cost_nano_usd=1, identity_missing_reason=None)])))
            run_probe.summary()
        rows = json.loads((out / 'probe.json').read_text())['rows']
        self.assertEqual(len(rows), 36)
        self.assertEqual((rows[0]['record'], rows[0]['max_prompt_tokens'], rows[0]['prompt_tokens']), ('complete', 200000, 200000))
        self.assertTrue(all(r['record'] == 'missing' for r in rows[1:]))
        self.assertTrue((out / 'probe.csv').exists())

    def test_run_refuses_manifest_without_p2_profile(self):
        manifest = self.dir / 'm.json'
        with mock.patch.multiple(run_probe, MANIFEST=manifest, RUNS=self.dir / 'runs'), mock.patch('builtins.print'):
            run_probe.freeze()
            doc = json.loads(manifest.read_text())
            doc['model_id'] = 'openai/gpt-oss-20b'
            manifest.write_text(json.dumps(doc))
            with mock.patch.object(run_probe, 'run', side_effect=AssertionError('must not run')), \
                    mock.patch.object(run_probe, 'ledger_blocked', side_effect=AssertionError('must not open the ledger')), \
                    self.assertRaises(SystemExit):
                run_probe.run_all()


class ManifestGateTest(unittest.TestCase):
    """P2-3: run_all re-checks tasks, splits, derivation and commit state before any attempt."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.manifest = self.dir / 'm.json'
        with mock.patch.object(run_probe, 'MANIFEST', self.manifest), mock.patch('builtins.print'):
            run_probe.freeze()

    def run_all(self, *, committed=True):
        calls = []
        with mock.patch.multiple(run_probe, MANIFEST=self.manifest, RUNS=self.dir / 'runs'), \
                mock.patch.object(run_probe, 'manifest_committed', return_value=committed), \
                mock.patch.object(run_probe, 'ledger_blocked', return_value=False), \
                mock.patch.object(run_probe, 'run', side_effect=lambda cfg: calls.append(cfg) or 0), \
                mock.patch('builtins.print'):
            code = run_probe.run_all()
        return code, calls

    def edit(self, change):
        doc = json.loads(self.manifest.read_text())
        change(doc)
        self.manifest.write_text(json.dumps(doc))

    def test_committed_derivable_manifest_runs_all_36(self):
        code, calls = self.run_all()
        self.assertEqual((code, len(calls)), (0, 36))
        self.assertTrue(all(c.model_id == 'google/gemma-4-31b-it' and c.budgets['model_timeout_ms'] == 300000 for c in calls))

    def test_refusals_happen_before_any_attempt(self):
        def foreign_task(doc):
            doc['attempts'][5]['task_id'] = 'draft-workshop-invoice'  # a held-out task id
        def foreign_task_list(doc):
            doc['tasks'].append('smoke-invoice')
        def reordered(doc):
            doc['attempts'][0], doc['attempts'][1] = doc['attempts'][1], doc['attempts'][0]
        def budget(doc):
            doc['budgets']['model_timeout_ms'] = 120000
        for name, change in dict(foreign_task=foreign_task, foreign_task_list=foreign_task_list,
                                 reordered=reordered, budget=budget).items():
            with self.subTest(name):
                self.setUp()
                self.edit(change)
                with self.assertRaises(SystemExit):
                    self.run_all()
        self.setUp()
        with self.assertRaisesRegex(SystemExit, 'not committed'):
            self.run_all(committed=False)

    def test_split_is_rechecked_from_fixtures(self):
        root = self.dir / 'root'
        (root / 'eval/fixtures/v1/tasks').mkdir(parents=True)
        for task in run_probe.TASKS:
            split = 'held_out' if task == 'baseline-time' else 'development'
            (root / f'eval/fixtures/v1/tasks/{task}.json').write_text(json.dumps(dict(split=split)))
        with mock.patch.object(run_probe, 'ROOT', root), self.assertRaisesRegex(SystemExit, 'not a development task'):
            self.run_all()

    def test_manifest_committed_uses_git_tracked_and_clean(self):
        results = iter([mock.Mock(returncode=0), mock.Mock(returncode=1)])
        with mock.patch.object(run_probe.subprocess, 'run', side_effect=lambda *a, **k: next(results)) as run:
            self.assertFalse(run_probe.manifest_committed(run_probe.MANIFEST))
        argv = [call.args[0] for call in run.call_args_list]
        self.assertEqual(argv[0][:3], ['git', 'ls-files', '--error-unmatch'])
        self.assertEqual(argv[1][:4], ['git', 'diff', '--quiet', 'HEAD'])


if __name__ == '__main__':
    unittest.main()


class ReconcileChainTest(unittest.TestCase):
    def test_interrupted_modes_are_tried_last(self):
        seen = []

        def fake_run(cmd, **kw):
            seen.append(tuple(Path(c).name if i == 1 else c for i, c in enumerate(cmd[1:-1], 1)))
            return mock.Mock(returncode=0 if '--interrupted' in cmd and 'reconcile_lost.py' in cmd[1] else 1)

        with mock.patch.object(run_probe, 'run_root_of', return_value=Path('/x')), \
                mock.patch.object(run_probe.subprocess, 'run', side_effect=fake_run), \
                mock.patch.object(run_probe, 'ledger_blocked', return_value=False):
            self.assertTrue(run_probe.reconcile('run-x', wait_s=5, every_s=0))
        self.assertEqual(seen, [('reconcile_attempt.py',), ('reconcile_lost.py',), ('reconcile_unstarted.py',),
                                ('reconcile_lost.py', '--interrupted')])
