"""Synthetic public evidence only: no DB, process launch, model, or network."""
import unittest
from unittest.mock import patch

from contracts.validate import ContractError, canonical_bytes, validate, validate_event_stream
from eval.runner import test_lifecycle as harness

HASH = "a" * 64


def model_pair(template, index, prompt, output, *, failed=False, start=1000, duration=17):
    common = dict(schema_version=1, run_id=template['run_id'], attempt_id=template['attempt_id'],
                  source='agent', timestamp=template['timestamp'], phase='agent',
                  call_id=f'model-{index}', parent_call_id=None)
    identity = dict(model_digest=HASH, prompt_hash=HASH)
    begin = dict(common, event_id=f'model-start-{index}', sequence=2*index-1,
                 event_type='model.started', status='ok', elapsed_ms=start, data=identity)
    data = dict(duration_ms=duration, prompt_tokens=prompt, output_tokens=output,
                counts_unavailable_reason='missing_response' if prompt is None or output is None else None)
    if failed:
        data['failure'] = dict(stage='agent', code='protocol_error', call_id=common['call_id'],
                               reason='Synthetic transient failure', attribution='observed', disposition='recovered')
    else:
        data.update(identity)
    end = dict(common, event_id=f'model-end-{index}', sequence=2*index,
               event_type='model.failed' if failed else 'model.completed',
               status='error' if failed else 'ok', elapsed_ms=start+duration, data=data)
    for event in (begin, end):
        validate('Event', event)
    return [begin, end]


class LifecycleMetricAcceptance(unittest.TestCase):
    """Drive actual evaluator publication using the existing in-memory backend."""
    def setUp(self):
        self.harness = harness.LifecycleTests(methodName='runTest')
        self.harness.setUp()
        self.addCleanup(self.harness.doCleanups)

    def run_attempt(self, token_pairs=(), *, truncate=False, bad_answer=False):
        h = self.harness
        backend = harness.ScriptedBackend()
        original_trace = h.invoice_trace

        def synthetic_trace(b):
            tool_events = original_trace(b)
            models = []
            for index, (prompt, output) in enumerate(token_pairs, 1):
                models.extend(model_pair(tool_events[0], index, prompt, output,
                                         failed=index < len(token_pairs), start=1000+index*100))
            # MCP is a distinct producer with an unrelated clock origin.
            for index, event in enumerate(tool_events, 1):
                event.update(source='mcp', sequence=index, elapsed_ms=index-1)
            events = models + tool_events
            validate_event_stream(events)
            return events[:-1] if truncate else events

        h.invoice_trace = synthetic_trace
        prepared = h.prepare(backend)
        original_example = harness.example

        def consistent_example(name):
            value = original_example(name)
            if name == 'agent-result':
                value['counts'].update(model_calls=len(token_pairs),
                                       retries=max(0, len(token_pairs)-1))
            return value

        with patch.object(harness, 'example', side_effect=consistent_example):
            graded = h.grade(backend, prepared, bad_answer=bad_answer)
        h.finish(backend, graded)
        return h.files.load('evidence/evaluation.json', 'EvaluationResult')

    def test_known_model_counts_include_recovered_failed_call_and_retry(self):
        result = self.run_attempt([(11, 3), (19, 5)])
        self.assertTrue(result['artifact_complete'])
        self.assertEqual(result['metrics']['known_prompt_tokens'], 30)
        self.assertEqual(result['metrics']['known_output_tokens'], 8)
        self.assertEqual(result['metrics']['prompt_tokens'], 30)
        self.assertEqual(result['metrics']['output_tokens'], 8)
        self.assertEqual(result['metrics']['missing_token_components'], 0)
        self.assertTrue(any(f['code'] == 'protocol_error' and f['disposition'] == 'recovered'
                            for f in result['failures']))

    def test_partial_counts_keep_known_subtotal_and_one_missing_component(self):
        metrics = self.run_attempt([(11, 3), (19, None)])['metrics']
        self.assertEqual(metrics['known_prompt_tokens'], 30)
        self.assertEqual(metrics['known_output_tokens'], 3)
        self.assertEqual(metrics['missing_token_components'], 1)
        self.assertIsNone(metrics['prompt_tokens'])
        self.assertIsNone(metrics['output_tokens'])

    def test_two_unavailable_calls_count_four_missing_components(self):
        metrics = self.run_attempt([(None, None), (None, None)])['metrics']
        self.assertEqual(metrics['missing_token_components'], 4)
        self.assertEqual(metrics['known_prompt_tokens'], 0)
        self.assertEqual(metrics['known_output_tokens'], 0)
        self.assertIsNone(metrics['prompt_tokens'])
        self.assertIsNone(metrics['output_tokens'])

    def test_reported_zero_is_measured_zero(self):
        metrics = self.run_attempt([(0, 0)])['metrics']
        self.assertEqual(metrics['prompt_tokens'], 0)
        self.assertEqual(metrics['output_tokens'], 0)
        self.assertEqual(metrics['missing_token_components'], 0)

    def test_unknown_compute_energy_and_cost_remain_null(self):
        metrics = self.run_attempt([(13, 2)])['metrics']
        for key in ('cpu_ms', 'energy_joules', 'energy_basis', 'cost_usd', 'cost_basis'):
            self.assertIsNone(metrics[key], key)
        self.assertEqual(metrics['task_latency_ms'], 1000)
        self.assertEqual(metrics['post_agent_ms'], 1100)

    def test_missing_terminal_event_retains_attempt_and_marks_trace_loss(self):
        result = self.run_attempt([(13, 2)], truncate=True)
        self.assertFalse(result['artifact_complete'])
        self.assertFalse(result['comparison_valid'])
        self.assertEqual(result['overall_status'], 'failed')
        self.assertIn('artifact_incomplete', [f['code'] for f in result['failures']])

    def test_wrong_answer_retained_separately_from_comparison_validity(self):
        result = self.run_attempt([(13, 2)], bad_answer=True)
        self.assertFalse(result['task_success'])
        self.assertTrue(result['comparison_valid'])
        self.assertIn('answer_invalid', [f['code'] for f in result['failures']])

    def test_fractional_metrics_can_be_published_without_changing_hash_contract(self):
        result = self.run_attempt([(13, 2)])
        result['metrics']['retrieval_precision'] = 0.5
        validate('EvaluationResult', result)
        with self.assertRaises(ContractError):
            canonical_bytes({'total_cents': 1.5})
        ref = self.harness.files.write('evidence/fractional-evaluation.json', result,
                                       contract='EvaluationResult')
        self.assertEqual(self.harness.files.load(ref['path'])['metrics']['retrieval_precision'], 0.5)


if __name__ == '__main__':
    unittest.main()
