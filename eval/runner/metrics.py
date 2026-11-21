"""Deterministic metrics from independently clocked, immutable event streams.

Streams identify producer invocations, not source names: the verifier is a new
agent process. Durations in separate layers are reported separately, never added
to infer task or lifecycle latency. Financial canonicalization is not used here.
"""
from copy import deepcopy
import json

from contracts.validate import ContractError, validate, validate_event_stream


def _streams(streams):
    """Validate every input before attribution; names cannot mint identity."""
    identity, owners, legacy = None, {}, set()
    checked = []
    for name, events in streams.items():
        validate_event_stream(events)
        current = (events[0]['run_id'], events[0]['attempt_id'])
        if identity is not None and current != identity:
            raise ContractError('metrics stream identity')
        identity = current
        stream_ids = {event['stream_id'] for event in events if event['schema_version'] in (2, 3)}
        for stream_id in stream_ids:
            if stream_id in owners:
                raise ContractError('duplicate producer stream input')
            owners[stream_id] = name
        # Legacy artifacts lack durable invocation identity. Detect copies using
        # canonical wire content, never fabricate UUIDs or modify evidence.
        old = [event for event in events if event['schema_version'] == 1]
        if old:
            fingerprint = json.dumps(old, sort_keys=True, separators=(',', ':'), allow_nan=False)
            if fingerprint in legacy:
                raise ContractError('duplicate historical stream input')
            legacy.add(fingerprint)
        checked.append((name, events))
    return checked


def _union(intervals):
    end, total = None, 0
    for left, right in sorted(intervals):
        total += max(0, right - max(left, end if end is not None else left))
        end = max(right, end if end is not None else right)
    return total


def attempt_details(streams):
    """Versioned attribution sidecar; overlapping intervals union per producer."""
    fields = ('model_calls', 'tool_calls', 'retries', 'inference_ms',
              'tool_client_ms', 'mcp_ms', 'db_ms', 'retrieval_ms')
    result = {'schema_version': 1, 'selections': [], 'failures': [],
              **{phase: dict.fromkeys(fields, 0)
              for phase in ('execution', 'verification')}}
    observed, interrupted = set(), set()
    for name, events in _streams(streams):
        intervals = {}
        operations = {(event.get('stream_id', event['source']),
                       event['event_type'].split('.')[0], event.get('call_id')): event
                      for event in events if event['event_type'] in
                      {'model.started', 'tool.started', 'db.started'}}
        for event in events:
            kind = event['event_type']
            phase = 'verification' if name == 'verifier' or event['phase'] == 'verification' else 'execution'
            bucket, data = result[phase], event['data']
            client = event['source'] == 'agent'
            if kind == 'retrieval.completed':
                result['selections'].append(dict(stream=name, event_id=event['event_id'],
                    sequence=event['sequence'], **deepcopy(data)))
            if data.get('failure') is not None:
                result['failures'].append(dict(stream=name, source=event['source'],
                    event_id=event['event_id'], phase=event['phase'], failure=deepcopy(data['failure'])))
            if kind == 'operation.interrupted':
                field = {'model': 'inference_ms', 'db': 'db_ms', 'tool':
                         'tool_client_ms' if data['operation_source'] == 'agent' else 'mcp_ms'}[data['operation_kind']]
                target = operations[(data.get('operation_stream_id', data['operation_source']),
                                     data['operation_kind'], data['operation_call_id'])]
                target_phase = 'verification' if name == 'verifier' or target['phase'] == 'verification' else 'execution'
                interrupted.add((target_phase, field))
            if kind == 'model.started':
                bucket['model_calls'] += 1
            if kind == 'tool.started' and client:
                bucket['tool_calls'] += 1
                bucket['retries'] += int(data.get('retry_index', 0) > 0)
            field = ('inference_ms' if kind in {'model.completed', 'model.failed'} else
                     'tool_client_ms' if kind in {'tool.completed', 'tool.failed'} and client else
                     'mcp_ms' if kind in {'tool.completed', 'tool.failed'} and event['source'] == 'mcp' else
                     'db_ms' if kind in {'db.completed', 'db.failed'} else
                     'retrieval_ms' if kind == 'retrieval.completed' else None)
            if field:
                observed.add((phase, field))
                # Producer-supplied duration includes the measured operation;
                # elapsed timestamps only locate intervals on that same clock.
                right = event['elapsed_ms']
                intervals.setdefault((event.get('stream_id', event['source']), phase, field), []).append(
                    (right - data['duration_ms'], right))
        for (_, phase, field), spans in intervals.items():
            result[phase][field] += _union(spans)
    for phase in ('execution', 'verification'):
        result[phase]['availability'] = {}
        for field in fields[3:]:
            reason = ('interrupted' if (phase, field) in interrupted else
                      'measured' if (phase, field) in observed else 'not_instrumented')
            result[phase]['availability'][field] = reason
            if reason != 'measured':
                result[phase][field] = None
    return result


def aggregate_attempt(streams, *, task_latency_ms, lifecycle_latency_ms,
                      post_agent_ms, cpu_ms=None, required_tool_ids=None,
                      relevant_tool_ids=None):
    """Return the closed frozen Metrics contract, retaining missing components."""
    rows = [event for _, events in _streams(streams) for event in events]
    models = [event for event in rows if event['event_type'] in {'model.completed', 'model.failed'}]
    known = {field: sum(event['data'][field] for event in models if event['data'][field] is not None)
             for field in ('prompt_tokens', 'output_tokens')}
    missing = sum(event['data'][field] is None for event in models
                  for field in known)
    started = sum(event['event_type'] == 'model.started' for event in rows)
    missing += 2 * (started - len(models))
    # No model instrumentation is unavailable usage, not a measured zero.
    if not started:
        missing = 2
    selections = [event['data'] for event in rows if event['event_type'] == 'retrieval.completed']
    precisions, recalls = [], []
    for data in selections:
        exposed = set(data['exposed_tool_ids'])
        authorized = set(data['authorized_tool_ids'])
        if exposed and relevant_tool_ids is not None:
            precisions.append(len(exposed & authorized & set(relevant_tool_ids)) / len(exposed))
        required = set(required_tool_ids or ()) & authorized
        if required:
            recalls.append(len(exposed & required) / len(required))
    details = attempt_details(streams)
    metrics = dict(task_latency_ms=task_latency_ms, lifecycle_latency_ms=lifecycle_latency_ms,
                   post_agent_ms=post_agent_ms, cpu_ms=cpu_ms,
                   prompt_tokens=None if missing else known['prompt_tokens'],
                   output_tokens=None if missing else known['output_tokens'],
                   known_prompt_tokens=known['prompt_tokens'], known_output_tokens=known['output_tokens'],
                   missing_token_components=missing,
                   retrieval_precision=sum(precisions) / len(precisions) if precisions else None,
                   required_tool_recall=sum(recalls) / len(recalls) if recalls else None,
                   unauthorized_executions=sum(event['source'] == 'mcp' and
                       (event['data'].get('failure') or {}).get('code') == 'unauthorized_execution'
                       for event in rows),
                   verifier_calls=details['verification']['tool_calls'],
                   cost_usd=None, energy_joules=None, cost_basis=None, energy_basis=None)
    validate('Metrics', metrics)
    return metrics


def aggregate_campaign(attempts):
    """Failures incur costs; original correctness and comparison validity differ."""
    rows = list(attempts)
    for row in rows:
        validate('EvaluationResult', row)
    attempted = [row for row in rows if row['agent_status'] != 'not_started']
    successful = sum(row['task_success'] for row in attempted)
    result = dict(schema_version=1, requests=len(rows), attempted_tasks=len(attempted),
                  successful_tasks=successful, admission_blocked=len(rows)-len(attempted),
                  invalid_comparison_attempts=sum(not row['comparison_valid'] for row in attempted),
                  task_success_rate=successful / len(attempted) if attempted else None)
    for field in ('cpu_ms', 'cost_usd', 'energy_joules'):
        values = [row['metrics'][field] for row in attempted]
        result[field + '_per_success'] = (sum(values) / successful
            if successful and all(value is not None for value in values) else None)
    return result
