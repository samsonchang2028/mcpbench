"""Independent immutable-artifact join and known-value accounting fixtures."""
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest

from contracts.validate import canonical_bytes, load_file, validate_event_stream
from eval.runner.artifacts import Artifacts
from eval.runner.hosted import collect_hosted_bundle, hosted_metrics, join_core, join_evaluation, settlement_snapshot


def example(name, namespace='v1'):
    return load_file(Path('contracts')/namespace/(name+'.example.json'))


def core_stream(bundle):
    completed = example('event', 'v2')
    completed.update(stream_id=bundle['calls'][0]['agent_stream_id'], sequence=2,
                     event_id='independent-tool-completed', elapsed_ms=1200)
    completed['data']['duration_ms'] = 5
    started = deepcopy(completed)
    started.update(sequence=1,event_id='independent-tool-started',event_type='tool.started',elapsed_ms=1195)
    started['data'] = dict(tool_id=completed['data']['tool_id'],
                           arguments=example('verification-request')['original_arguments'], retry_index=0)
    finished = deepcopy(completed)
    finished.update(sequence=3,event_id='independent-finished',event_type='agent.finished',phase='agent',elapsed_ms=1201)
    finished.pop('call_id', None)
    finished['data'] = dict(result=deepcopy(bundle['result']['agent_result']))
    result = [started, completed, finished]
    validate_event_stream(result)
    return {'agent': result}


class CollectionIndependent(unittest.TestCase):
    def setUp(self):
        self.bundle = example('bundle', 'hosted/v1')
        self.streams = core_stream(self.bundle)
        self.temp = tempfile.TemporaryDirectory(prefix='mcpbench-fictional-artifacts-')
        self.addCleanup(self.temp.cleanup)
        self.output = Artifacts(self.temp.name)

    def write_artifacts(self):
        for name, value in [('result.json', self.bundle['result']['agent_result']),
                            ('hosted-result.json', self.bundle['result'])]:
            path = self.output.root/name
            path.write_bytes(canonical_bytes(value))
            path.chmod(0o600)
        for name, rows in [('hosted-calls.jsonl',self.bundle['calls']),
                           ('hosted-events.jsonl',self.bundle['trace']['records'])]:
            path = self.output.root/name
            path.write_bytes(b''.join(canonical_bytes(row)+b'\n' for row in rows))
            path.chmod(0o600)

    def collect(self):
        return collect_hosted_bundle(self.output,invocation=self.bundle['invocation'],
                launch=self.bundle['launch'],ledger_before=self.bundle['ledger_before'],
                ledger_reserved=self.bundle['ledger_reserved'],core_streams=self.streams)

    def test_exact_artifact_bundle_and_metrics_count_once(self):
        self.write_artifacts()
        self.assertEqual(self.collect(),self.bundle)
        metrics = hosted_metrics(self.bundle)
        self.assertEqual(metrics['model_calls'],1)
        self.assertEqual(metrics['retries'],0)
        self.assertEqual(metrics['prompt_tokens'],100)
        self.assertEqual(metrics['completion_tokens'],10)
        self.assertEqual(metrics['total_tokens'],110)
        self.assertEqual(metrics['cost_nano_usd'],220)
        self.assertEqual(metrics['known_cost_nano_usd'],220)
        self.assertEqual(metrics['request_wall_ms'],9)
        self.assertEqual(metrics['cost_usd_scope'],'presentation_only')
        for forbidden in ('cloud_energy_joules','provider_ttft_ms','decoding_tokens_per_second'):
            self.assertNotIn(forbidden, metrics)

    def test_missing_agent_result_is_never_fabricated(self):
        self.write_artifacts()
        (self.output.root/'result.json').unlink()
        with self.assertRaises((ValueError,FileNotFoundError)):
            self.collect()
        self.assertFalse((self.output.root/'result.json').exists())

    def test_embedded_result_must_equal_exact_legacy_result(self):
        self.write_artifacts()
        legacy = deepcopy(self.bundle['result']['agent_result'])
        legacy['final_answer']['text'] = 'fictional different final answer'
        (self.output.root/'result.json').write_bytes(canonical_bytes(legacy))
        with self.assertRaises(ValueError):
            self.collect()

    def test_each_hosted_artifact_is_required_and_partial_jsonl_is_rejected(self):
        self.write_artifacts()
        for name in ('hosted-result.json','hosted-calls.jsonl','hosted-events.jsonl'):
            path = self.output.root/name
            original = path.read_bytes()
            with self.subTest(missing=name):
                path.unlink()
                with self.assertRaises((ValueError,FileNotFoundError)):
                    self.collect()
                path.write_bytes(original)
                path.chmod(0o600)
        path = self.output.root/'hosted-events.jsonl'
        path.write_bytes(path.read_bytes().rstrip(b'\n'))
        with self.assertRaises(ValueError):
            self.collect()

    def test_duplicate_core_stream_and_hosted_uuid_reuse_are_rejected(self):
        for mutation in ('duplicate', 'reused-uuid', 'wrong-agent-link', 'wrong-scope'):
            with self.subTest(mutation=mutation):
                streams = deepcopy(self.streams)
                if mutation == 'duplicate':
                    streams['copied-input'] = deepcopy(streams['agent'])
                elif mutation == 'reused-uuid':
                    for row in streams['agent']:
                        row['stream_id'] = self.bundle['calls'][0]['stream_id']
                elif mutation == 'wrong-agent-link':
                    for row in streams['agent']:
                        row['stream_id'] = '11111111-1111-4111-8111-111111111111'
                else:
                    for row in streams['agent']:
                        row['attempt_id'] = 'attempt-fictional-other'
                        if row['event_type']=='agent.finished':
                            row['data']['result']['attempt_id'] = row['attempt_id']
                with self.assertRaises(ValueError):
                    join_core(self.bundle,streams)

    def test_hosted_eligibility_does_not_override_failed_database_outcome(self):
        evaluation = example('evaluation-result')
        evaluation.update(task_success=False,db_oracle_pass=False,answer_pass=False,overall_status='failed')
        before = deepcopy(evaluation)
        # BUG-063: settlement is enforced by the export, not baked into the evaluation;
        # the unverified cost basis is still labelled.
        unverified, _ = join_evaluation(deepcopy(evaluation),self.bundle,self.streams)
        self.assertTrue(unverified['comparison_valid'])
        self.assertTrue(unverified['metrics']['cost_basis'].startswith('agent-reported unverified'))
        result, metrics = join_evaluation(evaluation,self.bundle,self.streams,settlement_verified=True)
        self.assertTrue(result['comparison_valid'])
        self.assertFalse(result['task_success'])
        self.assertFalse(result['db_oracle_pass'])
        self.assertFalse(result['answer_pass'])
        self.assertEqual(result['overall_status'],'failed')
        self.assertEqual(evaluation,before,'join must preserve immutable source evidence')
        self.assertEqual(metrics['cost_nano_usd'],220)

    def test_missing_hosted_evidence_cannot_erase_successful_database_outcome(self):
        evaluation = example('evaluation-result')
        result, metrics = join_evaluation(evaluation,{},self.streams)
        self.assertFalse(result['comparison_valid'])
        self.assertFalse(result['artifact_complete'])
        self.assertTrue(result['task_success'])
        self.assertTrue(result['db_oracle_pass'])
        self.assertTrue(result['answer_pass'])
        self.assertIsNone(metrics)

    def test_crash_and_unknown_cost_hold_entire_remaining_grant(self):
        for mutation in ('incomplete-trace','unknown-cost'):
            with self.subTest(mutation=mutation):
                result = deepcopy(self.bundle['result'])
                if mutation == 'incomplete-trace':
                    result['trace_complete'] = False
                    expected_known = 220
                else:
                    result['usage'][0]['cost_nano_usd'] = None
                    expected_known = 0
                after = settlement_snapshot(self.bundle['ledger_reserved'],self.bundle['calls'],result)
                grant = after['grants'][-1]
                self.assertEqual(grant['state'],'unknown')
                self.assertEqual(grant['settled_nano_usd'],expected_known)
                self.assertEqual(grant['outstanding_nano_usd'],grant['granted_nano_usd']-expected_known)
                self.assertGreater(grant['outstanding_nano_usd'],self.bundle['calls'][0]['reserved_nano_usd'])
