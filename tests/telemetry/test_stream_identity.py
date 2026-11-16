"""Independent UUID producer identity regressions using synthetic evidence only."""
from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
import tempfile
import unittest
from uuid import UUID

from contracts.validate import ContractError, validate, validate_event_stream
from eval.runner.metrics import aggregate_attempt, attempt_details
from observability.jsonl import JsonlWriter

AGENT = '12345678-1234-4234-8234-123456789abc'
VERIFIER = 'abcdefab-1234-4234-9234-123456789abc'
HASH = 'a' * 64


def model_pair(*, stream_id=AGENT, index=1, start=1000, prompt=11, output=3,
               phase='agent', failed=False, version=2):
    common = dict(schema_version=version, run_id='run-stream-test',
                  attempt_id='attempt-stream-test', source='agent',
                  timestamp='2026-11-15T12:00:00Z', phase=phase,
                  call_id=f'model-{index}', parent_call_id=None)
    if version == 2:
        common['stream_id'] = stream_id
    identity = dict(model_digest=HASH, prompt_hash=HASH)
    begin = dict(common, event_id=f'model-start-{index}', sequence=2*index-1,
                 event_type='model.started', status='ok', elapsed_ms=start,
                 data=deepcopy(identity))
    data = dict(duration_ms=17, prompt_tokens=prompt, output_tokens=output,
                counts_unavailable_reason=None)
    if failed:
        data['failure'] = dict(stage='agent', code='protocol_error',
            call_id=common['call_id'], reason='Synthetic retry',
            attribution='observed', disposition='recovered')
    else:
        data.update(identity)
    end = dict(common, event_id=f'model-end-{index}', sequence=2*index,
               event_type='model.failed' if failed else 'model.completed',
               status='error' if failed else 'ok', elapsed_ms=start+17, data=data)
    return [begin, end]


def aggregate(streams):
    return aggregate_attempt(streams, task_latency_ms=250,
                             lifecycle_latency_ms=400, post_agent_ms=100)


class StreamIdentityAcceptance(unittest.TestCase):
    def test_v2_requires_uuid_v4_identity(self):
        valid = model_pair()[0]
        validate('Event', valid)
        for invalid in (None, '', 'agent', '12345678-1234-1234-8234-123456789abc',
                        '12345678-1234-4234-7234-123456789abc'):
            with self.subTest(stream_id=invalid):
                event = deepcopy(valid)
                if invalid is None:
                    event.pop('stream_id')
                else:
                    event['stream_id'] = invalid
                with self.assertRaises(ContractError):
                    validate('Event', event)

    def test_alias_copy_is_rejected_without_mutating_evidence(self):
        events = model_pair()
        streams = {'agent': events, 'arbitrary-alias': deepcopy(events)}
        before = deepcopy(streams)
        for api in (aggregate, attempt_details):
            with self.subTest(api=api.__name__):
                with self.assertRaises(ContractError):
                    api(streams)
                self.assertEqual(streams, before)

    def test_same_uuid_conflicting_payload_is_rejected(self):
        original = model_pair()
        conflict = deepcopy(original)
        conflict[-1]['data']['prompt_tokens'] += 100
        validate_event_stream(conflict)
        with self.assertRaises(ContractError):
            aggregate({'agent': original, 'conflicting-alias': conflict})

    def test_same_uuid_cannot_be_split_into_individually_valid_inputs(self):
        first = model_pair()
        second = model_pair(index=2, start=2000)
        # Each fragment is a complete input and has disjoint event/call IDs.
        for index, event in enumerate(second, 1):
            event['sequence'] = index
        for stream in (first, second):
            validate_event_stream(stream)
        with self.assertRaises(ContractError):
            aggregate({'first-fragment': first, 'second-fragment': second})

    def test_distinct_uuids_allow_reused_local_ids_and_independent_clocks(self):
        def tool_pair(stream_id, phase, start):
            events = model_pair(stream_id=stream_id, phase=phase, start=start)
            for event in events:
                event['event_type'] = event['event_type'].replace('model.', 'tool.')
            events[0]['data'] = dict(tool_id='billing_list_customers', arguments={}, retry_index=0)
            events[1]['data'] = dict(tool_id='billing_list_customers', duration_ms=17,
                tool_result=dict(tool_id='billing_list_customers', is_error=False,
                                 result=dict(customers=[])))
            return events

        agent = tool_pair(AGENT, 'execution', 1000)
        verifier = tool_pair(VERIFIER, 'verification', 0)
        streams = {'agent': agent, 'verifier': verifier}
        before = deepcopy(streams)
        validate_event_stream(agent + verifier)
        result = aggregate(streams)
        self.assertEqual(result['verifier_calls'], 1)
        self.assertEqual(result['task_latency_ms'], 250)
        details = attempt_details(streams)
        for phase in ('execution', 'verification'):
            self.assertEqual(details[phase]['model_calls'], 0)
            self.assertEqual(details[phase]['tool_calls'], 1)
            self.assertEqual(details[phase]['tool_client_ms'], 17)
        self.assertEqual(streams, before)

    def test_verification_inference_is_forbidden_by_frozen_architecture(self):
        for event in model_pair(stream_id=VERIFIER, phase='verification'):
            with self.subTest(event_type=event['event_type']):
                with self.assertRaises(ContractError):
                    validate('Event', event)

    def test_restarted_execution_streams_charge_separate_clock_durations(self):
        first, second = model_pair(), model_pair(stream_id=VERIFIER)
        result = attempt_details({'first': first, 'restart': second})
        self.assertEqual(result['execution']['model_calls'], 2)
        self.assertEqual(result['execution']['inference_ms'], 34)
        self.assertEqual(aggregate({'first': first, 'restart': second})['prompt_tokens'], 22)

    def test_conflicting_stream_sequence_is_rejected_even_with_new_event_id(self):
        events = model_pair()
        conflict = deepcopy(events[0])
        conflict.update(event_id='different-event', elapsed_ms=1001)
        conflict['data']['prompt_hash'] = 'b' * 64
        validate('Event', conflict)
        with self.assertRaises(ContractError):
            validate_event_stream([events[0], conflict, events[1]])

    def test_recovered_retry_charges_both_model_calls(self):
        events = model_pair(failed=True, prompt=7, output=2)
        events += model_pair(index=2, start=1100, prompt=13, output=5)
        validate_event_stream(events)
        result = aggregate({'agent': events})
        self.assertEqual((result['prompt_tokens'], result['output_tokens']), (20, 7))
        self.assertEqual(result['missing_token_components'], 0)
        details = attempt_details({'agent': events})
        self.assertEqual(details['execution']['model_calls'], 2)
        self.assertEqual(details['execution']['inference_ms'], 34)
        self.assertEqual(details['failures'][0]['failure']['disposition'], 'recovered')

    def test_historical_v1_remains_readable_and_unchanged(self):
        events = model_pair(version=1)
        before = deepcopy(events)
        validate_event_stream(events)
        self.assertEqual(aggregate({'historical': events})['prompt_tokens'], 11)
        self.assertEqual(events, before)
        self.assertTrue(all('stream_id' not in event for event in events))

    def test_exact_historical_copy_cannot_double_count(self):
        events = model_pair(version=1)
        # Reordered object keys must not create a distinct legacy invocation.
        copy = [{key: deepcopy(event[key]) for key in reversed(event)} for event in events]
        with self.assertRaises(ContractError):
            aggregate({'historical': events, 'alias': copy})

    def test_python_writer_assigns_stable_uuid_and_restart_gets_new_uuid(self):
        with tempfile.TemporaryDirectory(prefix='mcpbench-stream-test-') as directory:
            streams = []
            for invocation in range(2):
                path = Path(directory) / f'writer-{invocation}.jsonl'
                writer = JsonlWriter(path, 'run-stream-test', 'attempt-stream-test', 'agent',
                    monotonic=lambda: 10.0,
                    wall_clock=lambda: datetime(2026, 11, 15, tzinfo=timezone.utc))
                try:
                    for event in model_pair():
                        writer.emit(event['event_type'], event['phase'], event['status'],
                                    event['data'], call_id=event['call_id'])
                finally:
                    writer.close()
                raw = path.read_bytes()
                events = [json.loads(line) for line in raw.splitlines()]
                validate_event_stream(events)
                self.assertTrue(all(event['schema_version'] == 2 for event in events))
                ids = {event['stream_id'] for event in events}
                self.assertEqual(len(ids), 1)
                self.assertEqual(UUID(next(iter(ids))).version, 4)
                # Copying evidence must preserve its durable producer identity.
                copied = Path(directory) / f'copy-{invocation}.jsonl'
                copied.write_bytes(raw)
                self.assertEqual([json.loads(line) for line in copied.read_bytes().splitlines()], events)
                streams.append(events)
            self.assertNotEqual(streams[0][0]['stream_id'], streams[1][0]['stream_id'])
            with self.assertRaises(ContractError):
                aggregate({'writer': streams[0], 'copy': deepcopy(streams[0])})
            self.assertEqual(aggregate({'writer': streams[0], 'restart': streams[1]})['prompt_tokens'], 22)


if __name__ == '__main__':
    unittest.main()
