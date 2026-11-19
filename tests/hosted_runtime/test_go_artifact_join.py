"""Consume actual Go fake-transport output unchanged; never provider proof."""
from copy import deepcopy
import hashlib
import os
from pathlib import Path
import unittest

from contracts.validate import canonical_bytes, canonical_hash, load_file
from eval.runner.artifacts import Artifacts
from eval.runner.hosted import collect_hosted_bundle, hosted_metrics, join_evaluation, read_jsonl


@unittest.skipUnless(os.environ.get('MCPBENCH_T043_GO_SAMPLE'), 'explicit actual Go sample directory required')
class GoArtifactJoinIndependent(unittest.TestCase):
    def setUp(self):
        self.root = Path(os.environ['MCPBENCH_T043_GO_SAMPLE'])
        self.original = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                         for p in self.root.iterdir() if p.is_file()}
        self.files = Artifacts(self.root)
        self.invocation = load_file(self.root/'invocation.json')
        fixture = load_file('contracts/hosted/v1/bundle.example.json')
        self.before = fixture['ledger_before']
        self.reserved = deepcopy(fixture['ledger_reserved'])
        self.reserved['grants'][-1] = deepcopy(self.invocation['reserved_grant'])
        # Reconstruct trusted test-side metadata exactly as the Go sample helper
        # did. Recorded invocation/calls/events/results are never repaired.
        self.assertEqual(canonical_hash(self.reserved), self.invocation['reserved_ledger_hash'])
        self.assertEqual(canonical_hash(self.before), self.invocation['admission']['ledger_hash'])
        self.launch = deepcopy(fixture['launch'])
        self.launch.update({key: self.invocation['request'][key] for key in
                            ('run_id','attempt_id','config_hash','admission_hash','grant_id')})
        self.launch['invocation_hash'] = canonical_hash(self.invocation)
        next(m for m in self.launch['mounts'] if m['target']=='/run/mcpbench/request.json')['size_bytes'] = len(canonical_bytes(self.invocation))
        self.streams = {'agent': read_jsonl(self.files, 'events.jsonl', 'Event')}

    def tearDown(self):
        self.assertEqual({p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                          for p in self.root.iterdir() if p.is_file()}, self.original)

    def collect(self):
        return collect_hosted_bundle(self.files, invocation=self.invocation,
                    launch=self.launch, ledger_before=self.before,
                    ledger_reserved=self.reserved, core_streams=self.streams)

    def test_actual_go_artifacts_collect_and_exact_metrics(self):
        bundle = self.collect()
        self.assertEqual(bundle['result']['agent_result'], load_file(self.root/'result.json'))
        metrics = hosted_metrics(bundle)
        self.assertEqual(metrics['model_calls'], 4)
        self.assertEqual(metrics['cost_nano_usd'], 880)
        self.assertEqual(metrics['prompt_tokens'], 400)
        self.assertEqual(metrics['completion_tokens'], 40)
        self.assertEqual(metrics['total_tokens'], 440)
        self.assertEqual(metrics['retries'], 0)
        self.assertTrue(bundle['result']['comparison_valid'])
        self.assertEqual(bundle['ledger_after']['grants'][-1]['outstanding_nano_usd'], 0)
        self.assertFalse(any(e['event_type'].startswith('model.') for e in self.streams['agent']))

    def test_actual_go_eligibility_is_only_evaluator_conjunct(self):
        bundle = self.collect()
        for db_pass in (True, False):
            with self.subTest(db_pass=db_pass):
                evaluation = load_file('contracts/v1/evaluation-result.example.json')
                evaluation.update(db_oracle_pass=db_pass, answer_pass=db_pass,
                                  task_success=db_pass, overall_status='passed' if db_pass else 'failed')
                original = deepcopy(evaluation)
                result, metrics = join_evaluation(evaluation, bundle, self.streams)
                self.assertEqual(evaluation, original)
                self.assertTrue(result['comparison_valid'])
                self.assertEqual(result['db_oracle_pass'], db_pass)
                self.assertEqual(result['task_success'], db_pass)
                self.assertEqual(metrics['cost_nano_usd'], 880)
                evaluation['comparison_valid'] = False
                result, _ = join_evaluation(evaluation, bundle, self.streams)
                self.assertFalse(result['comparison_valid'])
