"""Validate hosted artifacts and join their eligibility with independent grading."""
from copy import deepcopy
import os
import re
import stat

from contracts.validate import canonical_hash, load_bytes, validate, validate_event_stream
from contracts.hosted_validate import TOKEN_FIELDS


def _parent(files, path):
    if '/' not in path:
        if path not in {'result.json','hosted-result.json','hosted-calls.jsonl','hosted-events.jsonl','events.jsonl','selection-trace.json'}:
            raise ValueError('hosted_artifact_name')
        return os.open(files.root,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW),path
    return files._parent(path)


def read_json(files, path, contract, validator=validate):
    directory,name=_parent(files,path)
    try:
        fd=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=directory)
        with os.fdopen(fd,'rb') as stream:
            info=os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or stat.S_IMODE(info.st_mode)!=0o600 or info.st_nlink!=1:
                raise ValueError('hosted_artifact_boundary')
            raw=stream.read(1024**2+1)
        value=load_bytes(raw)
        validator(contract,value)
        return value
    finally:os.close(directory)


def read_jsonl(files, path, contract):
    directory, name = _parent(files,path)
    try:
        fd = os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=directory)
        rows = []
        with os.fdopen(fd,'rb') as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or stat.S_IMODE(info.st_mode)!=0o600 or info.st_nlink!=1 or info.st_size>1024**2:
                raise ValueError('hosted_artifact_boundary')
            while True:
                line = stream.readline(1024**2+1)
                if not line: break
                if not line.endswith(b'\n') or len(line)>1024**2 or len(rows)>=10000:
                    raise ValueError('hosted_trace_limit')
                row = load_bytes(line)
                if contract: validate(contract,row)
                rows.append(row)
        return rows
    finally:
        os.close(directory)


# The host never reads the provider key, so it cannot redact the exact value.
# Fail closed on key-shaped material instead; callers must never echo a match.
KEY_PATTERNS = (re.compile(r'sk-or-', re.IGNORECASE),
                re.compile(r'bearer\s+[A-Za-z0-9._~+/=-]{16,}', re.IGNORECASE))


def contains_key_material(raw):
    """True when bytes (raw or JSON/unicode-unescaped) hold key-shaped text."""
    views = [raw.decode('utf-8', 'replace')]
    try:
        views.append(raw.decode('unicode_escape', 'ignore'))
    except Exception:
        return True  # undecodable escapes cannot be cleared
    return any(pattern.search(view) for view in views for pattern in KEY_PATTERNS)


def settlement_snapshot(reserved, calls, result):
    """Agent-derived PROPOSAL only (costs from agent-written files are unverified).

    The durable ledger commits it only with a host-verified provider proof;
    otherwise it holds the full grant as 'unknown'.
    """
    after = deepcopy(reserved)
    after.update(sequence=reserved['sequence']+1,previous_hash=canonical_hash(reserved))
    grant = after['grants'][-1]
    usage = result['usage']
    known = sum(row['cost_nano_usd'] for row in usage if row['cost_nano_usd'] is not None)
    uncertain = (not result['trace_complete'] or any(row['cost_nano_usd'] is None for row in usage)
                 or any(row['dispatch_at_ms'] is None for row in calls))
    grant.update(settled_nano_usd=known,outstanding_nano_usd=grant['granted_nano_usd']-known if uncertain else 0,
                 state='unknown' if uncertain else 'settled',request_ids=[row['request_id'] for row in calls],
                 generation_ids=[row['generation_id'] for row in usage if row['generation_id'] is not None])
    return after


def join_core(bundle, streams):
    """Core UUIDs retain their own clocks. Hosted requests are counted only once."""
    validate('HostedBundle',bundle)
    seen, rows = set(), []
    for name, events in streams.items():
        # MCP records only tool activity, so a run that ends before its first
        # tool call has an empty MCP stream; the agent stream is always required.
        if not events:
            if name == 'mcp' and streams.get('agent'): continue
            raise ValueError('hosted_core_missing')
        validate_event_stream(events)
        ids = {row.get('stream_id') for row in events}
        if None in ids or seen & ids: raise ValueError('hosted_core_duplicate')
        seen |= ids; rows.extend(events)
    scope = tuple(bundle['request'][key] for key in ('run_id','attempt_id'))
    if any(tuple(row[key] for key in ('run_id','attempt_id'))!=scope for row in rows):
        raise ValueError('hosted_core_scope')
    if any(row['event_type'].startswith('model.') for row in rows):
        raise ValueError('hosted_legacy_model_telemetry')
    agent_ids = {row['stream_id'] for row in rows if row['source']=='agent' and row['phase']!='verification'}
    hosted_ids = {row['stream_id'] for row in bundle['trace']['records']}
    if seen & hosted_ids: raise ValueError('hosted_core_uuid_reuse')
    if any(call['agent_stream_id'] not in agent_ids for call in bundle['calls']):
        raise ValueError('hosted_core_link')
    finished = [row for row in rows if row['source']=='agent' and row['phase']!='verification' and row['event_type']=='agent.finished']
    if bundle['result']['trace_complete'] and len(finished)!=1:
        raise ValueError('hosted_core_terminal')
    if finished and finished[0]['data']['result'] != bundle['result']['agent_result']:
        raise ValueError('hosted_core_result')
    model_retries=sum(call['retry_of'] is not None for call in bundle['calls'])
    tool_retries=0
    for stream_id in agent_ids:
        events=[row for row in rows if row['stream_id']==stream_id]
        linked_retries=set()
        for index,event in enumerate(events):
            failure=event['data'].get('failure') or {}
            if failure.get('reason') != 'transient_tool_retry':continue
            if not (event['event_type']=='failure' and event['phase']=='execution' and event['status']=='error'
                    and failure.get('stage')=='execution' and failure.get('code') in {'db_error','tool_timeout'}
                    and failure.get('disposition')=='recovered' and failure.get('attribution')=='observed'
                    and failure.get('call_id')==event.get('call_id') and index>0):
                raise ValueError('hosted_tool_retry_marker')
            prior=events[index-1]
            if prior['event_type']!='tool.failed' or prior.get('call_id')!=event.get('call_id'):
                raise ValueError('hosted_tool_retry_failure')
            starts=[row for row in events[:index] if row['event_type']=='tool.started' and row.get('call_id')==event.get('call_id')]
            following_index=next((i for i in range(index+1,len(events)) if events[i]['event_type']=='tool.started'),None)
            following=None if following_index is None else events[following_index]
            if len(starts)!=1 or following is None or following.get('call_id')==event.get('call_id'):
                raise ValueError('hosted_tool_retry_link')
            if following['data']['retry_index']!=1 or any(starts[0]['data'][key]!=following['data'][key] for key in ('tool_id','arguments')):
                raise ValueError('hosted_tool_retry_payload')
            if starts[0]['data']['retry_index']!=0 or following_index in linked_retries:
                raise ValueError('hosted_tool_retry_link')
            linked_retries.add(following_index)
            tool_retries+=1
        observed_retries={i for i,event in enumerate(events) if event['event_type']=='tool.started' and event['data']['retry_index']!=0}
        if observed_retries!=linked_retries:
            raise ValueError('hosted_tool_retry_unmarked')
    if model_retries+tool_retries != bundle['result']['agent_result']['counts']['retries']:
        raise ValueError('hosted_global_retries')
    if bundle['schema_version'] == 2:
        join_selection(bundle, [row for row in rows if row['stream_id'] in agent_ids])
    return True


def join_selection(bundle, agent_rows):
    """A pinned run writes a v3-only agent stream whose selection matches its pin.

    The selection trace exists exactly when the selector succeeded, i.e. when
    the stream carries its one retrieval.completed event.
    """
    if any(row['schema_version'] != 3 for row in agent_rows):
        raise ValueError('hosted_pinned_stream_version')
    request, trace = bundle['request'], bundle['selection_trace']
    pin = request['retrieval']
    selections = [row['data'] for row in agent_rows if row['event_type'] == 'retrieval.completed']
    if len(selections) > 1 or (trace is None) != (not selections):
        raise ValueError('hosted_selection_trace')
    for data in selections:
        if (data['strategy'], data['exposure'], data['catalog_size'], data['k'], data['index_sha256'], data['embedder_config_sha256']) != (
                request['strategy'], pin['exposure'], pin['catalog_size'], pin['k'], pin['index_sha256'], pin['embedder_config_sha256']):
            raise ValueError('hosted_selection_pin')
        if data['exposed_tool_ids'] != trace['exposed_ids']:
            raise ValueError('hosted_selection_trace')


def collect_hosted_bundle(output, *, invocation, launch, ledger_before, ledger_reserved, core_streams):
    """Missing AgentResult is an error, never an invented failed/success result."""
    agent = read_json(output,'result.json','AgentResult')
    result = read_json(output,'hosted-result.json','HostedResult')
    if result['agent_result'] != agent: raise ValueError('hosted_agent_result_binding')
    calls = read_jsonl(output,'hosted-calls.jsonl','HostedCall')
    trace = dict(schema_version=1,records=read_jsonl(output,'hosted-events.jsonl',None))
    bundle = dict(schema_version=1,invocation=deepcopy(invocation),config=invocation['config'],
                  admission=invocation['admission'],request=invocation['request'],launch=deepcopy(launch),
                  calls=calls,trace=trace,result=result,ledger_before=deepcopy(ledger_before),
                  ledger_reserved=deepcopy(ledger_reserved),ledger_after=settlement_snapshot(ledger_reserved,calls,result))
    if invocation['schema_version'] == 2:
        from contracts.retrieval_validate import validate as validate_retrieval
        try:
            selection = read_json(output,'selection-trace.json','SelectionTrace',validate_retrieval)
        except FileNotFoundError:
            selection = None
        bundle.update(schema_version=2,selection_trace=selection)
    validate('HostedBundle',bundle)
    join_core(bundle,core_streams)
    return bundle


def hosted_metrics(bundle):
    validate('HostedBundle',bundle)
    usage = bundle['result']['usage']
    costs = [row['cost_nano_usd'] for row in usage]
    exact = sum(value for value in costs if value is not None)
    result = dict(schema_version=1,model_calls=len(usage),failed_model_calls=sum(row['status']!='success' for row in usage),
                  retries=sum(call['transient_retry'] for call in bundle['calls']),
                  cost_nano_usd=None if any(v is None for v in costs) else exact,
                  known_cost_nano_usd=exact,missing_cost_calls=sum(v is None for v in costs),
                  cost_usd=None if any(v is None for v in costs) else exact/1_000_000_000,
                  cost_usd_scope='presentation_only',trace_complete=bundle['result']['trace_complete'])
    for field in TOKEN_FIELDS:
        values = [row[field] for row in usage]
        result[field] = None if any(v is None for v in values) else sum(values)
        result['known_'+field] = sum(v for v in values if v is not None)
        result['missing_'+field+'_calls'] = sum(v is None for v in values)
    records = bundle['trace']['records']
    by_request = {}
    for row in records: by_request.setdefault(row['request_id'],{})[row['phase']]=row['elapsed_ms']
    durations = [p['settled']-p['dispatched'] for p in by_request.values() if 'settled' in p and 'dispatched' in p]
    result['request_wall_ms'] = sum(durations) if len(durations)==len(usage) else None
    if bundle['schema_version'] == 2:
        result.update(strategy=bundle['request']['strategy'],retrieval=deepcopy(bundle['request']['retrieval']),
                      selection_complete=bundle['selection_trace'] is not None)
    return result


# Request catalog identity per served size (T033). The ten-tool contract catalog
# is canonical_hash(CATALOG); scaled catalogs are the hash-pinned served
# manifests (internal/catalog/served), which the agent compares exactly.
SCALED_REQUEST_CATALOGS = {
    100: ('billing-scaled-100', '5a8fadd425cb66c75785cc179d51f72bf48e9bf13b9dbc64b2b632c95ba3ee53'),
    1000: ('billing-scaled-1000', '434f2f926c197680ffc5632d16291ec579c1a3b80ede184dcea38eae2ad6ca66'),
}


# T049 catalog family 2 (catalog/scaled-v2, protocol mcpbench-retrieval-v2):
# every size, 10 included, is a hash-pinned served catalog whose real tools carry
# the v2 description overlay. Family 1 above is unchanged.
V2_REQUEST_CATALOGS = {
    10: ('billing-breadth-10', '5523abbd497b910922bc2124ce3ae26593b55a53f1ac0729e3ab5d98559352b4'),
    100: ('billing-breadth-100', '9c7d05cd9705c5d4f9d863935c0ac12a3d4f07d9f1b39d4c693cfeeb3833dc94'),
    1000: ('billing-breadth-1000', 'a612741118a09ad39faf0ef34c60100c9cd2298b46f627a2e89f0840c6d7de01'),
}


def catalog_family_of(catalog_id):
    """Served catalog family ('1' or '2') a request catalog_id names."""
    return '2' if any(catalog_id == cid for cid, _ in V2_REQUEST_CATALOGS.values()) else '1'


def request_catalog(size=10, family='1'):
    """(catalog_id, catalog_hash) an agent request for this served size must carry."""
    if family == '2':
        if size not in V2_REQUEST_CATALOGS:
            raise ValueError('hosted_catalog_size')
        return V2_REQUEST_CATALOGS[size]
    if family != '1':
        raise ValueError('hosted_catalog_family')
    if size == 10:
        from contracts.validate import CATALOG
        return 'billing-baseline', canonical_hash(CATALOG)
    if size not in SCALED_REQUEST_CATALOGS:
        raise ValueError('hosted_catalog_size')
    return SCALED_REQUEST_CATALOGS[size]


def join_evaluation(evaluation, bundle, streams, *, settlement_verified=False):
    """Preserve database/answer/task outcome; hosted validity is only a conjunct.

    Agent-reported costs are unverified observations (cost basis says so until
    host proof). Host-verified settlement (T044 provider proof, live or late
    via reconciliation) is enforced by the export, the single comparison
    authority, so a settlement delayed by a lagging generation record (BUG-063)
    can still be proven after the attempt without rewriting this evaluation.
    """
    result = deepcopy(evaluation)
    eligible, metrics = False, None
    try:
        join_core(bundle,streams)
        eligible = bool(bundle['result']['comparison_valid'] and bundle['result']['trace_complete'])
        metrics = hosted_metrics(bundle)
    except (ValueError,KeyError,TypeError):
        pass
    result['comparison_valid'] = bool(result['comparison_valid'] and eligible)
    result['artifact_complete'] = bool(result['artifact_complete'] and metrics is not None and bundle['result']['trace_complete'])
    if result.get('overall_status')=='passed' and not result['comparison_valid']:
        result['overall_status']='failed'
    if metrics is not None:
        target=result['metrics']
        basis = ('host-verified provider nanoUSD (presentation projection)' if settlement_verified is True
                 else 'agent-reported unverified nanoUSD (presentation projection)')
        target.update(cost_usd=metrics['cost_usd'],cost_basis=basis if metrics['cost_usd'] is not None else None)
        # Existing metric names describe prompt/output only; subsets stay separate.
        for old,new in [('prompt_tokens','prompt_tokens'),('output_tokens','completion_tokens')]:
            if old in target: target[old]=metrics[new]
        target['known_prompt_tokens']=metrics['known_prompt_tokens']
        target['known_output_tokens']=metrics['known_completion_tokens']
        target['missing_token_components']=metrics['missing_prompt_tokens_calls']+metrics['missing_completion_tokens_calls']
    return result,metrics
