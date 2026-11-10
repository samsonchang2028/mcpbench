"""Collector boundary regressions, using public synthetic event data only."""
import unittest

from contracts.validate import ContractError, canonical_bytes
from eval.runner.artifacts import wire_bytes
from eval.runner.metrics import aggregate_attempt, attempt_details
from eval.runner import test_lifecycle as harness


class MetricsTests(unittest.TestCase):
    def test_evaluator_publishes_precision_from_private_gold_and_selection(self):
        h = harness.LifecycleTests(methodName='runTest')
        h.setUp()
        self.addCleanup(h.doCleanups)
        backend = harness.ScriptedBackend('baseline-invoice')
        original = h.invoice_trace

        def selection_trace(b):
            rows = original(b)
            for row in rows:
                row['source'] = 'mcp'
            event = {key: rows[0][key] for key in ('schema_version', 'run_id', 'attempt_id', 'timestamp')}
            exposed = b.task['permitted_tools']
            event.update(source='agent', sequence=1, event_id='selection', elapsed_ms=0,
                event_type='retrieval.completed', phase='retrieval', status='ok',
                data=dict(exposed_tool_ids=exposed, authorized_tool_ids=exposed,
                          catalog_hash='a'*64, query_hash='b'*64, schema_hash='c'*64, duration_ms=0))
            return [event, *rows]

        h.invoice_trace = selection_trace
        prepared = h.prepare(backend)
        self.assertEqual(prepared['action'], 'execute_agent', prepared)
        graded = h.grade(backend, prepared)
        h.finish(backend, graded)
        result = h.files.load('evidence/evaluation.json', 'EvaluationResult')
        self.assertEqual(result['metrics']['retrieval_precision'], 4/10)
        self.assertEqual(result['metrics']['required_tool_recall'], 1)
        request = h.files.load('agent/request.json', 'AgentRequest')
        self.assertNotIn('relevant_tool_ids', request)
        self.assertEqual(h.files.load('evidence/metrics-details.json')['execution']['retrieval_ms'], 0)

    def test_wire_fraction_finite_and_integer_bytes_preserved(self):
        original = {'schema_version': 1, 'total_cents': 25000, 'text': 'synthetic'}
        self.assertEqual(wire_bytes(original), canonical_bytes(original))
        self.assertEqual(wire_bytes({'fraction': 0.5}), b'{"fraction":0.5}')
        for value in (float('nan'), float('inf'), -float('inf')):
            with self.assertRaises(ValueError):
                wire_bytes({'metric': value})
        with self.assertRaises(ContractError):
            canonical_bytes({'total_cents': 0.5})

    def test_interrupted_model_preserves_complete_usage_and_missing_remainder(self):
        template = harness.LifecycleTests.invoice_trace(None, harness.ScriptedBackend())[0]
        common = {key: template[key] for key in ('schema_version', 'run_id', 'attempt_id', 'timestamp')}
        start = dict(common, event_id='start', sequence=1, source='agent', phase='agent',
                     status='ok', elapsed_ms=0, event_type='model.started', call_id='model-one',
                     data=dict(model_digest='a'*64, prompt_hash='b'*64))
        end = dict(start, event_id='end', sequence=2, elapsed_ms=10, event_type='model.completed',
                   data={**start['data'], 'duration_ms': 10, 'prompt_tokens': 7, 'output_tokens': 2,
                         'counts_unavailable_reason': None})
        next_start = dict(start, event_id='start-two', sequence=3, elapsed_ms=11, call_id='model-two')
        interrupted = dict(common, event_id='interrupted', sequence=1, source='launcher',
            phase='operations', status='interrupted', elapsed_ms=50000, event_type='operation.interrupted',
            data=dict(operation_source='agent', operation_kind='model', operation_call_id='model-two', reason='deadline'))
        streams = {'agent': [start, end, next_start, interrupted]}
        metrics = aggregate_attempt(streams, task_latency_ms=100, lifecycle_latency_ms=None, post_agent_ms=20)
        self.assertEqual(metrics['known_prompt_tokens'], 7)
        self.assertEqual(metrics['missing_token_components'], 2)
        self.assertIsNone(metrics['prompt_tokens'])
        details = attempt_details(streams)
        self.assertIsNone(details['execution']['inference_ms'])
        self.assertEqual(details['execution']['availability']['inference_ms'], 'interrupted')

    def test_missing_instrumentation_is_not_zero_duration(self):
        rows = harness.LifecycleTests.invoice_trace(None, harness.ScriptedBackend())
        details = attempt_details({'agent': rows})
        self.assertIsNone(details['execution']['db_ms'])
        self.assertEqual(details['execution']['availability']['db_ms'], 'not_instrumented')


if __name__ == '__main__':
    unittest.main()
