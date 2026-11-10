"""Independent known-value acceptance for the T021 aggregation API."""
from copy import deepcopy
from importlib import import_module
import unittest

from contracts.validate import ContractError, validate, validate_event_stream
from eval.runner import test_lifecycle as harness
try:
    from .test_metrics import model_pair
except ImportError:  # unittest discover -s tests/telemetry loads top-level modules.
    from test_metrics import model_pair


def stream_fixture(prompt=11, output=3):
    backend = harness.ScriptedBackend()
    tools = harness.LifecycleTests.invoice_trace(None, backend)
    for index, event in enumerate(tools, 1):
        event.update(source='mcp', sequence=index, elapsed_ms=90000+index)
    agent = model_pair(tools[0], 1, prompt, output, start=1000, duration=17)
    client = deepcopy(tools)
    for index, event in enumerate(client, 1):
        event.update(source='agent', sequence=2+index, elapsed_ms=1019+index,
                     event_id=f'client-{index}')
    agent.extend(client)
    verifier = deepcopy(tools)
    for event in verifier:
        event.update(source='agent', phase='verification', elapsed_ms=event['sequence']-1)
    # Verifier starts a new process, so its local IDs can equal the agent's IDs.
    for index, event in enumerate(verifier):
        event['event_id'] = agent[index]['event_id']
        event['call_id'] = agent[index]['call_id']
    for stream in (agent, tools, verifier):
        validate_event_stream(stream)
    return dict(agent=agent, mcp=tools, verifier=verifier)


def evaluation(attempt_id, *, success=True, cpu=10, cost=2, energy=3, valid=True):
    row = deepcopy(harness.example('read-evaluation-result'))
    row.update(attempt_id=attempt_id, task_success=success,
               db_oracle_pass=success, comparison_valid=valid,
               overall_status='passed' if success and valid else 'failed')
    row['original_assertions'][0]['pass'] = success
    if not valid:
        row['artifact_complete'] = False
    row['metrics'].update(cpu_ms=cpu, cost_usd=cost, cost_basis='synthetic declared rate' if cost is not None else None,
                          energy_joules=energy, energy_basis='metered' if energy is not None else None)
    validate('EvaluationResult', row)
    return row


class AttemptAggregationAcceptance(unittest.TestCase):
    def setUp(self):
        self.api = import_module('eval.runner.metrics')

    def aggregate(self, streams, **kwargs):
        return self.api.aggregate_attempt(streams, task_latency_ms=250,
                    lifecycle_latency_ms=400, post_agent_ms=100, **kwargs)

    def test_source_clocks_and_overlapping_layers_do_not_inflate_task_duration(self):
        streams = stream_fixture()
        before = deepcopy(streams)
        result = self.aggregate(streams)
        validate('Metrics', result)
        self.assertEqual(result['task_latency_ms'], 250)
        self.assertEqual(result['lifecycle_latency_ms'], 400)
        self.assertEqual(result['post_agent_ms'], 100)
        self.assertEqual(result['prompt_tokens'], 11)
        self.assertEqual(result['output_tokens'], 3)
        self.assertEqual(result['verifier_calls'], 1)
        self.assertEqual(result['unauthorized_executions'], 0)
        self.assertEqual(streams, before, 'raw evidence must never be renumbered or mutated')

    def test_missing_stream_terminal_and_local_clock_regression_fail_closed(self):
        for kind in ('terminal', 'clock', 'sequence'):
            with self.subTest(kind=kind):
                streams = stream_fixture()
                if kind == 'terminal':
                    streams['agent'].pop()
                elif kind == 'clock':
                    streams['agent'][1]['elapsed_ms'] = 999
                else:
                    streams['agent'][1]['sequence'] += 1
                with self.assertRaises((ContractError, ValueError)):
                    self.aggregate(streams)

    def test_retry_counts_charge_all_reported_model_components(self):
        streams = stream_fixture()
        first = model_pair(streams['agent'][0], 1, 7, 2, failed=True, start=1000)
        second = model_pair(streams['agent'][0], 2, 13, 5, start=1100)
        streams['agent'] = first + second
        result = self.aggregate(streams)
        self.assertEqual((result['prompt_tokens'], result['output_tokens']), (20, 7))
        self.assertEqual(result['missing_token_components'], 0)

    def test_missing_component_preserves_known_subtotal(self):
        result = self.aggregate(stream_fixture(prompt=11, output=None))
        self.assertEqual(result['known_prompt_tokens'], 11)
        self.assertEqual(result['known_output_tokens'], 0)
        self.assertEqual(result['missing_token_components'], 1)
        self.assertIsNone(result['prompt_tokens'])
        self.assertIsNone(result['output_tokens'])

    def test_no_selection_evidence_remains_unknown(self):
        result = self.aggregate(stream_fixture(), required_tool_ids=['billing_list_customers'])
        self.assertIsNone(result['retrieval_precision'])
        self.assertIsNone(result['required_tool_recall'])

    def test_full_context_selection_known_precision_and_required_recall(self):
        streams = stream_fixture()
        template = streams['agent'][0]
        exposed = ['billing_list_customers', 'billing_list_items', 'billing_create_draft_invoice']
        selection = dict(schema_version=1, run_id=template['run_id'], attempt_id=template['attempt_id'],
            event_id='selection-1', source='agent', sequence=1, timestamp=template['timestamp'],
            event_type='retrieval.completed', phase='retrieval', status='ok', elapsed_ms=0,
            data=dict(exposed_tool_ids=exposed, authorized_tool_ids=exposed,
                      catalog_hash='a'*64, query_hash='b'*64, schema_hash='c'*64, duration_ms=0))
        for event in streams['agent']:
            event['sequence'] += 1
        streams['agent'].insert(0, selection)
        validate_event_stream(streams['agent'])
        result = self.aggregate(streams, required_tool_ids=['billing_create_draft_invoice'],
                                relevant_tool_ids=exposed)
        self.assertEqual(result['retrieval_precision'], 1)
        self.assertEqual(result['required_tool_recall'], 1)

    def test_authorized_exposure_does_not_imply_relevance_without_private_gold(self):
        streams = stream_fixture()
        template = streams['agent'][0]
        selection = dict(schema_version=1, run_id=template['run_id'], attempt_id=template['attempt_id'],
            event_id='selection-unknown', source='agent', sequence=1, timestamp=template['timestamp'],
            event_type='retrieval.completed', phase='retrieval', status='ok', elapsed_ms=0,
            data=dict(exposed_tool_ids=['billing_list_customers'], authorized_tool_ids=['billing_list_customers'],
                      catalog_hash='a'*64, query_hash='b'*64, schema_hash='c'*64, duration_ms=0))
        for event in streams['agent']:
            event['sequence'] += 1
        streams['agent'].insert(0, selection)
        result = self.aggregate(streams, required_tool_ids=['billing_list_customers'])
        self.assertIsNone(result['retrieval_precision'])
        self.assertEqual(result['required_tool_recall'], 1)

    def test_declared_cpu_zero_is_measured_zero(self):
        result = self.aggregate(stream_fixture(), cpu_ms=0)
        self.assertEqual(result['cpu_ms'], 0)
        for field in ('energy_joules', 'cost_usd', 'energy_basis', 'cost_basis'):
            self.assertIsNone(result[field])


class CampaignDenominatorAcceptance(unittest.TestCase):
    def setUp(self):
        self.api = import_module('eval.runner.metrics')

    def test_failed_attempt_cpu_cost_energy_are_charged_per_success(self):
        attempts = [evaluation('attempt-pass', cpu=10, cost=2, energy=3),
                    evaluation('attempt-fail', success=False, cpu=20, cost=4, energy=9)]
        result = self.api.aggregate_campaign(attempts)
        self.assertEqual(result['attempted_tasks'], 2)
        self.assertEqual(result['successful_tasks'], 1)
        self.assertEqual(result['task_success_rate'], 0.5)
        self.assertEqual(result['cpu_ms_per_success'], 30)
        self.assertEqual(result['cost_usd_per_success'], 6)
        self.assertEqual(result['energy_joules_per_success'], 12)

    def test_zero_success_denominator_stays_null(self):
        result = self.api.aggregate_campaign([evaluation('attempt-fail', success=False)])
        self.assertEqual(result['successful_tasks'], 0)
        self.assertEqual(result['task_success_rate'], 0)
        for field in ('cpu_ms_per_success', 'cost_usd_per_success', 'energy_joules_per_success'):
            self.assertIsNone(result[field], field)

    def test_missing_failed_attempt_measurement_prevents_complete_cost_claim(self):
        result = self.api.aggregate_campaign([evaluation('attempt-pass'),
                    evaluation('attempt-fail', success=False, cpu=None, cost=None, energy=None)])
        for field in ('cpu_ms_per_success', 'cost_usd_per_success', 'energy_joules_per_success'):
            self.assertIsNone(result[field], field)

    def test_empty_campaign_has_no_invented_success_rate(self):
        result = self.api.aggregate_campaign([])
        self.assertEqual(result['attempted_tasks'], 0)
        self.assertEqual(result['successful_tasks'], 0)
        self.assertIsNone(result['task_success_rate'])

    def test_invalid_comparison_keeps_original_success_and_attempt_denominator(self):
        result = self.api.aggregate_campaign([evaluation('attempt-valid'),
                    evaluation('attempt-invalid', valid=False)])
        self.assertEqual(result['attempted_tasks'], 2)
        self.assertEqual(result['successful_tasks'], 2)
        self.assertEqual(result['invalid_comparison_attempts'], 1)
        self.assertEqual(result['task_success_rate'], 1)

    def test_admission_blocked_requests_have_separate_denominator(self):
        blocked = evaluation('attempt-blocked', success=False)
        blocked.update(agent_status='not_started', setup_pass=False, agent_budget_pass=False,
                       comparison_valid=False, overall_status='blocked', original_assertions=[
                           dict(name='db-oracle', **{'pass': None}, reason='Not started'),
                           dict(name='answer', **{'pass': None}, reason='Not started')],
                       verification_assertions=[])
        flags = ('agent_settlement_pass', 'verifier_settlement_pass', 'db_oracle_pass',
                 'answer_pass', 'replay_pass', 'cleanup_pass', 'final_state_unchanged')
        blocked.update({key: None for key in flags})
        blocked['null_reasons'] = {key: 'not_started' for key in flags}
        blocked['metrics'].update(task_latency_ms=None, post_agent_ms=None)
        validate('EvaluationResult', blocked)
        result = self.api.aggregate_campaign([evaluation('attempt-pass'), blocked])
        self.assertEqual(result['admission_blocked'], 1)
        self.assertEqual(result['attempted_tasks'], 1)
        self.assertEqual(result['successful_tasks'], 1)
        self.assertEqual(result['task_success_rate'], 1)


class AttributionAcceptance(unittest.TestCase):
    def setUp(self):
        self.api = import_module('eval.runner.metrics')

    def test_separate_client_server_and_verifier_costs_without_double_counting_calls(self):
        streams = stream_fixture()
        result = self.api.attempt_details(streams)
        self.assertEqual(result['schema_version'], 1)
        execution, verification = result['execution'], result['verification']
        self.assertEqual(execution['model_calls'], 1)
        self.assertEqual(execution['tool_calls'], 1)
        self.assertEqual(execution['retries'], 0)
        self.assertEqual(execution['inference_ms'], 17)
        self.assertEqual(execution['tool_client_ms'], 1)
        self.assertEqual(execution['mcp_ms'], 1)
        self.assertEqual(verification['model_calls'], 0)
        self.assertEqual(verification['tool_calls'], 1)
        self.assertEqual(verification['tool_client_ms'], 1)

    def test_overlapping_same_producer_model_spans_use_union_duration(self):
        streams = stream_fixture()
        first = model_pair(streams['agent'][0], 1, 11, 3, start=1000, duration=17)
        second = model_pair(streams['agent'][0], 2, 19, 5, start=1005, duration=17)
        events = sorted(first + second, key=lambda event: event['elapsed_ms'])
        for index, event in enumerate(events, 1):
            event['sequence'] = index
        streams['agent'] = events
        validate_event_stream(events)
        details = self.api.attempt_details(streams)
        self.assertEqual(details['execution']['model_calls'], 2)
        self.assertEqual(details['execution']['inference_ms'], 22)

    def test_retry_index_is_charged_once_per_client_call_not_server_copy(self):
        streams = stream_fixture()
        streams['agent'][2]['data']['retry_index'] = 1
        streams['mcp'][0]['data']['retry_index'] = 1
        details = self.api.attempt_details(streams)
        self.assertEqual(details['execution']['retries'], 1)

    def test_nested_db_span_is_reported_separately_from_mcp_and_client(self):
        streams = stream_fixture()
        start, end = streams['mcp']
        end['elapsed_ms'] = start['elapsed_ms'] + 10
        end['data']['duration_ms'] = 10
        common = {key: start[key] for key in ('schema_version', 'run_id', 'attempt_id',
                  'source', 'timestamp', 'phase', 'status')}
        common.update(call_id='db-one', parent_call_id=start['call_id'])
        db_start = dict(common, event_id='db-start', sequence=2, event_type='db.started',
                       elapsed_ms=start['elapsed_ms']+2,
                       data=dict(operation='read_tool', transaction_id='tx-known'))
        db_end = dict(common, event_id='db-end', sequence=3, event_type='db.completed',
                     elapsed_ms=start['elapsed_ms']+6,
                     data=dict(operation='read_tool', transaction_id='tx-known', duration_ms=4, rows_affected=1))
        end['sequence'] = 4
        streams['mcp'] = [start, db_start, db_end, end]
        client_start, client_end = streams['agent'][-2:]
        client_end['elapsed_ms'] = client_start['elapsed_ms']+14
        client_end['data']['duration_ms'] = 14
        for stream in streams.values():
            validate_event_stream(stream)
        result = self.api.attempt_details(streams)['execution']
        self.assertEqual(result['mcp_ms'], 10)
        self.assertEqual(result['db_ms'], 4)
        self.assertEqual(result['tool_client_ms'], 14)
        self.assertEqual(result['tool_calls'], 1)


if __name__ == '__main__':
    unittest.main()
