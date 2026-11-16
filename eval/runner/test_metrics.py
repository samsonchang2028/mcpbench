"""Collector boundary regressions, using public synthetic event data only."""
import unittest
from copy import deepcopy
from uuid import uuid4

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

    def model_stream(self, *, stream_id=None, duration=10):
        template = harness.LifecycleTests.invoice_trace(None, harness.ScriptedBackend())[0]
        common = {key: template[key] for key in ('run_id', 'attempt_id', 'timestamp')}
        start = dict(common, schema_version=2, stream_id=stream_id or str(uuid4()),
                     event_id='start', sequence=1, source='agent', phase='agent',
                     status='ok', elapsed_ms=0, event_type='model.started', call_id='model-one',
                     data=dict(model_digest='a'*64, prompt_hash='b'*64))
        end = dict(start, event_id='end', sequence=2, elapsed_ms=duration,
                   event_type='model.completed', data={**start['data'], 'duration_ms': duration,
                   'prompt_tokens': 11, 'output_tokens': 3, 'counts_unavailable_reason': None})
        return [start, end]

    def metrics(self, streams):
        return aggregate_attempt(streams, task_latency_ms=100,
                                 lifecycle_latency_ms=None, post_agent_ms=20)

    def test_uuid_copies_and_conflicting_events_fail_before_attribution(self):
        rows = self.model_stream()
        with self.assertRaises(ContractError):
            self.metrics({'first': rows, 'copy': deepcopy(rows)})
        changed = deepcopy(rows)
        changed[-1]['data']['prompt_tokens'] = 500
        with self.assertRaises(ContractError):
            self.metrics({'first': rows, 'conflict': changed})
        conflict = deepcopy(rows)
        conflict[-1]['event_id'] = conflict[0]['event_id']
        with self.assertRaises(ContractError):
            self.metrics({'bad': conflict})
        with self.assertRaises(ContractError):
            self.metrics({'bad': [*rows, deepcopy(rows[-1])]})

    def test_invocations_reuse_call_labels_but_preserve_clocks(self):
        first, second = self.model_stream(duration=10), self.model_stream(duration=25)
        self.assertEqual(self.metrics({'agent': first, 'restart': second})['prompt_tokens'], 22)
        details = attempt_details({'combined': first + second})
        self.assertEqual(details['execution']['model_calls'], 2)
        self.assertEqual(details['execution']['inference_ms'], 35)
        # A real retry is a fresh operation in the same invocation.
        retry = deepcopy(first)
        for event in retry:
            event['sequence'] += 2
            event['event_id'] += '-retry'
            event['call_id'] += '-retry'
            event['elapsed_ms'] += 12
        self.assertEqual(self.metrics({'agent': first + retry})['prompt_tokens'], 22)

    def test_historical_copy_rejected_without_rewriting(self):
        rows = self.model_stream()
        for event in rows:
            event['schema_version'] = 1
            event.pop('stream_id')
        retained = deepcopy(rows)
        self.assertEqual(self.metrics({'old': rows})['prompt_tokens'], 11)
        with self.assertRaises(ContractError):
            self.metrics({'old': rows, 'copy': deepcopy(rows)})
        self.assertEqual(rows, retained)

    def test_interruption_targets_invocation_not_reused_call(self):
        from contracts.validate import validate_event_stream
        first, second = self.model_stream(), self.model_stream()
        marker = dict(first[0], stream_id=str(uuid4()), source='launcher',
                      event_id='interrupt', event_type='operation.interrupted',
                      phase='operations', status='interrupted', elapsed_ms=700,
                      data=dict(operation_source='agent', operation_stream_id=first[0]['stream_id'],
                                operation_kind='model', operation_call_id='model-one', reason='deadline'))
        validate_event_stream([first[0], *second, marker])
        verification = deepcopy(first[0])
        verification.update(phase='verification', event_type='tool.started',
                            data=dict(tool_id='billing_create_draft_invoice', retry_index=0,
                                      arguments=harness.example('verification-request')['original_arguments']))
        tool_marker = deepcopy(marker)
        tool_marker['data']['operation_kind'] = 'tool'
        details = attempt_details({'combined': [verification, *second, tool_marker]})
        self.assertEqual(details['verification']['availability']['tool_client_ms'], 'interrupted')
        self.assertEqual(details['execution']['inference_ms'], 10)
        wrong = deepcopy(marker)
        wrong['data']['operation_stream_id'] = second[0]['stream_id']
        with self.assertRaises(ContractError):
            validate_event_stream([first[0], *second, wrong])

    def test_missing_instrumentation_is_not_zero_duration(self):
        rows = harness.LifecycleTests.invoice_trace(None, harness.ScriptedBackend())
        details = attempt_details({'agent': rows})
        self.assertIsNone(details['execution']['db_ms'])
        self.assertEqual(details['execution']['availability']['db_ms'], 'not_instrumented')


if __name__ == '__main__':
    unittest.main()
