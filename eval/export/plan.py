"""Frozen run-plan format for repeated hosted attempts (T045).

A plan is frozen (committed, hashed) before the first paid call. The export
reconciles against it, so a planned attempt without artifacts is a 'missing'
row rather than a silently smaller denominator. Stdlib only, apart from the
repository's existing contract helpers.
"""
import re

from contracts.validate import ContractError, canonical_hash, load_file, validate

PLAN_KIND = 'mcpbench.run-plan'
PLAN_SCHEMA_VERSION = 1
TRANCHE_LIMIT_NANO_USD = 10_000_000_000  # the $10 aggregate tranche, as nanoUSD
MAX_ATTEMPTS = 100
SLUG = re.compile(r'^[a-z0-9][a-z0-9._/:-]{0,127}$')
UTC = re.compile(r'^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$')
PLAN_FIELDS = frozenset({
    'kind', 'schema_version', 'plan_id', 'frozen_at', 'purpose', 'held_out', 'strategy',
    'task_id', 'model_id', 'provider_slug', 'hosted_config_hash', 'tranche_id',
    'remaining_tranche_nano_usd', 'spend_upper_bound_nano_usd',
    'per_attempt_grant_upper_bound_nano_usd', 'attempt_count', 'attempts'})
ATTEMPT_FIELDS = frozenset({'order_index', 'run_id', 'attempt_id'})


# Per-run provider evidence hashes (live endpoint listings carry latency stats)
# change on every admission; the frozen plan pins the settings without them.
EVIDENCE_HASH_FIELDS = ('endpoint_evidence_hash', 'privacy_evidence_hash', 'compatibility_evidence_hash')


def frozen_config_hash(config):
    """Canonical hash of a HostedConfig excluding per-run evidence hashes."""
    validate('HostedConfig', config)
    return canonical_hash({k: v for k, v in config.items() if k not in EVIDENCE_HASH_FIELDS})


class PlanError(ValueError):
    """Sanitized plan rejection; the message is a fixed code."""


def _require(condition, code):
    if not condition:
        raise PlanError(code)


def _int(value):
    return type(value) is int


def _identifier(value, code):
    try:
        validate('Identifier', value)
    except ContractError:
        raise PlanError(code) from None


def validate_plan(plan):
    """Validate a closed, frozen plan. Returns its canonical hash."""
    _require(isinstance(plan, dict) and set(plan) == PLAN_FIELDS, 'plan_fields')
    _require(plan['kind'] == PLAN_KIND and plan['schema_version'] == PLAN_SCHEMA_VERSION
             and _int(plan['schema_version']), 'plan_kind')
    _identifier(plan['plan_id'], 'plan_id')
    _identifier(plan['task_id'], 'plan_task_id')
    _require(isinstance(plan['frozen_at'], str) and UTC.match(plan['frozen_at']), 'plan_frozen_at')
    # Development cohort only: no held-out task may be consumed by this baseline.
    _require(plan['purpose'] == 'development' and plan['held_out'] is False, 'plan_purpose')
    _require(plan['strategy'] == 'full_context', 'plan_strategy')
    for key in ('model_id', 'provider_slug'):
        _require(isinstance(plan[key], str) and SLUG.match(plan[key]), 'plan_' + key)
    _require(isinstance(plan['hosted_config_hash'], str)
             and re.fullmatch(r'[0-9a-f]{64}', plan['hosted_config_hash']), 'plan_config_hash')
    _identifier(plan['tranche_id'], 'plan_tranche_id')
    remaining, bound, per = (plan[k] for k in ('remaining_tranche_nano_usd', 'spend_upper_bound_nano_usd',
                                               'per_attempt_grant_upper_bound_nano_usd'))
    _require(all(_int(v) for v in (remaining, bound, per)), 'plan_money_integer')
    _require(0 <= remaining <= TRANCHE_LIMIT_NANO_USD, 'plan_remaining_tranche')
    _require(0 < bound <= remaining, 'plan_spend_bound_exceeds_remaining')
    count, attempts = plan['attempt_count'], plan['attempts']
    _require(_int(count) and 1 <= count <= MAX_ATTEMPTS, 'plan_attempt_count')
    _require(isinstance(attempts, list) and len(attempts) == count, 'plan_attempt_list')
    _require(0 < per and per * count <= bound, 'plan_per_attempt_bound')
    runs, ids = set(), set()
    for index, row in enumerate(attempts, start=1):
        _require(isinstance(row, dict) and set(row) == ATTEMPT_FIELDS, 'plan_attempt_fields')
        # Order is the listed serial execution order, 1-based and contiguous.
        _require(_int(row['order_index']) and row['order_index'] == index, 'plan_attempt_order')
        _identifier(row['run_id'], 'plan_run_id')
        _identifier(row['attempt_id'], 'plan_attempt_id')
        _require(row['run_id'] not in runs and row['attempt_id'] not in ids, 'plan_attempt_duplicate')
        runs.add(row['run_id'])
        ids.add(row['attempt_id'])
    return canonical_hash(plan)


def ledger_remaining_nano_usd(ledger):
    """Remaining tranche capacity: settled and outstanding charges both count."""
    validate('HostedLedger', ledger)
    used = sum(g['settled_nano_usd'] + g['outstanding_nano_usd'] for g in ledger['grants'])
    return ledger['tranche_id'], min(ledger['limit_nano_usd'], TRANCHE_LIMIT_NANO_USD) - used


def check_plan_against_ledger(plan, ledger):
    tranche, remaining = ledger_remaining_nano_usd(ledger)
    _require(tranche == plan['tranche_id'], 'plan_tranche_mismatch')
    _require(plan['spend_upper_bound_nano_usd'] <= remaining, 'plan_spend_bound_exceeds_ledger_remaining')
    return remaining


def load_plan(path):
    try:
        plan = load_file(path)
    except (OSError, ContractError):
        raise PlanError('plan_unreadable') from None
    return plan, validate_plan(plan)
