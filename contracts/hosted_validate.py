"""Pure, offline hosted contract validation. No credential, filesystem or API checks.

A valid receipt describes required evidence; it cannot authenticate that evidence.
T043 must implement durable admission and T044 must prove the actual boundary.
"""
from __future__ import annotations

import datetime as dt
import json

from referencing import Resource

from . import validate as c

SCHEMA = json.loads((c.ROOT / 'hosted/v1/schema.json').read_text())
# hosted/v2 adds only the strategy-labelled request and invocation; every other
# hosted definition, and every budget constant, is hosted/v1.
SCHEMA_V2 = json.loads((c.ROOT / 'hosted/v2/schema.json').read_text())
V2_ENTRYPOINTS = frozenset({'HostedRequestV2', 'HostedInvocationV2'})
# hosted/v3 adds the pinned-strategy launch and bundle (schema_version 2 objects);
# HostedLaunch/HostedBundle values with schema_version 2 dispatch to them.
SCHEMA_V3 = json.loads((c.ROOT / 'hosted/v3/schema.json').read_text())
V3_ENTRYPOINTS = frozenset({'HostedLaunchV2', 'HostedBundleV2'})
VERSIONED = {'HostedLaunch': 'HostedLaunchV2', 'HostedBundle': 'HostedBundleV2'}
RETRIEVAL = json.loads((c.ROOT / 'retrieval/v1/schema.json').read_text())
ENTRYPOINTS = frozenset(name for name in SCHEMA['$defs'] if name.startswith('Hosted'))
REGISTRY = (c.REGISTRY.with_resource(SCHEMA['$id'], Resource.from_contents(SCHEMA))
            .with_resource(SCHEMA_V2['$id'], Resource.from_contents(SCHEMA_V2))
            .with_resource(SCHEMA_V3['$id'], Resource.from_contents(SCHEMA_V3))
            .with_resource(RETRIEVAL['$id'], Resource.from_contents(RETRIEVAL)))
BASE_ARGV = '/app/agent run --request /run/mcpbench/request.json --auth /run/secrets/auth.json --output /run/mcpbench/output'
INDEX_TARGET = '/run/mcpbench/index.json'


PROTOCOL_V2 = 'mcpbench-retrieval-v2'


def pinned_argv(strategy, protocol='mcpbench-retrieval-v1'):
    """The only agent argv a pinned launch may use for its strategy (and, T049,
    retrieval protocol: v2 appends exactly ' --protocol mcpbench-retrieval-v2')."""
    if protocol not in ('mcpbench-retrieval-v1', PROTOCOL_V2):
        raise ValueError('hosted_protocol')
    return (BASE_ARGV + ' --exposure ' + strategy + ('' if strategy == 'full_context' else ' --index ' + INDEX_TARGET)
            + (' --protocol ' + PROTOCOL_V2 if protocol == PROTOCOL_V2 else ''))
K_GRID = (3, 5, 10)
LIMIT = 10_000_000_000
BIND = ('run_id', 'attempt_id', 'config_hash', 'admission_hash', 'grant_id')
TOKEN_FIELDS = ('prompt_tokens', 'completion_tokens', 'total_tokens', 'reasoning_tokens', 'cache_read_tokens', 'cache_write_tokens')
require = c._require

# The only two allowed hosted inference profiles (contracts/HOSTED_PROTOCOL.md
# "Inference profiles"). Every field of a config, request budget and call must
# come from one profile; the schemas encode the same table as anyOf branches.
# P1 provider_slug is pinned by the host plan (launcher/hosted_evidence.py), not
# the schema, so offline fixtures may use fictional P1 providers; it may never
# be another profile's provider. max_request_bytes is the agent's wire preflight
# for provider_context_limit (P1 uses len(request)+512 <= input bound instead).
PROFILES = {
    'p1-gpt-oss-20b-8k': dict(model_id='openai/gpt-oss-20b', provider_slug='amazon-bedrock/eu-west-1', context_tokens=8192,
                              completion_tokens=1024, input_tokens_upper_bound=7168, input_bound_method='conservative_byte_bound',
                              reasoning_effort='low', temperature=0, max_request_bytes=None, transforms=None,
                              model_timeout_ms=120000, task_timeout_ms=300000),
    'p2-gemma-4-31b-262k': dict(model_id='google/gemma-4-31b-it', provider_slug='deepinfra/fp8', context_tokens=262144,
                                completion_tokens=4096, input_tokens_upper_bound=262144 - 4096,
                                input_bound_method='provider_context_limit', reasoning_effort='low', temperature=0,
                                max_request_bytes=1_000_000, transforms=[], model_timeout_ms=300000, task_timeout_ms=300000),
}
SCHEMA_PINNED_PROVIDER = {'p2-gemma-4-31b-262k'}


def profile_name(model_id, context_tokens, completion_tokens, provider_slug):
    """Name of the one profile these fields all belong to; reject any mix."""
    for name, p in PROFILES.items():
        if (model_id, context_tokens, completion_tokens) == (p['model_id'], p['context_tokens'], p['completion_tokens']):
            pinned = name in SCHEMA_PINNED_PROVIDER
            others = {q['provider_slug'] for n, q in PROFILES.items() if n != name and n in SCHEMA_PINNED_PROVIDER}
            require(provider_slug == p['provider_slug'] if pinned else provider_slug not in others, 'hosted profile mix')
            return name
    raise c.ContractError('hosted profile mix')


def config_profile(config):
    name = profile_name(config['model_id'], config['context_tokens'], config['completion_tokens'], config['provider_slug'])
    p = PROFILES[name]
    require((config['reasoning_effort'], config['temperature'], config['model_timeout_ms'], config['task_timeout_ms'])
            == (p['reasoning_effort'], p['temperature'], p['model_timeout_ms'], p['task_timeout_ms'])
            and config['provider_context_tokens'] >= p['context_tokens'] and config['provider_completion_tokens'] >= p['completion_tokens'],
            'hosted profile mix')
    return name


def _call_profile(call):
    name = profile_name(call['requested_model_id'], call['requested_context_tokens'], call['requested_completion_tokens'],
                        call['requested_provider_slug'])
    p = PROFILES[name]
    if p['input_bound_method'] == 'provider_context_limit':
        require(call['input_bound_method'] == 'provider_context_limit' and call['input_tokens_upper_bound'] == p['input_tokens_upper_bound'], 'hosted profile mix')
    else:
        require(call['input_bound_method'] != 'provider_context_limit' and call['input_tokens_upper_bound'] <= p['input_tokens_upper_bound'], 'hosted profile mix')
    return name


def _same(left, right, fields):
    require(all(left[k] == right[k] for k in fields), 'hosted correlation mismatch')


def _unique(values):
    require(len(values) == len(set(values)), 'hosted duplicate identity')


def _timestamp(value):
    return dt.datetime.fromisoformat(value.replace('Z', '+00:00'))


def call_bound(config):
    """Conservative integer bound using endpoint ceilings, including all fee classes.

    Token rates are nanoUSD per million tokens; request fee is nanoUSD/request.
    Cache/reasoning bounds are added conservatively even though token usage is a
    subset. This is intentionally an upper bound, never an observed charge.
    """
    rates = config['token_rates_nano_usd_per_million']
    numerator = (config['provider_context_tokens'] * sum(rates[k] for k in ('prompt', 'cache_read', 'cache_write'))
                 + config['provider_completion_tokens'] * sum(rates[k] for k in ('completion', 'reasoning')))
    bound = (numerator + 999_999) // 1_000_000 + config['request_fee_nano_usd']
    require(0 <= bound <= LIMIT, 'hosted call bound exceeds tranche')
    return bound


def _missing(value, field, reason):
    require((value[field] is None) == (value[reason] is not None), 'hosted missing observation reason mismatch')


def _decimal_ratio(text):
    whole, dot, fraction = text.partition('.')
    denominator = 10 ** len(fraction)
    return int(whole) * denominator + int(fraction or '0'), denominator


def _decimal_nano(text, upward):
    """Exact bounded plain decimal conversion; shape validation precedes this."""
    numerator, denominator = _decimal_ratio(text)
    numerator *= 1_000_000_000
    return (numerator + (denominator - 1 if upward else 0)) // denominator


def identity_pending(usage):
    """Identity not yet published (BUG-063): both fields null with reason identity_pending."""
    return (usage['provider_slug'] is None and usage['identity_evidence_hash'] is None
            and usage['provider_missing_reason'] == 'identity_pending' and usage['identity_missing_reason'] == 'identity_pending')


def _usage(value):
    for field, reason in [('generation_id', 'generation_missing_reason'), ('model_id', 'model_missing_reason'),
                          ('provider_slug', 'provider_missing_reason'), ('upstream_version', 'version_missing_reason'),
                          ('identity_evidence_hash', 'identity_missing_reason'), ('usage_evidence_hash', 'usage_missing_reason')]:
        _missing(value, field, reason)
    for field in TOKEN_FIELDS:
        _missing(value, field, field + '_missing_reason')
    _missing(value, 'cost_nano_usd', 'cost_missing_reason')
    require((value['cost_decimal_usd'] is None) == (value['cost_nano_usd'] is None), 'hosted cost pair incomplete')
    if value['cost_decimal_usd'] is not None:
        exact = _decimal_nano(value['cost_decimal_usd'], upward=True)
        require(exact == value['cost_nano_usd'], 'hosted cost not rounded upward')
        require(value['usage_evidence_hash'] is not None, 'hosted charge lacks evidence')
    invalid = value['status'] == 'invalid_response'
    require(invalid == (value['invalid_response'] is not None), 'hosted invalid response evidence mismatch')
    require(invalid or not any(v == 'invalid_response' for k, v in value.items() if k.endswith('_missing_reason')), 'hosted untyped invalid observation')
    kinds = {'success': {'none'}, 'unknown': {'transport_unknown'}, 'failure': {'transient', 'permanent'}, 'invalid_response': {'invalid_response'}}
    require(value['error_kind'] in kinds[value['status']], 'hosted error classification mismatch')
    if invalid:
        evidence = value['invalid_response']
        for lexeme in evidence['reported_token_lexemes'].values():
            observed = c.load_bytes(lexeme.encode('utf-8'))
            require(not isinstance(observed, (dict, list)), 'hosted invalid token evidence must be scalar')
        if set(evidence['issues']) & {'token_usage_invalid', 'malformed_response'}:
            require(all(value[k] is None and value[k + '_missing_reason'] == 'invalid_response' for k in TOKEN_FIELDS), 'hosted invalid tokens exposed as validated metrics')
        else:
            require(not evidence['reported_token_lexemes'], 'hosted invalid tokens lack usage issue')
        if 'token_usage_invalid' in evidence['issues']:
            require(bool(evidence['reported_token_lexemes']), 'hosted invalid token facts missing')
    p, o, total = (value[k] for k in ('prompt_tokens', 'completion_tokens', 'total_tokens'))
    if None not in (p, o, total):
        require(p + o == total, 'hosted total token mismatch')
    for field, parent in [('reasoning_tokens', o), ('cache_read_tokens', p), ('cache_write_tokens', p)]:
        if value[field] is not None and parent is not None:
            require(value[field] <= parent, 'hosted token subset overflow')
    if value['cache_read_tokens'] is not None and value['cache_write_tokens'] is not None and p is not None:
        require(value['cache_read_tokens'] + value['cache_write_tokens'] <= p, 'hosted cache subset overlap')
    pending = identity_pending(value)
    require(pending or 'identity_pending' not in (value['identity_missing_reason'], value['provider_missing_reason']),
            'hosted partial identity_pending')
    if pending:
        # BUG-063: a lagging generation record; host settlement must verify it.
        # Any status with a generation id can be pending (BUG-071: an
        # invalid_response row whose record was not yet published).
        require(value['generation_id'] is not None, 'hosted identity_pending without generation')
    if value['status'] == 'success':
        required = ('generation_id', 'model_id', 'usage_evidence_hash', 'cost_nano_usd', 'prompt_tokens', 'completion_tokens', 'total_tokens')
        if not pending:
            required += ('provider_slug', 'identity_evidence_hash')
        require(all(value[k] is not None for k in required), 'hosted success lacks measured evidence')
    if value['status'] == 'unknown':
        require(value['cost_nano_usd'] is None, 'hosted unknown charge claims settled cost')


def _ledger(value):
    require((value['sequence'] == 0) == (value['previous_hash'] is None), 'hosted ledger predecessor missing')
    grants = value['grants']
    _unique([g['grant_id'] for g in grants])
    _unique([(g['run_id'], g['attempt_id']) for g in grants])
    _unique([r for g in grants for r in g['request_ids']])
    _unique([r for g in grants for r in g['generation_ids']])
    for grant in grants:
        require(grant['settled_nano_usd'] + grant['outstanding_nano_usd'] <= grant['granted_nano_usd'], 'hosted grant overspent')
        require((grant['state'] == 'settled') == (grant['outstanding_nano_usd'] == 0), 'hosted grant state mismatch')
        if grant['state'] == 'reserved':
            require(grant['settled_nano_usd'] == 0 and grant['outstanding_nano_usd'] == grant['granted_nano_usd'] and not grant['request_ids'] and not grant['generation_ids'], 'hosted initial grant mismatch')
        if grant['state'] == 'unknown':
            require(grant['settled_nano_usd'] + grant['outstanding_nano_usd'] == grant['granted_nano_usd'], 'hosted uncertain reservation released')
    require(sum(g['settled_nano_usd'] + g['outstanding_nano_usd'] for g in grants) <= LIMIT, 'hosted lifetime tranche exceeded')


def _launch(value):
    mounts = {m['target']: m for m in value['mounts']}
    require(len(mounts) == 4, 'hosted duplicate or missing mount')
    _launch_mounts(value, mounts)


def _pinned_launch(value):
    """A ranked launch adds exactly the read-only index mount; full context has none."""
    mounts = {m['target']: m for m in value['mounts']}
    ranked = value['strategy'] != 'full_context'
    require(len(mounts) == len(value['mounts']) == 4 + ranked and (INDEX_TARGET in mounts) == ranked, 'hosted duplicate or missing mount')
    require(value['argv'] in (pinned_argv(value['strategy']), pinned_argv(value['strategy'], PROTOCOL_V2)),
            'hosted pinned argv does not match strategy')
    require((value['index_sha256'] is None) == (not ranked), 'hosted pinned launch index pin mismatch')
    index = mounts.pop(INDEX_TARGET, None)
    if index is not None:
        require(index['read_only'] and index['kind'] == 'file' and index['mode'] == 384 and index['parent_mode'] == 448
                and index['size_bytes'] > 0, 'hosted index mount permission mismatch')
    _launch_mounts(value, mounts)
    _unique([m['source_ref'] for m in value['mounts']])


def _launch_mounts(value, mounts):
    _unique([m['source_ref'] for m in mounts.values()])
    for target, m in mounts.items():
        output = target == '/run/mcpbench/output'
        key = target == '/run/secrets/openrouter-api-key'
        require(m['read_only'] == (not output) and m['kind'] == ('directory' if output else 'file'), 'hosted mount permission mismatch')
        require(m['parent_mode'] == 448, 'hosted mount parent must be private')
        require(m['mode'] == (448 if output else 256 if key else 384), 'hosted mount mode mismatch')
        if key:
            require(1 <= m['size_bytes'] <= 4096 and m['source_ref'] == value['key_ref'], 'hosted secret reference or size mismatch')


def _local(name, value):
    if name == 'HostedConfig':
        _missing(value, 'upstream_version', 'version_missing_reason')
        require(value['provider_completion_tokens'] <= value['provider_context_tokens'], 'hosted endpoint token ceilings inconsistent')
        config_profile(value)
        call_bound(value)
    elif name == 'HostedAdmission':
        now = _timestamp(value['admitted_at'])
        for field, seconds in [('endpoint_checked_at', 3600), ('privacy_checked_at', 3600), ('compatibility_checked_at', 3600), ('key_checked_at', 60)]:
            require(0 <= (now - _timestamp(value[field])).total_seconds() <= seconds, 'hosted stale or future evidence')
        limit_n, limit_d = _decimal_ratio(value['key_limit_decimal_usd'])
        remaining_n, remaining_d = _decimal_ratio(value['key_effective_remaining_decimal_usd'])
        require(limit_n <= 10 * limit_d and remaining_n * limit_d <= limit_n * remaining_d, 'hosted raw key capacity exceeds lifetime limit')
        for field in ('key_limit', 'key_effective_remaining'):
            require(value[field + '_nano_usd'] == _decimal_nano(value[field + '_decimal_usd'], upward=False), 'hosted capacity rounded upward or inconsistent')
        require(0 < value['key_limit_nano_usd'] <= LIMIT and 0 < value['grant_nano_usd'] <= value['key_effective_remaining_nano_usd'] <= value['key_limit_nano_usd'], 'hosted key capacity or grant invalid')
    elif name == 'HostedInvocation':
        _invocation(value)
    elif name == 'HostedRequestV2':
        _retrieval_pin(value)
    elif name == 'HostedInvocationV2':
        _invocation(value)
        _retrieval_pin(value['request'])
    elif name == 'HostedLaunch':
        _launch(value)
    elif name == 'HostedLaunchV2':
        _pinned_launch(value)
    elif name == 'HostedCall':
        _call_profile(value)
        require(value['stream_id'] != value['agent_stream_id'], 'hosted trace reuses core writer UUID')
        require(value['transient_retry'] == (value['retry_of'] is not None), 'hosted retry identity missing')
        if value['dispatch_at_ms'] is not None:
            require(value['reserved_at_ms'] <= value['dispatch_at_ms'], 'hosted dispatch precedes reservation')
    elif name == 'HostedUsage':
        _usage(value)
    elif name == 'HostedTrace':
        records = value['records']
        if records:
            first = records[0]
            for index, row in enumerate(records, 1):
                _same(first, row, BIND + ('stream_id', 'agent_stream_id'))
                require(row['stream_id'] != row['agent_stream_id'], 'hosted trace reuses core writer UUID')
                require(row['sequence'] == index and row['elapsed_ms'] >= (records[index - 2]['elapsed_ms'] if index > 1 else 0), 'hosted trace sequence or time regression')
    elif name == 'HostedLedger':
        _ledger(value)
    elif name == 'HostedResult':
        c.validate('AgentResult', value['agent_result'])
        _same(value, value['agent_result'], ('run_id', 'attempt_id'))
        for usage in value['usage']:
            _usage(usage)
        _unique([u['request_id'] for u in value['usage']])
        _unique([u['generation_id'] for u in value['usage'] if u['generation_id'] is not None])
        if value['comparison_valid']:
            require(value['trace_complete'] and value['task_elapsed_ms'] <= 300000 and all(u['status'] not in {'unknown', 'invalid_response'} and u['cost_nano_usd'] is not None for u in value['usage']), 'hosted incomplete result claims comparison')


def validate(name, value):
    """Validate a closed hosted entrypoint and its local semantic invariants."""
    require(name in ENTRYPOINTS or name in V2_ENTRYPOINTS or name in V3_ENTRYPOINTS, 'unknown hosted contract')
    if name in VERSIONED and isinstance(value, dict) and value.get('schema_version') == 2:
        name = VERSIONED[name]
    c._walk(value)
    schema_id = SCHEMA_V2['$id'] if name in V2_ENTRYPOINTS else SCHEMA_V3['$id'] if name in V3_ENTRYPOINTS else SCHEMA['$id']
    errors = c.StrictValidator({'$ref': schema_id + '#/$defs/' + name}, registry=REGISTRY, format_checker=c.FORMATS).iter_errors(value)
    require(next(errors, None) is None, 'schema violation in ' + name)
    c._no_secret_keys(value)
    if name == 'HostedBundle':
        _bundle(value)
    elif name == 'HostedBundleV2':
        _bundle(value, pinned=True)
    else:
        _local(name, value)


def validate_hosted_bundle(bundle):
    validate('HostedBundle', bundle)


def validate_hosted_invocation(invocation):
    """Validate only the pre-execution envelope; no final artifacts are needed."""
    v2 = isinstance(invocation, dict) and invocation.get('schema_version') == 2
    validate('HostedInvocationV2' if v2 else 'HostedInvocation', invocation)


def _retrieval_pin(request):
    """The strategy label must match the pinned exposure; ranked strategies pin k, index and embedder."""
    pin = request['retrieval']
    require(request['strategy'] == pin['exposure'], 'hosted strategy does not match retrieval pin')
    pinned = (pin['k'], pin['index_sha256'], pin['embedder_config_sha256'])
    if pin['exposure'] == 'full_context':
        require(pinned == (None, None, None), 'hosted full context carries index pins')
    else:
        require(pin['k'] in K_GRID and None not in pinned, 'hosted ranked strategy lacks k/index/embedder pins')


def _invocation(value):
    request, config, admission, grant = (value[k] for k in ('request', 'config', 'admission', 'reserved_grant'))
    _local('HostedConfig', config)
    _local('HostedAdmission', admission)
    require(admission['config_hash'] == c.canonical_hash(config) and request['admission_hash'] == c.canonical_hash(admission), 'hosted invocation config or admission hash mismatch')
    _same(admission, request, ('run_id', 'attempt_id', 'config_hash', 'grant_id'))
    _same(request, grant, BIND)
    for key in ('endpoint_evidence_hash', 'privacy_evidence_hash', 'compatibility_evidence_hash'):
        _same(config, admission, (key,))
    require(grant['state'] == 'reserved' and grant['settled_nano_usd'] == 0
            and grant['outstanding_nano_usd'] == grant['granted_nano_usd'] == admission['grant_nano_usd']
            and not grant['request_ids'] and not grant['generation_ids'], 'hosted invocation lacks fresh reserved grant')
    require(grant['granted_nano_usd'] >= config['model_requests'] * call_bound(config), 'hosted invocation attempt not fully prefunded')
    require(value['reserved_ledger_hash'] != admission['ledger_hash'], 'hosted invocation references unfunded ledger')
    budgets = request['budgets']
    for public, configured in [('context_tokens', 'context_tokens'), ('output_tokens', 'completion_tokens'),
                               ('model_turns', 'model_requests'), ('tool_calls', 'tool_calls'),
                               ('transient_retries', 'transient_retries'), ('model_timeout_ms', 'model_timeout_ms'),
                               ('task_timeout_ms', 'task_timeout_ms')]:
        require(budgets[public] == config[configured], 'hosted invocation public budget differs from config')


def _pinned_bundle(b):
    """Launch, request and selection trace all name the same strategy and pins."""
    _retrieval_pin(b['request'])
    request, launch, trace = b['request'], b['launch'], b['selection_trace']
    pin = request['retrieval']
    require(launch['strategy'] == request['strategy'] and launch['index_sha256'] == pin['index_sha256'], 'hosted launch strategy or index differs from request')
    if trace is not None:
        from .retrieval_validate import validate as validate_retrieval
        validate_retrieval('SelectionTrace', trace)
        require(trace['strategy'] == request['strategy'] and trace['index_sha256'] == (pin['index_sha256'] or '')
                and trace['embedder_config_sha256'] == (pin['embedder_config_sha256'] or ''), 'hosted selection trace differs from pin')


def _bundle(b, pinned=False):
    _invocation(b['invocation'])
    if pinned:
        _pinned_bundle(b)
    for key in ('request', 'config', 'admission'):
        require(b['invocation'][key] == b[key], 'hosted bundle substitutes invocation input')
    reserved_grants = b['ledger_reserved']['grants']
    require(bool(reserved_grants) and b['invocation']['reserved_grant'] == reserved_grants[-1], 'hosted invocation reserved grant not in ledger')
    require(b['invocation']['reserved_ledger_hash'] == c.canonical_hash(b['ledger_reserved']), 'hosted invocation reserved ledger hash mismatch')
    require(b['launch']['invocation_hash'] == c.canonical_hash(b['invocation']), 'hosted launch invocation hash mismatch')
    request_mounts = [m for m in b['launch']['mounts'] if m['target'] == '/run/mcpbench/request.json']
    require(len(request_mounts) == 1 and request_mounts[0]['size_bytes'] == len(c.canonical_bytes(b['invocation'])), 'hosted launch request bytes differ from invocation')
    for key, name in [('config', 'HostedConfig'), ('admission', 'HostedAdmission'), ('launch', 'HostedLaunchV2' if pinned else 'HostedLaunch'),
                      ('request', 'HostedRequestV2' if pinned else 'HostedRequest'), ('trace', 'HostedTrace'), ('result', 'HostedResult'), ('ledger_before', 'HostedLedger'), ('ledger_reserved', 'HostedLedger'), ('ledger_after', 'HostedLedger')]:
        _local(name, b[key])
    for call in b['calls']:
        _local('HostedCall', call)
    config, admission, launch, request, result = (b[k] for k in ('config', 'admission', 'launch', 'request', 'result'))
    before, after, calls, records = (b[k] for k in ('ledger_before', 'ledger_after', 'calls', 'trace'))
    records = records['records']
    require(admission['config_hash'] == c.canonical_hash(config) and request['admission_hash'] == c.canonical_hash(admission), 'hosted config or admission hash mismatch')
    for row in [launch, result] + calls + records:
        _same(request, row, BIND)
    _same(admission, request, ('run_id', 'attempt_id', 'config_hash', 'grant_id'))
    _same(admission, launch, ('key_ref',))
    for key in ('endpoint_evidence_hash', 'privacy_evidence_hash', 'compatibility_evidence_hash'):
        _same(config, admission, (key,))
    require(admission['ledger_hash'] == c.canonical_hash(before), 'hosted admission ledger binding mismatch')
    require(not any(g['state'] != 'settled' for g in before['grants']), 'hosted unresolved grant blocks admission')
    spent = sum(g['settled_nano_usd'] for g in before['grants'])
    require(spent + admission['grant_nano_usd'] <= min(LIMIT, admission['key_limit_nano_usd']), 'hosted lifetime or key envelope exceeded')
    bound = call_bound(config)
    require(admission['grant_nano_usd'] >= 8 * bound, 'hosted attempt not fully prefunded')
    require(all(call['reserved_nano_usd'] >= bound for call in calls) and sum(call['reserved_nano_usd'] for call in calls) <= admission['grant_nano_usd'], 'hosted call reservation underfunded')
    reserved = b['ledger_reserved']
    require(reserved['sequence'] == before['sequence'] + 1 and reserved['previous_hash'] == c.canonical_hash(before), 'hosted reservation predecessor mismatch')
    require(len(reserved['grants']) == len(before['grants']) + 1 and reserved['grants'][:-1] == before['grants'], 'hosted reservation rewrites prior ledger')
    prefunded = reserved['grants'][-1]
    _same(request, prefunded, BIND)
    require(prefunded['state'] == 'reserved' and prefunded['granted_nano_usd'] == admission['grant_nano_usd'], 'hosted attempt lacks durable prefunding')
    require(after['sequence'] == reserved['sequence'] + 1 and after['previous_hash'] == c.canonical_hash(reserved), 'hosted ledger transition predecessor mismatch')
    require(len(after['grants']) == len(before['grants']) + 1 and after['grants'][:-1] == before['grants'], 'hosted prior ledger rewritten')
    grant = after['grants'][-1]
    _same(request, grant, BIND)
    require(grant['granted_nano_usd'] == admission['grant_nano_usd'], 'hosted grant amount mismatch')
    _unique([call['request_id'] for call in calls]); _unique([call['call_id'] for call in calls])
    usages = {u['request_id']: u for u in result['usage']}
    require(set(usages) == {call['request_id'] for call in calls if call['dispatch_at_ms'] is not None}, 'hosted usage drops or invents dispatch')
    retries = 0; known_cost = 0; uncertain = False; cursor = 0; previous_end = 0; generations = []
    for index, call in enumerate(calls, 1):
        require(call['index'] == index and call['reserved_at_ms'] >= previous_end, 'hosted call ordering invalid')
        require(call['requested_model_id'] == config['model_id'] and call['requested_provider_slug'] == config['provider_slug'], 'hosted requested route drift')
        require(call['requested_context_tokens'] == config['context_tokens'] and call['requested_completion_tokens'] == config['completion_tokens'], 'hosted profile mix')
        if call['retry_of'] is not None:
            retries += 1
            require(index > 1 and call['retry_of'] == calls[index - 2]['request_id'], 'hosted retry targets wrong request')
            prior = usages.get(call['retry_of'])
            require(prior is not None and prior['status'] == 'failure' and prior['error_kind'] == 'transient' and prior['cost_nano_usd'] is not None, 'hosted retry follows success or unknown charge')
            require(call['prompt_hash'] == calls[index-2]['prompt_hash'] and call['payload_hash'] == calls[index-2]['payload_hash'], 'hosted retry payload changed')
        require(cursor < len(records), 'hosted missing reservation event')
        start = records[cursor]; cursor += 1
        _same(call, start, BIND + ('stream_id', 'agent_stream_id', 'call_id', 'request_id'))
        require(start['phase'] == 'reserved' and start['elapsed_ms'] == call['reserved_at_ms'], 'hosted reservation event mismatch')
        if call['dispatch_at_ms'] is None:
            require(index == len(calls), 'hosted call follows incomplete reservation')
            uncertain = True; previous_end = start['elapsed_ms']; continue
        require(cursor < len(records), 'hosted missing dispatch event')
        dispatch = records[cursor]; cursor += 1
        _same(start, dispatch, BIND + ('stream_id', 'agent_stream_id', 'call_id', 'request_id'))
        require(dispatch['phase'] == 'dispatched' and dispatch['elapsed_ms'] == call['dispatch_at_ms'], 'hosted dispatch event mismatch')
        usage = usages[call['request_id']]
        require(usage['call_id'] == call['call_id'], 'hosted usage call mismatch')
        if usage['generation_id'] is not None: generations.append(usage['generation_id'])
        if usage['cost_nano_usd'] is None:
            uncertain = True
        else:
            known_cost += usage['cost_nano_usd']
            require(usage['cost_nano_usd'] <= call['reserved_nano_usd'], 'hosted charge exceeds reservation')
        issues = set(usage['invalid_response']['issues']) if usage['invalid_response'] is not None else set()
        route_drift = any(usage[field] is not None and usage[field] != config[field] for field in ('model_id', 'provider_slug'))
        version_drift = config['upstream_version'] is not None and usage['upstream_version'] != config['upstream_version']
        require(not route_drift or 'route_drift' in issues, 'hosted untyped reported route drift')
        require(not version_drift or 'version_drift' in issues, 'hosted untyped upstream version drift')
        require('route_drift' not in issues or route_drift, 'hosted route drift has no observed mismatch')
        require('version_drift' not in issues or version_drift, 'hosted version drift has no observed mismatch')
        if usage['status'] == 'invalid_response':
            require(index == len(calls) and not result['comparison_valid'] and result['agent_result']['status'] != 'completed', 'hosted invalid response continued or claims completion')
        if usage['prompt_tokens'] is not None: require(usage['prompt_tokens'] <= call['input_tokens_upper_bound'], 'hosted reported prompt exceeds total context')
        if usage['completion_tokens'] is not None: require(usage['completion_tokens'] <= config['completion_tokens'], 'hosted reported completion exceeds cap')
        terminal = None
        if cursor < len(records) and records[cursor]['request_id'] == call['request_id']:
            terminal = records[cursor]; cursor += 1
            _same(start, terminal, BIND + ('stream_id', 'agent_stream_id', 'call_id', 'request_id'))
            require(terminal['phase'] == ('unknown' if usage['cost_nano_usd'] is None else 'settled'), 'hosted terminal charge phase mismatch')
        else:
            require(index == len(calls) and usage['status'] == 'unknown' and not result['trace_complete'], 'hosted trace omitted terminal observation')
            uncertain = True
        previous_end = terminal['elapsed_ms'] if terminal else dispatch['elapsed_ms']
        if result['comparison_valid']:
            require(terminal is not None and previous_end - dispatch['elapsed_ms'] <= config['model_timeout_ms'], 'hosted valid result exceeds model deadline')
            required = ('model_id','generation_id','prompt_tokens','completion_tokens','total_tokens')
            if not identity_pending(usage):
                required += ('provider_slug','identity_evidence_hash')
            require(all(usage[k] is not None for k in required), 'hosted comparison lacks identity or usage')
        require(not uncertain or index == len(calls), 'hosted spending continued after unknown charge')
    if not result['trace_complete']:
        uncertain = True
    require(cursor == len(records), 'hosted unmatched trace event')
    require(retries <= 1, 'hosted retry budget exceeded')
    counts = result['agent_result']['counts']
    # AgentResult counts the shared model+tool retry budget. This model-only
    # evidence can bound its component; the runtime collector checks tool retries
    # against core execution events rather than inventing model retry records.
    require(counts['model_calls'] == len(usages) and retries <= counts['retries'] <= config['transient_retries'] and counts['tool_calls'] <= 12, 'hosted invocation count mismatch')
    budgets = request['budgets']
    require(counts['model_calls'] <= budgets['model_turns'] and counts['tool_calls'] <= budgets['tool_calls'] and counts['retries'] <= budgets['transient_retries'], 'hosted invocation exceeds public request budget')
    if result['comparison_valid']:
        require(result['task_elapsed_ms'] <= budgets['task_timeout_ms'], 'hosted invocation exceeds public task deadline')
    require(result['task_elapsed_ms'] >= previous_end, 'hosted result precedes trace')
    require(grant['settled_nano_usd'] == known_cost and grant['request_ids'] == [call['request_id'] for call in calls] and grant['generation_ids'] == generations, 'hosted settlement correlation mismatch')
    require(grant['state'] == ('unknown' if uncertain else 'settled') and grant['outstanding_nano_usd'] == (admission['grant_nano_usd'] - known_cost if uncertain else 0), 'hosted settlement released uncertain charge')
    if uncertain:
        require(not result['comparison_valid'] and result['agent_result']['status'] != 'completed', 'hosted uncertain attempt claims success')
    if result['agent_result']['status'] == 'completed':
        require(result['trace_complete'] and calls and usages[calls[-1]['request_id']]['status'] == 'success', 'hosted completed attempt lacks final successful call')
        for index, call in enumerate(calls):
            usage = usages[call['request_id']]
            if usage['status'] == 'success':
                continue
            require(usage['status'] == 'failure' and usage['error_kind'] == 'transient' and index + 1 < len(calls)
                    and calls[index + 1]['retry_of'] == call['request_id'] and usages[calls[index + 1]['request_id']]['status'] == 'success',
                    'hosted completed attempt retains unrecovered failure')
    if result['comparison_valid']:
        require(result['trace_complete'] and not uncertain, 'hosted incomplete comparison')
