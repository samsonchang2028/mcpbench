#!/usr/bin/env python3
"""Build sanitized public T020 exports from an admitted attempt (no credential reads).

Reads only allowlisted public admission files plus private mapping receipts that
exclude capability bytes. Never opens auth.json or trace config with secrets.
"""
import argparse
import json
import re
from pathlib import Path

from contracts.validate import validate
from observability.jsonl import redact

ROOT = Path(__file__).resolve().parents[2]
LABELS = ('drafter', 'peer', 'reader', 'expired', 'sealed')
RUN_RE = re.compile(r'^=== RUN\s+(\S+)')


def _load(path, limit=1 << 20):
    raw = Path(path).read_bytes()
    if len(raw) > limit:
        raise ValueError(f'file too large: {path}')
    return json.loads(raw)


def _go_matrix(attempt_dir):
    rows = []
    for suite in ('drafter', 'reader'):
        path = attempt_dir / f'{suite}.go-test.txt'
        if not path.exists():
            continue
        text = path.read_text(errors='replace')
        if text.startswith('[redacted:'):
            rows.append(dict(suite=suite, redacted=True, cases=[]))
            continue
        cases = []
        for line in text.splitlines():
            m = RUN_RE.match(line.strip())
            if m:
                cases.append(m.group(1))
        rows.append(dict(suite=suite, redacted=False, cases=cases))
    return rows


def _mapping_receipts(private_sec):
    out = []
    for label in LABELS:
        block = dict(label=label)
        for kind in ('owned', 'prepared', 'activation', 'seal', 'settled', 'reset', 'cleaned'):
            path = private_sec / f'{label}.{kind}.json'
            if not path.exists():
                continue
            doc = _load(path)
            if kind == 'owned':
                block['identity'] = {k: doc[k] for k in ('run_id', 'attempt_id', 'fixture_id', 'label') if k in doc}
            else:
                block[kind] = redact({k: doc[k] for k in doc if k not in ('capability',)})
        out.append(block)
    return out


def _denial_events(private_root):
    events = []
    for trace in sorted(private_root.glob('service-*/mcp-output/trace/events.jsonl')):
        for line in trace.read_text().splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            validate('Event', row)
            if row.get('event_type') != 'tool.failed':
                continue
            failure = (row.get('data') or {}).get('failure') or {}
            if failure.get('code') != 'authorization_denied':
                continue
            events.append(redact({
                'source_run': trace.parents[2].name.replace('service-', ''),
                'run_id': row['run_id'],
                'attempt_id': row['attempt_id'],
                'event_type': row['event_type'],
                'tool_id': (row.get('data') or {}).get('tool_id'),
                'failure': {k: failure[k] for k in ('code', 'reason', 'disposition', 'stage', 'attribution')
                            if k in failure},
                'retryable': ((row.get('data') or {}).get('tool_result') or {}).get('error', {}).get('retryable'),
            }))
    return events


def build(attempt_dir, private_dir):
    attempt_dir = Path(attempt_dir)
    private_dir = Path(private_dir)
    sec = private_dir / 'security'
    require = attempt_dir / 'service-proof.json'
    doc = dict(
        schema_version=1,
        kind='mcpbench.t020-public-security-export',
        attempt=str(attempt_dir.name),
        service_boundary_proven=require.exists(),
        go_live_cases=_go_matrix(attempt_dir),
        mapping_receipts=_mapping_receipts(sec) if sec.is_dir() else [],
        reader_denial_events=_denial_events(private_dir) if private_dir.is_dir() else [],
    )
    validate_closed(doc)
    return doc


def validate_closed(doc):
    blob = json.dumps(doc, sort_keys=True)
    if any(token in blob.lower() for token in ('bearer ', 'pgpass', 'capability')):
        raise ValueError('public export contains forbidden tokens')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('attempt_dir', type=Path)
    parser.add_argument('private_dir', type=Path)
    parser.add_argument('-o', '--output', type=Path, required=True)
    args = parser.parse_args()
    out = build(args.attempt_dir, args.private_dir)
    args.output.write_text(json.dumps(out, indent=1, sort_keys=True) + '\n')
    print(json.dumps(dict(wrote=str(args.output), cases=len(out['go_live_cases']),
                          denials=len(out['reader_denial_events'])), sort_keys=True))


if __name__ == '__main__':
    main()