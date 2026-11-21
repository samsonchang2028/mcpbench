"""Assemble all tables and write deterministic CSV/JSON plus a manifest.

No timestamps, absolute paths or environment data are written, so a rerun on
the same inputs, seed and resample count is byte-identical. An existing output
directory is never reused or overwritten.
"""
import csv
import hashlib
import io
import json
from pathlib import Path

from . import paired, tables
from .load import LATENCY_COLUMNS, AnalysisError

ANALYSIS_VERSION = '1.0.0'
MANIFEST_KIND = 'mcpbench.analysis-manifest'
DEFAULT_SEED = 20261120
DEFAULT_RESAMPLES = 2000


def analyze(ctx, seed=DEFAULT_SEED, resamples=DEFAULT_RESAMPLES):
    if type(seed) is not int or seed < 0 or type(resamples) is not int or not 100 <= resamples <= 100_000:
        raise AnalysisError('analysis_parameters')
    groups = tables.group_rows(ctx)
    protocol, columns, version = ctx['protocol'], ctx['columns'], ctx['schema_version']
    return {
        'success': tables.success_table(groups),
        'missing': tables.missing_table(groups),
        'validity': tables.validity_table(groups),
        'coverage': tables.coverage_table(groups, columns, version),
        'latency': tables.latency_table(groups),
        'tokens': tables.tokens_table(groups),
        'cost': tables.cost_table(groups),
        'reliability': tables.reliability_table(groups),
        'unavailable': tables.unavailable_table(columns, version),
        'paired_success': paired.paired_success(groups, protocol, seed, resamples),
        'paired_latency': paired.paired_latency(groups, protocol, seed, resamples, LATENCY_COLUMNS),
        'paired_cost': paired.paired_cost(groups, protocol, seed, resamples),
    }


def _cell(value):
    if value is None:
        return ''
    if type(value) is bool:
        return 'true' if value else 'false'
    return str(value)


def _columns(rows):
    if not rows:
        return []
    return list(rows[0])


def csv_text(rows):
    out = io.StringIO()
    writer = csv.writer(out, lineterminator='\n')
    cols = _columns(rows)
    writer.writerow(cols)
    for row in rows:
        writer.writerow([_cell(row[c]) for c in cols])
    return out.getvalue()


def _dumps(value):
    return json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False) + '\n'


def render(ctx, results, seed=DEFAULT_SEED, resamples=DEFAULT_RESAMPLES):
    """Returns {file name: text} for every output, manifest last."""
    files, index = {}, {}
    for name in sorted(results):
        rows, notes = results[name]
        notes = list(notes) + [tables.NO_WINNER]
        body = dict(table=name, analysis_version=ANALYSIS_VERSION, columns=_columns(rows), rows=rows,
                    notes=notes, no_winner_claim=True)
        files[f'{name}.csv'] = csv_text(rows)
        files[f'{name}.json'] = _dumps(body)
        index[name] = dict(rows=len(rows), csv_sha256=hashlib.sha256(files[f'{name}.csv'].encode()).hexdigest(),
                           json_sha256=hashlib.sha256(files[f'{name}.json'].encode()).hexdigest())
    rows = ctx['rows']
    manifest = dict(
        kind=MANIFEST_KIND, analysis_version=ANALYSIS_VERSION, seed=seed, bootstrap_resamples=resamples,
        confidence='0.95', export_schema_version=ctx['schema_version'],
        inputs=[dict(f) for f in ctx['files']],
        protocol=dict(protocol_id=ctx['protocol']['protocol_id'], file=ctx['protocol']['file'],
                      sha256=ctx['protocol']['sha256']),
        pairing_basis=ctx['pairing_basis'],
        row_counts=dict(input_rows=len(rows), comparison_valid=sum(r['comparison_valid'] for r in rows),
                        comparison_invalid=sum(not r['comparison_valid'] for r in rows),
                        missing=sum(r['record_status'] in tables.MISSING_STATUS for r in rows)),
        tables=index, no_winner_claim=tables.NO_WINNER)
    files['manifest.json'] = _dumps(manifest)
    return files


def write_outputs(out_dir, files):
    out = Path(out_dir)
    try:
        out.mkdir(parents=True, exist_ok=False)
    except FileExistsError:
        raise AnalysisError('output_exists') from None
    paths = []
    for name in sorted(files, key=lambda n: (n == 'manifest.json', n)):
        with open(out / name, 'x', encoding='utf-8', newline='') as stream:
            stream.write(files[name])
        paths.append(out / name)
    return paths
