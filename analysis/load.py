"""Load and verify attempt exports and the frozen retrieval protocol.

Only rows are used. The export's `summary` block is never read: every table is
recomputed from rows. Unknown or mixed schema versions, unknown columns, plan
hash disagreements, duplicate attempts and out-of-protocol values are refused.
"""
import hashlib
import json
import math
import re
from pathlib import Path

EXPORT_KIND = 'mcpbench.attempt-export'
PROTOCOL_KIND = 'mcpbench.retrieval-protocol'
# contracts/manifest.json -> retrieval_v1/v2.protocol_sha256 (file bytes). v2: campaign T051.
PROTOCOL_SHA256 = {'mcpbench-retrieval-v1': 'b103edbf88fbf587ff23365969ea9be2d48089f36de3bb309c807b78c69e2445',
                   'mcpbench-retrieval-v2': '89ea0461080b02a526bcf359a05683b6881b454916915d188faeb01450bca574'}

V1_COLUMNS = (
    'export_schema_version', 'plan_id', 'plan_hash', 'planned_order_index', 'run_id', 'attempt_id', 'task_id',
    'strategy', 'record_status', 'agent_status', 'model_id', 'provider_slug', 'observed_model_id',
    'observed_provider_slug', 'routing_verified', 'hosted_config_hash', 'routing_hash', 'plan_config_match',
    'evaluator_config_hash', 'task_hash', 'fixture_hash', 'catalog_hash', 'task_success', 'db_oracle_pass',
    'answer_pass', 'overall_status', 'comparison_valid', 'comparison_invalid_reason', 'settlement_verified',
    'artifact_complete', 'trace_complete', 'quarantined', 'task_wall_ms', 'lifecycle_wall_ms', 'post_agent_ms',
    'model_request_wall_ms', 'tool_client_ms', 'mcp_server_ms', 'db_ms', 'model_calls', 'failed_model_calls',
    'tool_calls', 'retries', 'model_retries', 'prompt_tokens', 'completion_tokens', 'reasoning_tokens',
    'cached_tokens', 'cache_write_tokens', 'total_tokens', 'known_prompt_tokens', 'known_completion_tokens',
    'tokens_complete', 'cost_nano_usd', 'known_cost_nano_usd', 'cost_usd', 'cost_complete', 'cost_basis',
    'currency', 'failure_stage', 'failure_code', 'failure_count', 'null_reasons')

# Known export schemas. v1 (T045 offline build) is single-strategy full_context
# and has no catalog-size, k, repetition or required-tool exposure columns.
# v2 (T034/T037 campaign export, eval/export/campaign.py): v1 columns plus the
# catalog_size, k, repetition_index and required-tool exposure columns, all four
# frozen-protocol strategies.
V2_COLUMNS = V1_COLUMNS + ('catalog_size', 'k', 'repetition_index', 'required_tools_total', 'required_tools_exposed')
SCHEMAS = {1: dict(columns=V1_COLUMNS, strategies=('full_context',)),
           2: dict(columns=V2_COLUMNS, strategies=('full_context', 'semantic_top_k', 'hybrid', 'hierarchical'))}

SHA = re.compile(r'^[0-9a-f]{64}$')
IDENT = re.compile(r'^[a-z][a-z0-9-]{0,63}$')
CODE = re.compile(r'^[a-z][a-z0-9_]{0,63}$')
RECORD_STATUS = ('complete', 'incomplete', 'quarantined', 'missing', 'unreadable')
AGENT_STATUS = ('completed', 'failed', 'timeout', 'interrupted', 'not_started')

LATENCY_COLUMNS = ('task_wall_ms', 'lifecycle_wall_ms', 'post_agent_ms', 'model_request_wall_ms',
                   'tool_client_ms', 'mcp_server_ms', 'db_ms')
TOKEN_COLUMNS = ('prompt_tokens', 'completion_tokens', 'reasoning_tokens', 'cached_tokens',
                 'cache_write_tokens', 'total_tokens', 'known_prompt_tokens', 'known_completion_tokens')
INT_COLUMNS = TOKEN_COLUMNS + ('planned_order_index', 'model_calls', 'failed_model_calls', 'tool_calls',
                               'retries', 'model_retries', 'cost_nano_usd', 'known_cost_nano_usd',
                               'failure_count', 'export_schema_version')
BOOL_COLUMNS = ('task_success', 'comparison_valid', 'tokens_complete', 'cost_complete', 'artifact_complete')
NOT_NULL = ('export_schema_version', 'plan_id', 'plan_hash', 'planned_order_index', 'run_id', 'attempt_id',
            'task_id', 'strategy', 'record_status', 'model_id', 'provider_slug', 'comparison_valid',
            'tokens_complete', 'cost_complete', 'currency', 'failure_count', 'null_reasons')
# Optional analysis dimensions; read only if a registered schema declares them.
DIMENSION_COLUMNS = ('catalog_size', 'k', 'repetition_index')
COVERAGE_COLUMNS = ('required_tools_total', 'required_tools_exposed')


class AnalysisError(Exception):
    """Fixed, content-free error code (input values are never echoed)."""


def _require(ok, code):
    if not ok:
        raise AnalysisError(code)


def sha256_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def canonical_hash(value):
    """Same bytes as contracts.validate.canonical_hash (sorted, compact, UTF-8)."""
    def no_floats(item):
        _require(not isinstance(item, float), 'plan_float')
        if isinstance(item, dict):
            for child in item.values():
                no_floats(child)
        elif isinstance(item, list):
            for child in item:
                no_floats(child)
    no_floats(value)
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False,
                                     allow_nan=False).encode('utf-8')).hexdigest()


def _json(path, code):
    try:
        data = Path(path).read_bytes()
        return data, json.loads(data.decode('utf-8'), parse_constant=lambda _: _require(False, code))
    except (OSError, UnicodeDecodeError, ValueError):
        raise AnalysisError(code) from None


def load_protocol(path):
    data, protocol = _json(path, 'protocol_unreadable')
    _require(isinstance(protocol, dict) and protocol.get('kind') == PROTOCOL_KIND
             and protocol.get('schema_version') == 1, 'protocol_kind')
    expected = PROTOCOL_SHA256.get(protocol.get('protocol_id'))
    digest = hashlib.sha256(data).hexdigest()
    _require(expected is not None and digest == expected, 'protocol_hash')
    return dict(protocol_id=protocol['protocol_id'], sha256=digest, file=Path(path).name,
                strategies=tuple(protocol['strategies']), ranked=tuple(protocol['k']['applies_to']),
                k_grid=tuple(protocol['k']['grid']), k_primary=protocol['k']['primary'],
                catalog_sizes=tuple(protocol['catalogs']['sizes']))


def _check_row(row, columns, schema, protocol):
    _require(isinstance(row, dict) and tuple(sorted(row)) == tuple(sorted(columns)), 'row_columns')
    for name in NOT_NULL:
        _require(row[name] is not None, 'row_null')
    for name in INT_COLUMNS + tuple(c for c in DIMENSION_COLUMNS + COVERAGE_COLUMNS if c in row):
        _require(row[name] is None or (type(row[name]) is int and row[name] >= 0), 'row_integer')
    for name in BOOL_COLUMNS:
        _require(row[name] is None or type(row[name]) is bool, 'row_boolean')
    for name in LATENCY_COLUMNS:
        v = row[name]
        _require(v is None or (type(v) in (int, float) and math.isfinite(v) and v >= 0), 'row_number')
    _require(SHA.match(row['plan_hash']) and IDENT.match(row['plan_id']), 'row_identity')
    _require(isinstance(row['task_id'], str) and IDENT.match(row['task_id']), 'row_identity')
    _require(row['strategy'] in protocol['strategies'] and row['strategy'] in schema['strategies'], 'row_strategy')
    _require(row['record_status'] in RECORD_STATUS, 'row_enum')
    _require(row['agent_status'] is None or row['agent_status'] in AGENT_STATUS, 'row_enum')
    _require(row['currency'] == 'USD', 'row_currency')
    for name in ('failure_code', 'failure_stage', 'comparison_invalid_reason'):
        _require(row[name] is None or (isinstance(row[name], str) and CODE.match(row[name])), 'row_enum')
    _require(isinstance(row['null_reasons'], dict) and all(
        k in columns and isinstance(v, str) and CODE.match(v) for k, v in row['null_reasons'].items()),
        'row_null_reasons')
    _require(row['comparison_valid'] is (row['comparison_invalid_reason'] is None), 'row_validity')
    # A comparison-valid row must carry the evaluator's verdict.
    _require(not row['comparison_valid'] or row['task_success'] is not None, 'row_validity')
    if 'catalog_size' in row and row['catalog_size'] is not None:
        _require(row['catalog_size'] in protocol['catalog_sizes'], 'row_catalog_size')
    if 'k' in row:
        if row['strategy'] in protocol['ranked']:
            _require(row['k'] in protocol['k_grid'], 'row_k')
        else:
            _require(row['k'] is None, 'row_k')


def load_export(path, protocol):
    """Returns (file_record, rows). Rows gain analysis-only keys prefixed with '_'."""
    data, doc = _json(path, 'export_unreadable')
    _require(isinstance(doc, dict) and doc.get('kind') == EXPORT_KIND, 'export_kind')
    version = doc.get('schema_version')
    _require(type(version) is int and version in SCHEMAS, 'export_schema_version')
    schema = SCHEMAS[version]
    _require(tuple(doc.get('columns', ())) == schema['columns'], 'export_columns')
    plan_hash, plan_id = doc.get('plan_hash'), doc.get('plan_id')
    _require(isinstance(plan_hash, str) and SHA.match(plan_hash) and isinstance(plan_id, str), 'export_plan')
    rows = doc.get('rows')
    _require(isinstance(rows, list) and rows, 'export_rows')
    for row in rows:
        _check_row(row, schema['columns'], schema, protocol)
        _require(row['export_schema_version'] == version, 'export_schema_version')
        _require(row['plan_hash'] == plan_hash and row['plan_id'] == plan_id, 'export_plan_hash')
    # Every planned attempt is a row: order indexes are exactly 1..n.
    orders = sorted(r['planned_order_index'] for r in rows)
    _require(orders == list(range(1, len(rows) + 1)), 'export_planned_order')
    record = dict(file=Path(path).name, sha256=hashlib.sha256(data).hexdigest(), schema_version=version,
                  plan_id=plan_id, plan_hash=plan_hash, rows=len(rows))
    return record, schema, rows


def _derive_repetitions(rows, explicit):
    """repetition_index from the export when present, else the planned-order rank per (plan, task)."""
    if explicit:
        for r in rows:
            _require(type(r['repetition_index']) is int and r['repetition_index'] >= 1, 'row_repetition')
            r['_repetition'] = r['repetition_index']
        return 'export_repetition_index'
    by_task = {}
    for r in sorted(rows, key=lambda r: (r['plan_hash'], r['task_id'], r['planned_order_index'])):
        key = (r['plan_hash'], r['task_id'])
        by_task[key] = by_task.get(key, 0) + 1
        r['_repetition'] = by_task[key]
    return 'derived_planned_order_rank_within_plan_and_task'


def load_inputs(export_paths, protocol_path, plan_paths=()):
    protocol = load_protocol(protocol_path)
    _require(export_paths, 'no_exports')
    files, all_rows, versions = [], [], set()
    for path in export_paths:
        record, schema, rows = load_export(path, protocol)
        versions.add(record['schema_version'])
        files.append(record)
        all_rows.extend(rows)
    _require(len(versions) == 1, 'export_mixed_versions')
    _require(len({f['sha256'] for f in files}) == len(files), 'export_duplicate_file')
    _require(len({f['plan_hash'] for f in files}) == len(files), 'export_duplicate_plan')
    _require(len({f['plan_id'] for f in files}) == len(files), 'export_duplicate_plan')
    _require(len({r['run_id'] for r in all_rows}) == len(all_rows), 'export_duplicate_attempt')
    _require(len({r['attempt_id'] for r in all_rows}) == len(all_rows), 'export_duplicate_attempt')
    # One cohort: same model and provider for every strategy.
    _require(len({(r['model_id'], r['provider_slug']) for r in all_rows}) == 1, 'export_cohort_mismatch')
    for path in plan_paths:
        _, plan = _json(path, 'plan_unreadable')
        digest = canonical_hash(plan)
        match = [f for f in files if f['plan_hash'] == digest]
        _require(len(match) == 1 and isinstance(plan, dict) and plan.get('plan_id') == match[0]['plan_id'],
                 'plan_hash_mismatch')
        match[0]['plan_verified'] = True
    for f in files:
        f.setdefault('plan_verified', False)
    columns = set(all_rows[0])
    for r in all_rows:
        r['_catalog_size'] = r['catalog_size'] if 'catalog_size' in columns and r['catalog_size'] is not None \
            else 'unavailable'
        if r['strategy'] in protocol['ranked']:
            r['_k'] = r['k'] if 'k' in columns else 'unavailable'
        else:
            r['_k'] = 'not_applicable'
    basis = _derive_repetitions(all_rows, 'repetition_index' in columns)
    keys = [(r['strategy'], r['_catalog_size'], r['_k'], r['task_id'], r['_repetition']) for r in all_rows]
    _require(len(set(keys)) == len(keys), 'export_duplicate_pairing_key')
    files.sort(key=lambda f: f['sha256'])
    return dict(protocol=protocol, files=files, rows=all_rows, schema_version=versions.pop(),
                columns=frozenset(columns), pairing_basis=basis)
