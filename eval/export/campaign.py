"""Campaign attempt export, schema v2 (T034/T037).

One row per planned attempt of a frozen campaign (or pilot) manifest. Rows are
the v1 export rows (`eval.export.export.build_row`, unchanged semantics: every
null has a reason, comparison validity requires host-verified settlement live or
late, frozen-settings match and verified routing) plus five analysis columns:

  catalog_size, k, repetition_index     from the frozen manifest
  required_tools_total                  len(task.required_tool_ids)
  required_tools_exposed                required tools among the agent's trusted
                                        retrieval.completed exposed_tool_ids

Stdlib only plus the repository's contract helpers. Never overwrites an export.

  python -m eval.export.campaign --manifest M.json --artifacts <runs-parent> --out DIR
"""
import argparse
import json
import sys
from pathlib import Path

from contracts.validate import canonical_hash, load_bytes, load_file
from eval.export import export as v1
from eval.fixtures.heldout import task_path
from eval.runner.artifacts import Artifacts, ArtifactError
from eval.runner.hosted import contains_key_material

EXPORT_SCHEMA_VERSION = 2
FROZEN_CONFIG_HASH = 'b823f5a5c361a8ea4b99099692af7d75165753fffa26308b6899c6a9b0d1f911'
STRATEGIES = ('full_context', 'semantic_top_k', 'hybrid', 'hierarchical')  # frozen protocol order
EXTRA_COLUMNS = ('catalog_size', 'k', 'repetition_index', 'required_tools_total', 'required_tools_exposed')
COLUMN_NAMES = tuple(v1.COLUMN_NAMES) + EXTRA_COLUMNS
CSV_NAME, JSON_NAME = 'attempts.v2.csv', 'attempts.v2.json'


class CampaignExportError(ValueError):
    """Fixed code; artifact content is never echoed."""


def _require(ok, code):
    if not ok:
        raise CampaignExportError(code)


def _row_plan(manifest, manifest_hash, attempt):
    """The single-row plan view build_row expects (identity and frozen settings)."""
    return dict(plan_id=manifest['campaign_id'] if 'campaign_id' in manifest else manifest['pilot_id'],
                task_id=attempt['task_id'], strategy=attempt['strategy'], model_id=manifest['model_id'],
                provider_slug=manifest['provider_slug'],
                hosted_config_hash=manifest.get('hosted_config_hash', FROZEN_CONFIG_HASH))


def _exposed(root, run_id):
    """exposed_tool_ids from the agent's one retrieval.completed event, or a null reason."""
    try:
        files = Artifacts(root / run_id / 'evaluator')
        events = files.read_jsonl('events/agent.jsonl')
    except (FileNotFoundError, ArtifactError, ValueError, OSError):
        return None, 'trace_unavailable'
    done = [e for e in events if e.get('event_type') == 'retrieval.completed']
    if len(done) != 1:
        return None, 'no_selection'
    ids = done[0]['data'].get('exposed_tool_ids')
    return (ids, None) if isinstance(ids, list) else (None, 'no_selection')


def build_rows(manifest, manifest_hash, artifacts_root):
    root = Path(artifacts_root)
    Artifacts(root)  # owner-only, symlink-free trusted parent
    rows = []
    for attempt in manifest['attempts']:
        plan = _row_plan(manifest, manifest_hash, attempt)
        row = v1.build_row(plan, manifest_hash, attempt,
                           v1.read_attempt(root, attempt['run_id'], attempt['attempt_id']), strategies=STRATEGIES)
        row['export_schema_version'] = EXPORT_SCHEMA_VERSION
        task = load_file(task_path(attempt['task_id']))
        required = list(task['required_tool_ids'])
        row.update(catalog_size=attempt['catalog_size'], k=attempt['k'] if 'k' in attempt else attempt['selection']['k'],
                   repetition_index=attempt['repetition'], required_tools_total=len(required))
        reasons = row['null_reasons']
        if row['k'] is None:
            reasons['k'] = 'not_applicable'
        exposed, why = _exposed(root, attempt['run_id'])
        if exposed is None:
            row['required_tools_exposed'] = None
            reasons['required_tools_exposed'] = why
        else:
            row['required_tools_exposed'] = sum(t in exposed for t in required)
        _require(set(row) == set(COLUMN_NAMES), 'export_columns')
        rows.append(row)
    return rows


def summary(rows):
    """Derived only from rows (never authoritative; analysis recomputes)."""
    def count(f):
        return sum(1 for r in rows if f(r))
    known = sum(r['known_cost_nano_usd'] or 0 for r in rows)
    return dict(schema_version=EXPORT_SCHEMA_VERSION, rows=len(rows),
                record_status={s: count(lambda r, s=s: r['record_status'] == s) for s in v1.RECORD_STATUS},
                comparison_valid=count(lambda r: r['comparison_valid']),
                comparison_valid_successes=count(lambda r: r['comparison_valid'] and r['task_success'] is True),
                settlement_verified=count(lambda r: r['settlement_verified'] is True),
                known_cost_nano_usd=known, known_cost_usd=v1.nano_to_usd(known))


def write(out_dir, rows, manifest, manifest_hash):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    saved = v1.COLUMN_NAMES
    try:
        v1.COLUMN_NAMES = COLUMN_NAMES  # csv_text iterates the module's column list
        csv_text = v1.csv_text(rows)
    finally:
        v1.COLUMN_NAMES = saved
    doc = dict(schema_version=EXPORT_SCHEMA_VERSION, kind=v1.EXPORT_KIND, plan_id=rows[0]['plan_id'] if rows else None,
               plan_hash=manifest_hash, columns=list(COLUMN_NAMES), rows=rows, summary=summary(rows), unplanned_run_ids=[])
    payloads = {CSV_NAME: csv_text, JSON_NAME: json.dumps(doc, indent=2, sort_keys=True, allow_nan=False) + '\n'}
    for text in payloads.values():
        _require(not contains_key_material(text.encode()), 'export_key_material')
    _require(not any((out / n).exists() for n in payloads), 'export_exists')
    for name, text in payloads.items():
        (out / name).write_text(text)
    return [str(out / n) for n in payloads]


def main(argv=None):
    ap = argparse.ArgumentParser(prog='python -m eval.export.campaign')
    ap.add_argument('--manifest', required=True)
    ap.add_argument('--artifacts', required=True)
    ap.add_argument('--out', required=True)
    args = ap.parse_args(argv)
    try:
        manifest = load_bytes(Path(args.manifest).read_bytes())
        _require(manifest.get('kind') in ('mcpbench.campaign-manifest', 'mcpbench.pilot-manifest'), 'manifest_kind')
        digest = canonical_hash(manifest)
        rows = build_rows(manifest, digest, args.artifacts)
        paths = write(args.out, rows, manifest, digest)
    except (CampaignExportError, v1.ExportError) as error:
        print(json.dumps(dict(error=str(error))), file=sys.stderr)
        return 2
    print(json.dumps(dict(plan_hash=digest, rows=len(rows), files=paths)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
