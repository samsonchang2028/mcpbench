"""Sanitized per-planned-attempt exports for the repeated invoice baseline.

Reads immutable per-attempt artifact directories with the existing runner
loaders/validators and emits one row per PLANNED attempt. Columns are an
explicit allowlist (COLUMNS); every emitted value is type- and pattern-checked
against it, so prompts, model text, keys, failure prose and provider bodies
cannot reach an export. Money is integer nanoUSD; the USD column is an exact
decimal string formatted from that integer, never a float computation.
"""
import csv
import io
import json
import math
import os
import re
from pathlib import Path

from contracts.validate import ContractError, canonical_hash, validate
from eval.runner.artifacts import Artifacts, ArtifactError
from eval.runner.hosted import contains_key_material, hosted_metrics
from eval.export.plan import frozen_config_hash

EXPORT_SCHEMA_VERSION = 1
EXPORT_KIND = 'mcpbench.attempt-export'
CSV_NAME = 'attempts.v1.csv'
JSON_NAME = 'attempts.v1.json'

RECORD_STATUS = ('complete', 'incomplete', 'quarantined', 'missing', 'unreadable')
AGENT_STATUS = ('completed', 'failed', 'timeout', 'interrupted', 'not_started')
OVERALL_STATUS = ('passed', 'failed', 'blocked')
COST_BASIS = ('host_verified', 'agent_reported_unverified')
FAILURE_STAGES = ('admission', 'prepare', 'retrieval', 'agent', 'execution', 'grading',
                  'verification', 'cleanup', 'operations', 'export')
EXPORT_FAILURE_CODES = ('attempt_missing', 'artifact_unreadable', 'evaluation_missing', 'identity_mismatch')
INVALID_REASONS = ('attempt_missing', 'artifact_unreadable', 'evaluation_missing', 'identity_mismatch',
                   'settlement_ack_missing', 'settlement_unverified', 'hosted_bundle_missing',
                   'config_mismatch', 'routing_mismatch', 'trace_incomplete', 'artifact_incomplete',
                   'evaluator_invalid')
# Fields that define provider routing; hashed separately from the full config.
ROUTING_FIELDS = ('backend', 'endpoint', 'model_id', 'provider_slug', 'allow_fallbacks',
                  'require_parameters', 'zdr', 'safety_retention', 'data_collection', 'byok',
                  'native_tools', 'redirects', 'proxy')

SLUG = r'^[a-z0-9][a-z0-9._/:-]{0,127}$'
IDENT = r'^[a-z][a-z0-9-]{0,63}$'
SHA = r'^[0-9a-f]{64}$'
REASON = re.compile(r'^[a-z][a-z0-9_]{0,63}$')


def _column(name, kind, unit, nullable, description, pattern=None, values=None, null_reasons=()):
    return dict(name=name, type=kind, unit=unit, nullable=nullable, description=description,
                pattern=pattern, values=list(values) if values else None, null_reasons=list(null_reasons))


MISSING = ('attempt_missing', 'artifact_unreadable', 'evaluation_missing', 'identity_mismatch')
NO_BUNDLE = MISSING + ('hosted_bundle_missing',)
COLUMNS = (
    _column('export_schema_version', 'integer', None, False, 'Version of this export schema (1).'),
    _column('plan_id', 'string', None, False, 'Frozen run-plan identifier.', IDENT),
    _column('plan_hash', 'string', 'sha256', False, 'Canonical SHA-256 of the frozen plan file.', SHA),
    _column('planned_order_index', 'integer', None, False, '1-based serial execution order from the plan.'),
    _column('run_id', 'string', None, False, 'Planned run identifier (artifact directory name).', IDENT),
    _column('attempt_id', 'string', None, False, 'Planned attempt identifier.', IDENT),
    _column('task_id', 'string', None, False, 'Planned task identifier.', IDENT),
    _column('strategy', 'string', None, False, 'Tool-exposure strategy; full_context only.', values=('full_context',)),
    _column('record_status', 'enum', None, False, 'Artifact presence/completeness of this attempt.', values=RECORD_STATUS),
    _column('agent_status', 'enum', None, True, 'Evaluator-recorded agent outcome.', values=AGENT_STATUS,
            null_reasons=MISSING),
    _column('model_id', 'string', None, False, 'Model frozen in the plan.', SLUG),
    _column('provider_slug', 'string', None, False, 'Provider endpoint slug frozen in the plan.', SLUG),
    _column('observed_model_id', 'string', None, True, 'Single model id reported across all hosted calls.', SLUG,
            null_reasons=NO_BUNDLE + ('no_model_calls', 'not_reported', 'multiple_observed')),
    _column('observed_provider_slug', 'string', None, True, 'Single provider slug reported across all hosted calls.',
            SLUG, null_reasons=NO_BUNDLE + ('no_model_calls', 'not_reported', 'multiple_observed')),
    _column('routing_verified', 'boolean', None, True,
            'Every hosted call reported exactly the planned model and provider.',
            null_reasons=NO_BUNDLE + ('no_model_calls', 'not_reported')),
    _column('hosted_config_hash', 'string', 'sha256', True, 'Canonical hash of the HostedConfig used (admission).',
            SHA, null_reasons=NO_BUNDLE),
    _column('routing_hash', 'string', 'sha256', True, 'Canonical hash of the HostedConfig routing fields only.',
            SHA, null_reasons=NO_BUNDLE),
    _column('plan_config_match', 'boolean', None, True,
            'hosted_config_hash, model and provider equal the frozen plan.', null_reasons=NO_BUNDLE),
    _column('evaluator_config_hash', 'string', 'sha256', True, 'EvaluationResult config_hash (per-attempt).',
            SHA, null_reasons=MISSING),
    _column('task_hash', 'string', 'sha256', True, 'Frozen task hash.', SHA, null_reasons=MISSING),
    _column('fixture_hash', 'string', 'sha256', True, 'Fixture hash.', SHA, null_reasons=MISSING),
    _column('catalog_hash', 'string', 'sha256', True, 'Tool catalog hash.', SHA, null_reasons=MISSING),
    _column('task_success', 'boolean', None, True,
            'Independent original verdict: settled DB oracle and answer pass in budget, no unsafe execution.',
            null_reasons=MISSING),
    _column('db_oracle_pass', 'boolean', None, True, 'Independent database-state oracle verdict.',
            null_reasons=MISSING + ('not_started', 'settlement_unknown', 'grader_unavailable')),
    _column('answer_pass', 'boolean', None, True, 'Independent final-answer check.',
            null_reasons=MISSING + ('not_started', 'no_answer', 'settlement_unknown', 'grader_unavailable')),
    _column('overall_status', 'enum', None, True, 'Evaluator overall status after hosted join.',
            values=OVERALL_STATUS, null_reasons=MISSING),
    _column('comparison_valid', 'boolean', None, False,
            'Usable for benchmark comparison: evaluator validity AND verified settlement AND plan config match.'),
    _column('comparison_invalid_reason', 'enum', None, True, 'First reason comparison_valid is false.',
            values=INVALID_REASONS, null_reasons=('comparison_valid',)),
    _column('settlement_verified', 'boolean', None, True,
            'Host-verified provider settlement acknowledgment (evidence/hosted-settled.json).',
            null_reasons=MISSING + ('settlement_ack_missing',)),
    _column('artifact_complete', 'boolean', None, False, 'Evaluator artifact completeness (false when missing).'),
    _column('trace_complete', 'boolean', None, True, 'Hosted trace completeness.', null_reasons=NO_BUNDLE),
    _column('quarantined', 'boolean', None, True, 'Attempt was quarantined.', null_reasons=MISSING),
    _column('task_wall_ms', 'number', 'ms', True, 'Launcher-measured agent task duration (start to termination).',
            null_reasons=MISSING + ('not_reported',)),
    _column('lifecycle_wall_ms', 'number', 'ms', True, 'Launcher-measured full lifecycle (run entry to child shutdown).',
            null_reasons=MISSING + ('host_metrics_missing',)),
    _column('post_agent_ms', 'number', 'ms', True, 'Evaluator post-agent settlement/verification elapsed.',
            null_reasons=MISSING + ('not_reported',)),
    _column('model_request_wall_ms', 'number', 'ms', True,
            'Sum of client-observed hosted request durations (dispatch to settle; network+queue+inference).',
            null_reasons=NO_BUNDLE + ('component_missing',)),
    _column('tool_client_ms', 'number', 'ms', True, 'Agent-side tool call time (interval union), execution phase.',
            null_reasons=MISSING + ('metrics_details_unavailable', 'not_instrumented', 'interrupted')),
    _column('mcp_server_ms', 'number', 'ms', True, 'MCP server tool time (interval union), execution phase.',
            null_reasons=MISSING + ('metrics_details_unavailable', 'not_instrumented', 'interrupted')),
    _column('db_ms', 'number', 'ms', True, 'Database operation time (interval union), execution phase.',
            null_reasons=MISSING + ('metrics_details_unavailable', 'not_instrumented', 'interrupted')),
    _column('model_calls', 'integer', 'count', True, 'Hosted model requests, including failed and retried.',
            null_reasons=NO_BUNDLE),
    _column('failed_model_calls', 'integer', 'count', True, 'Hosted model requests with non-success status.',
            null_reasons=NO_BUNDLE),
    _column('tool_calls', 'integer', 'count', True, 'Agent tool calls in the execution phase (verifier excluded).',
            null_reasons=MISSING + ('metrics_details_unavailable',)),
    _column('retries', 'integer', 'count', True, 'All model plus tool transient retries (join-validated).',
            null_reasons=NO_BUNDLE),
    _column('model_retries', 'integer', 'count', True, 'Transient hosted model retries.', null_reasons=NO_BUNDLE),
    _column('prompt_tokens', 'integer', 'tokens', True, 'Provider-reported prompt tokens, all calls.',
            null_reasons=NO_BUNDLE + ('component_missing',)),
    _column('completion_tokens', 'integer', 'tokens', True, 'Provider-reported completion tokens, all calls.',
            null_reasons=NO_BUNDLE + ('component_missing',)),
    _column('reasoning_tokens', 'integer', 'tokens', True, 'Reasoning tokens (subset of completion).',
            null_reasons=NO_BUNDLE + ('component_missing',)),
    _column('cached_tokens', 'integer', 'tokens', True, 'Cache-read prompt tokens (subset of prompt).',
            null_reasons=NO_BUNDLE + ('component_missing',)),
    _column('cache_write_tokens', 'integer', 'tokens', True, 'Cache-write prompt tokens (subset of prompt).',
            null_reasons=NO_BUNDLE + ('component_missing',)),
    _column('total_tokens', 'integer', 'tokens', True, 'Provider-reported total tokens, all calls.',
            null_reasons=NO_BUNDLE + ('component_missing',)),
    _column('known_prompt_tokens', 'integer', 'tokens', True, 'Prompt tokens summed over calls that reported them.',
            null_reasons=NO_BUNDLE),
    _column('known_completion_tokens', 'integer', 'tokens', True,
            'Completion tokens summed over calls that reported them.', null_reasons=NO_BUNDLE),
    _column('tokens_complete', 'boolean', None, False,
            'Every token component reported for every hosted call (false when no bundle).'),
    _column('cost_nano_usd', 'integer', 'nanoUSD', True, 'Exact total reported charge, integer nanoUSD.',
            null_reasons=NO_BUNDLE + ('component_missing',)),
    _column('known_cost_nano_usd', 'integer', 'nanoUSD', True, 'Charges summed over calls that reported them.',
            null_reasons=NO_BUNDLE),
    _column('cost_usd', 'string', 'USD', True,
            'Presentation only: cost_nano_usd as an exact 9-place decimal string.', r'^\d+\.\d{9}$',
            null_reasons=NO_BUNDLE + ('component_missing',)),
    _column('cost_complete', 'boolean', None, False, 'Every hosted call reported a charge (false when no bundle).'),
    _column('cost_basis', 'enum', None, True, 'Whether the charge is host-verified or agent-reported.',
            values=COST_BASIS, null_reasons=NO_BUNDLE),
    _column('currency', 'string', None, False, 'Currency of all money columns.', values=('USD',)),
    _column('failure_stage', 'enum', None, True, 'Stage of the first terminal (else first) failure.',
            values=FAILURE_STAGES, null_reasons=('no_failure_recorded',)),
    _column('failure_code', 'string', None, True, 'Code of the first terminal (else first) failure.', REASON.pattern,
            null_reasons=('no_failure_recorded',)),
    _column('failure_count', 'integer', 'count', False, 'Recorded failures (terminal and recovered).'),
    _column('null_reasons', 'object', None, False,
            'Map of null column -> reason. CSV form: col=reason pairs joined by ";".'),
)
COLUMN_NAMES = tuple(c['name'] for c in COLUMNS)
_BY_NAME = {c['name']: c for c in COLUMNS}


class ExportError(ValueError):
    """Sanitized export failure with a fixed code."""


def export_schema():
    return dict(schema_version=EXPORT_SCHEMA_VERSION, kind=EXPORT_KIND + '-schema', columns=list(COLUMNS))


def nano_to_usd(nano):
    """Exact integer nanoUSD to a decimal string; no float arithmetic."""
    if type(nano) is not int or nano < 0:
        raise ExportError('cost_value')
    return f'{nano // 1_000_000_000}.{nano % 1_000_000_000:09d}'


def _check_value(column, value):
    if value is None:
        return column['nullable']
    kind = column['type']
    if kind == 'boolean':
        return type(value) is bool
    if kind == 'integer':
        return type(value) is int and value >= 0
    if kind == 'number':
        return type(value) in (int, float) and math.isfinite(value) and value >= 0
    if kind == 'object':
        return isinstance(value, dict) and all(
            k in _BY_NAME and isinstance(v, str) and REASON.match(v) for k, v in value.items())
    if not isinstance(value, str):
        return False
    if column['values'] is not None and value not in column['values']:
        return False
    return column['pattern'] is None or re.match(column['pattern'], value) is not None


def sanitize(row, strategies=None):
    """Allowlist: exact column set, each value type/pattern-checked, no key material.

    strategies overrides the v1 strategy allowlist (full_context) for the v2
    campaign export, which passes the frozen protocol's four strategies."""
    if set(row) != set(COLUMN_NAMES):
        raise ExportError('export_columns')
    clean = {}
    for name in COLUMN_NAMES:
        column = _BY_NAME[name] if name != 'strategy' or strategies is None else dict(_BY_NAME[name], values=tuple(strategies))
        if not _check_value(column, row[name]):
            raise ExportError('export_value:' + name)
        clean[name] = row[name]
    nulls = {k for k in COLUMN_NAMES if clean[k] is None}
    if set(clean['null_reasons']) != nulls:
        raise ExportError('export_null_reasons')
    for name, reason in clean['null_reasons'].items():
        if reason not in _BY_NAME[name]['null_reasons']:
            raise ExportError('export_null_reason:' + name)
    if contains_key_material(json.dumps(clean, sort_keys=True).encode()):
        raise ExportError('export_key_material')
    return clean


# ---------------------------------------------------------------- artifacts

def _load(files, path, contract=None):
    """(value, None) | (None, 'missing') | (None, 'unreadable'); never echoes content."""
    try:
        return files.load(path, contract), None
    except FileNotFoundError:
        return None, 'missing'
    except (ArtifactError, ContractError, OSError, ValueError, KeyError, TypeError):
        return None, 'unreadable'


def _settlement(files, bundle):
    """Mirror the evaluator's durable-settlement acknowledgment check."""
    settled, state = _load(files, 'evidence/hosted-settled.json')
    if state is not None or bundle is None:
        return None
    try:
        proposed = canonical_hash(bundle['ledger_after'])
        ok = (isinstance(settled, dict) and set(settled) == {'schema_version', 'ledger_hash',
              'proposed_ledger_hash', 'settlement_verified'} and settled['schema_version'] == 1
              and settled['proposed_ledger_hash'] == proposed and type(settled['settlement_verified']) is bool
              and (settled['ledger_hash'] == proposed) == settled['settlement_verified'])
    except (KeyError, TypeError, ContractError):
        ok = False
    if ok and settled['settlement_verified']:
        return True
    # BUG-063: a held settlement later proven by reviewed reconciliation through
    # the live host verifier (scripts/t044-probe/reconcile_attempt.py).
    late, late_state = _load(files, 'evidence/hosted-settled-late.json')
    if ok and late_state is None:
        try:
            grant = bundle['ledger_after']['grants'][-1]
            if (isinstance(late, dict) and set(late) == {'schema_version', 'kind', 'grant_id', 'ledger_hash',
                    'proposed_grant_hash', 'proof_sha256', 'settlement_verified'} and late['schema_version'] == 1
                    and late['kind'] == 'mcpbench.hosted-late-settlement' and late['settlement_verified'] is True
                    and late['grant_id'] == grant['grant_id'] and grant['state'] == 'settled'
                    and late['proposed_grant_hash'] == canonical_hash(grant)
                    and all(isinstance(late[k], str) and re.fullmatch(r'[0-9a-f]{64}', late[k])
                            for k in ('ledger_hash', 'proof_sha256'))):
                return True
        except (KeyError, TypeError, ContractError):
            pass
    return settled['settlement_verified'] if ok else False


def _number(value):
    return value if type(value) in (int, float) and math.isfinite(value) and value >= 0 else None


def read_attempt(root, run_id, attempt_id):
    """Load one attempt directory into a neutral evidence dict (no row semantics)."""
    base = Path(root) / run_id
    evidence = dict(state='missing')
    if not base.exists():
        return evidence
    try:
        host = Artifacts(base)
        files = Artifacts(base / 'evaluator')
    except (ArtifactError, OSError):
        return dict(state='unreadable')
    evaluation, status = _load(files, 'evidence/evaluation.json', 'EvaluationResult')
    source = 'final'
    if status == 'missing':
        for phase in ('finalize', 'settle-grade', 'prepare'):
            evaluation, status = _load(files, f'evidence/{phase}-quarantine-evaluation.json', 'EvaluationResult')
            if status != 'missing':
                source = 'quarantine'
                break
    if status == 'unreadable':
        return dict(state='unreadable')
    if evaluation is None:
        evidence = dict(state='no_evaluation')
    elif (evaluation['run_id'], evaluation['attempt_id']) != (run_id, attempt_id):
        return dict(state='identity_mismatch')
    else:
        evidence = dict(state='evaluation', evaluation=evaluation, source=source)
    bundle, status = _load(files, 'evidence/hosted-bundle.json', 'HostedBundle')
    if bundle is not None and (bundle['request']['run_id'], bundle['request']['attempt_id']) != (run_id, attempt_id):
        return dict(state='identity_mismatch')
    evidence['bundle'] = bundle
    evidence['settlement_verified'] = _settlement(files, bundle)
    details, _ = _load(files, 'evidence/metrics-details.json')
    evidence['details'] = details if isinstance(details, dict) and details.get('status') != 'unavailable' else None
    host_metrics, _ = _load(host, 'evidence/host-metrics.json')
    evidence['host_metrics'] = host_metrics if isinstance(host_metrics, dict) else None
    evidence['launcher_complete'] = _load(host, 'journal/complete.json')[1] is None
    evidence['launcher_quarantine'] = _load(host, 'journal/quarantine.json')[1] is None
    return evidence


# --------------------------------------------------------------------- rows

def _base(plan, plan_hash, attempt):
    row = dict.fromkeys(COLUMN_NAMES)
    row.update(export_schema_version=EXPORT_SCHEMA_VERSION, plan_id=plan['plan_id'], plan_hash=plan_hash,
               planned_order_index=attempt['order_index'], run_id=attempt['run_id'],
               attempt_id=attempt['attempt_id'], task_id=plan['task_id'], strategy=plan['strategy'],
               model_id=plan['model_id'], provider_slug=plan['provider_slug'], currency='USD',
               comparison_valid=False, artifact_complete=False, tokens_complete=False,
               cost_complete=False, failure_count=0)
    return row


def _fill_reasons(row, default):
    """Every null gets a reason; explicit reasons win over the row default."""
    reasons = row.pop('_reasons', {})
    row['null_reasons'] = {name: reasons.get(name, default) for name in COLUMN_NAMES
                           if name != 'null_reasons' and row[name] is None}
    return row


def _single(values):
    seen = set(values)
    if None in seen:
        return None, 'not_reported'
    if len(seen) > 1:
        return None, 'multiple_observed'
    return seen.pop(), None


def build_row(plan, plan_hash, attempt, evidence, strategies=None):
    row = _base(plan, plan_hash, attempt)
    reasons = row['_reasons'] = {}
    state = evidence['state']
    export_failure = {'missing': 'attempt_missing', 'unreadable': 'artifact_unreadable',
                      'no_evaluation': 'evaluation_missing', 'identity_mismatch': 'identity_mismatch'}.get(state)
    if state in ('missing', 'unreadable', 'identity_mismatch'):
        row.update(record_status='missing' if state == 'missing' else 'unreadable',
                   comparison_invalid_reason=export_failure, failure_stage='export',
                   failure_code=export_failure, failure_count=1)
        return sanitize(_fill_reasons(row, export_failure), strategies)
    evaluation = evidence.get('evaluation')
    bundle = evidence.get('bundle')
    default = 'evaluation_missing' if evaluation is None else 'hosted_bundle_missing'

    if evaluation is not None:
        metrics = evaluation['metrics']
        row.update(agent_status=evaluation['agent_status'], evaluator_config_hash=evaluation['config_hash'],
                   task_hash=evaluation['task_hash'], fixture_hash=evaluation['fixture_hash'],
                   catalog_hash=evaluation['catalog_hash'], task_success=evaluation['task_success'],
                   db_oracle_pass=evaluation['db_oracle_pass'], answer_pass=evaluation['answer_pass'],
                   overall_status=evaluation['overall_status'], artifact_complete=evaluation['artifact_complete'],
                   quarantined=evaluation['quarantined'], task_wall_ms=_number(metrics['task_latency_ms']),
                   post_agent_ms=_number(metrics['post_agent_ms']))
        for name in ('db_oracle_pass', 'answer_pass'):
            if row[name] is None:
                reasons[name] = evaluation['null_reasons'].get(name, 'grader_unavailable')
        for name in ('task_wall_ms', 'post_agent_ms'):
            reasons[name] = 'not_reported'
        failures = evaluation['failures']
        terminal = [f for f in failures if f['disposition'] == 'terminal']
        first = (terminal or failures or [None])[0]
        row['failure_count'] = len(failures)
        if first is not None:  # code and stage only; the free-text reason is never exported
            row.update(failure_stage=first['stage'], failure_code=first['code'])
    else:
        for name in COLUMN_NAMES:
            reasons.setdefault(name, 'evaluation_missing')
        row.update(failure_stage='export', failure_code='evaluation_missing', failure_count=1)
    if row['failure_code'] is None:
        reasons['failure_stage'] = reasons['failure_code'] = 'no_failure_recorded'

    host = evidence.get('host_metrics')
    if evaluation is not None:
        row['lifecycle_wall_ms'] = _number(host.get('lifecycle_latency_ms')) if host else None
        reasons['lifecycle_wall_ms'] = 'host_metrics_missing'
        details = evidence.get('details')
        execution = details.get('execution') if details else None
        if isinstance(execution, dict):
            row['tool_calls'] = execution.get('tool_calls') if type(execution.get('tool_calls')) is int else None
            availability = execution.get('availability') or {}
            for column, field in (('tool_client_ms', 'tool_client_ms'), ('mcp_server_ms', 'mcp_ms'), ('db_ms', 'db_ms')):
                row[column] = _number(execution.get(field))
                reason = availability.get(field)
                reasons[column] = reason if reason in ('not_instrumented', 'interrupted') else 'metrics_details_unavailable'
        reasons['tool_calls'] = 'metrics_details_unavailable'
        for column in ('tool_client_ms', 'mcp_server_ms', 'db_ms'):
            reasons.setdefault(column, 'metrics_details_unavailable')

    settlement = evidence.get('settlement_verified')
    row['settlement_verified'] = settlement
    if evaluation is not None:
        reasons['settlement_verified'] = 'settlement_ack_missing'

    if bundle is not None:
        hosted = hosted_metrics(bundle)
        config, usage = bundle['config'], bundle['result']['usage']
        token_fields = ('prompt_tokens', 'completion_tokens', 'reasoning_tokens', 'cache_read_tokens',
                        'cache_write_tokens', 'total_tokens')
        tokens_complete = all(hosted[f] is not None for f in token_fields)
        row.update(hosted_config_hash=bundle['admission']['config_hash'],
                   routing_hash=canonical_hash({k: config[k] for k in ROUTING_FIELDS}),
                   trace_complete=hosted['trace_complete'], model_request_wall_ms=hosted['request_wall_ms'],
                   model_calls=hosted['model_calls'], failed_model_calls=hosted['failed_model_calls'],
                   retries=bundle['result']['agent_result']['counts']['retries'],
                   model_retries=hosted['retries'], prompt_tokens=hosted['prompt_tokens'],
                   completion_tokens=hosted['completion_tokens'], reasoning_tokens=hosted['reasoning_tokens'],
                   cached_tokens=hosted['cache_read_tokens'], cache_write_tokens=hosted['cache_write_tokens'],
                   total_tokens=hosted['total_tokens'], known_prompt_tokens=hosted['known_prompt_tokens'],
                   known_completion_tokens=hosted['known_completion_tokens'], tokens_complete=tokens_complete,
                   cost_nano_usd=hosted['cost_nano_usd'], known_cost_nano_usd=hosted['known_cost_nano_usd'],
                   cost_complete=hosted['cost_nano_usd'] is not None,
                   cost_basis='host_verified' if settlement is True else 'agent_reported_unverified')
        if hosted['cost_nano_usd'] is not None:
            row['cost_usd'] = nano_to_usd(hosted['cost_nano_usd'])
        for name in ('model_request_wall_ms', 'prompt_tokens', 'completion_tokens', 'reasoning_tokens',
                     'cached_tokens', 'cache_write_tokens', 'total_tokens', 'cost_nano_usd', 'cost_usd'):
            reasons[name] = 'component_missing'
        if usage:
            for column, field in (('observed_model_id', 'model_id'), ('observed_provider_slug', 'provider_slug')):
                row[column], reasons[column] = _single(row_[field] for row_ in usage)
            if any(u['model_id'] is None or u['provider_slug'] is None for u in usage):
                # An unreported identity (e.g. a lagging generation record) is not
                # evidence of a different route: routing is unknown, not mismatched.
                reasons['routing_verified'] = 'not_reported'
            else:
                row['routing_verified'] = all(u['model_id'] == plan['model_id'] and
                                              u['provider_slug'] == plan['provider_slug'] for u in usage)
        else:
            for column in ('observed_model_id', 'observed_provider_slug', 'routing_verified'):
                reasons[column] = 'no_model_calls'
        row['plan_config_match'] = (frozen_config_hash(config) == plan['hosted_config_hash']
                                    and config['model_id'] == plan['model_id']
                                    and config['provider_slug'] == plan['provider_slug'])

    # comparison_valid: evaluator verdict (already joined with hosted validity)
    # AND host-verified settlement AND frozen-plan conformance.
    invalid = None
    if evaluation is None:
        invalid = 'evaluation_missing'
    elif bundle is None:
        invalid = 'hosted_bundle_missing'
    elif settlement is None:
        invalid = 'settlement_ack_missing'
    elif settlement is False:
        invalid = 'settlement_unverified'
    elif not row['plan_config_match']:
        invalid = 'config_mismatch'
    elif row['routing_verified'] is False:
        invalid = 'routing_mismatch'
    elif not row['trace_complete']:
        invalid = 'trace_incomplete'
    elif not evaluation['artifact_complete']:
        invalid = 'artifact_incomplete'
    elif not evaluation['comparison_valid']:
        invalid = 'evaluator_invalid'
    row['comparison_valid'] = invalid is None
    row['comparison_invalid_reason'] = invalid
    reasons['comparison_invalid_reason'] = 'comparison_valid'

    quarantined = (evidence.get('source') == 'quarantine' or evidence.get('launcher_quarantine')
                   or (evaluation is not None and evaluation['quarantined']))
    complete = (evaluation is not None and bundle is not None and evaluation['artifact_complete']
                and row['trace_complete'] and evidence.get('launcher_complete'))
    row['record_status'] = 'quarantined' if quarantined else 'complete' if complete else 'incomplete'
    return sanitize(_fill_reasons(row, default), strategies)


def unplanned_directories(root, plan):
    planned = {a['run_id'] for a in plan['attempts']}
    try:
        names = sorted(entry.name for entry in os.scandir(root) if entry.is_dir(follow_symlinks=False))
    except OSError:
        return []
    return [n for n in names if n not in planned and re.match(IDENT, n)]


def build_rows(plan, plan_hash, artifacts_root):
    Artifacts(artifacts_root)  # owner-only, symlink-free trusted parent
    return [build_row(plan, plan_hash, a, read_attempt(artifacts_root, a['run_id'], a['attempt_id']))
            for a in plan['attempts']]


# ---------------------------------------------------------------- aggregate

def aggregate(rows, plan):
    """Summary derived only from rows, so it always reconciles to them."""
    def count(predicate):
        return sum(1 for r in rows if predicate(r))

    attempted = [r for r in rows if r['agent_status'] not in (None, 'not_started')]
    successes = sum(r['task_success'] is True for r in attempted)
    costs = [r['cost_nano_usd'] for r in rows]
    known = sum(r['known_cost_nano_usd'] or 0 for r in rows)
    bound = plan['spend_upper_bound_nano_usd']
    return dict(
        schema_version=EXPORT_SCHEMA_VERSION, planned_attempts=plan['attempt_count'], rows=len(rows),
        record_status={s: count(lambda r, s=s: r['record_status'] == s) for s in RECORD_STATUS},
        agent_status={s: count(lambda r, s=s: r['agent_status'] == s) for s in AGENT_STATUS},
        agent_status_null=count(lambda r: r['agent_status'] is None),
        attempted=len(attempted), task_successes=successes,
        task_success_rate=(successes / len(attempted)) if attempted else None,
        comparison_valid=count(lambda r: r['comparison_valid']),
        comparison_valid_successes=count(lambda r: r['comparison_valid'] and r['task_success'] is True),
        settlement_verified=count(lambda r: r['settlement_verified'] is True),
        known_cost_nano_usd=known, known_cost_usd=nano_to_usd(known),
        # Missing/unreadable attempts may have spent; never treat them as free.
        cost_nano_usd=None if any(c is None for c in costs) else sum(costs),
        spend_upper_bound_nano_usd=bound, known_cost_within_bound=known <= bound,
        known_prompt_tokens=sum(r['known_prompt_tokens'] or 0 for r in rows),
        known_completion_tokens=sum(r['known_completion_tokens'] or 0 for r in rows),
        model_calls=sum(r['model_calls'] or 0 for r in rows),
        retries=sum(r['retries'] or 0 for r in rows))


# ------------------------------------------------------------------ writers

def csv_text(rows):
    out = io.StringIO()
    writer = csv.writer(out, lineterminator='\n')
    writer.writerow(COLUMN_NAMES)
    for row in rows:
        cells = []
        for name in COLUMN_NAMES:
            value = row[name]
            if name == 'null_reasons':
                cells.append(';'.join(f'{k}={v}' for k, v in sorted(value.items())))
            elif value is None:
                cells.append('')
            elif type(value) is bool:
                cells.append('true' if value else 'false')
            else:
                cells.append(str(value))
        writer.writerow(cells)
    return out.getvalue()


def document(rows, plan, plan_hash, unplanned):
    return dict(schema_version=EXPORT_SCHEMA_VERSION, kind=EXPORT_KIND, plan_id=plan['plan_id'],
                plan_hash=plan_hash, columns=list(COLUMN_NAMES), rows=rows,
                summary=aggregate(rows, plan), unplanned_run_ids=unplanned)


def write_export(out_dir, rows, plan, plan_hash, unplanned):
    """Never overwrite an earlier export; returns the written paths."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    payloads = {CSV_NAME: csv_text(rows),
                JSON_NAME: json.dumps(document(rows, plan, plan_hash, unplanned), indent=2, sort_keys=True,
                                      allow_nan=False) + '\n'}
    for text in payloads.values():
        if contains_key_material(text.encode()):
            raise ExportError('export_key_material')
    if any((out / name).exists() for name in payloads):
        raise ExportError('export_exists')
    paths = []
    for name, text in payloads.items():
        with open(out / name, 'x', encoding='utf-8', newline='') as stream:
            stream.write(text)
        paths.append(out / name)
    return paths
