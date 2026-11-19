"""Independent shared retry reconciliation, with valid core execution evidence."""
from copy import deepcopy
import unittest

from contracts.validate import load_file, validate_event_stream
from eval.runner.hosted import join_core
from test_collection_independent import core_stream


class RetryProvenanceIndependent(unittest.TestCase):
    def setUp(self):
        self.bundle = load_file('contracts/hosted/v1/bundle.example.json')
        self.bundle['result']['agent_result']['counts'].update(tool_calls=2, retries=1)
        stream = core_stream(self.bundle)['agent']
        start, complete, finished = deepcopy(stream)
        failure = dict(stage='execution', code='tool_timeout', call_id=start['call_id'],
                       reason='synthetic transient', attribution='observed', disposition='recovered')
        failed = deepcopy(start)
        failed.update(event_type='tool.failed',status='error',data=dict(
            tool_id=start['data']['tool_id'],duration_ms=1,failure=deepcopy(failure),
            tool_result=dict(tool_id=start['data']['tool_id'],is_error=True,
                             error=dict(code='tool_timeout',message='Synthetic timeout',retryable=True))))
        marker = deepcopy(start)
        marker.update(event_type='failure',status='error',data={'failure':deepcopy(failure)})
        marker['data']['failure']['reason'] = 'transient_tool_retry'
        retry = deepcopy(start)
        retry['call_id'] = 'independent-retry-call'
        retry['data']['retry_index'] = 1
        complete['call_id'] = retry['call_id']
        self.events = [start,failed,marker,retry,complete,finished]
        self.resequence(self.events)

    def resequence(self, events):
        for index, event in enumerate(events, 1):
            event.update(sequence=index,event_id='independent-retry-'+str(index),elapsed_ms=index)

    def test_transient_marker_and_observed_same_payload_retry_join(self):
        validate_event_stream(self.events)
        self.assertTrue(join_core(self.bundle, {'agent':self.events}))

    def test_unproven_global_retry_rejects(self):
        events = core_stream(self.bundle)['agent']
        validate_event_stream(events)
        with self.assertRaises(ValueError):
            join_core(self.bundle, {'agent':events})

    def test_marker_provenance_and_retry_link_mutations_reject(self):
        for mutation in ('no-marker','unmarked-retry','permanent-marker','uncertain-marker',
                         'changed-arguments','changed-tool','wrong-retry-index','wrong-marker-call'):
            with self.subTest(mutation=mutation):
                events = deepcopy(self.events)
                if mutation == 'no-marker': events.pop(2)
                elif mutation == 'unmarked-retry': events[2]['data']['failure']['reason']='ordinary failure'
                elif mutation == 'permanent-marker': events[2]['data']['failure']['code']='protocol_error'
                elif mutation == 'uncertain-marker': events[2]['data']['failure']['attribution']='uncertain'
                elif mutation == 'changed-arguments': events[3]['data']['arguments']['customer_id']='CUST-002'
                elif mutation == 'changed-tool': events[3]['data']['tool_id']='billing_list_items'
                elif mutation == 'wrong-retry-index': events[3]['data']['retry_index']=0
                else: events[2]['data']['failure']['call_id']='unrelated-call'
                self.resequence(events)
                with self.assertRaises(ValueError):
                    join_core(self.bundle, {'agent':events})

    def test_shared_count_cannot_omit_observed_tool_retry(self):
        bundle = deepcopy(self.bundle)
        bundle['result']['agent_result']['counts']['retries'] = 0
        events = deepcopy(self.events)
        events[-1]['data']['result']['counts']['retries'] = 0
        with self.assertRaises(ValueError):
            join_core(bundle, {'agent':events})
