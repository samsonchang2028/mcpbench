#!/usr/bin/env python3
"""Reviewed zero settlement of a reservation whose agent never started (BUG-077).

If the agent exits before it creates its model client (e.g. the invocation
freshness check rejects the request), settlement never runs and the grant stays
'reserved' with no request ids. This settles it at exactly zero only if:
  * the last grant is this attempt's, 'reserved', with no request/generation ids,
  * the agent exited non-zero and its output directory is empty (no events,
    calls or result were written, so no model client existed),
  * the attempt ended at least MIN_AGE_S ago (provider usage lag),
  * three host-fetched /api/v1/key readings, INTERVAL_S apart, are identical and
    equal to the prior settled total.
Fetched bodies and a proof record are kept in the plan's evidence root.

usage: reconcile_unstarted.py <run_root>
"""
import hashlib
import json
import os
import secrets
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from contracts.validate import canonical_bytes, canonical_hash  # noqa: E402
from launcher.hosted_evidence import EvidenceStore, OpenRouterFetch, _parse, _write_new, load_plan, nano_ceil  # noqa: E402
from launcher.hosted_ledger import HostedLedger  # noqa: E402

MIN_AGE_S, INTERVAL_S, READINGS = 600, 60, 3


def main(argv):
    if len(argv) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    run_root = Path(argv[0]).resolve()
    plan = load_plan(run_root / 'live-plan.json')
    if 'planned_run' not in plan:
        raise SystemExit('plan has no planned run')
    run_id = plan['planned_run']['run_id']
    attempt = Path(plan['artifacts_parent']) / run_id
    observation_file = attempt / 'journal/hosted-agent-observation.json'
    observation = json.loads(observation_file.read_text())
    if observation['run_id'] != run_id or observation['returncode'] in (0, None) or observation['termination'] != 'exited':
        raise SystemExit('agent did not exit with a failure; not an unstarted attempt')
    output = attempt / 'agent-output/transport'
    if not output.is_dir() or os.listdir(output):
        raise SystemExit('agent wrote output; use reconcile_attempt.py or reconcile_lost.py')
    age = time.time() - observation_file.stat().st_mtime
    if age < MIN_AGE_S:
        raise SystemExit(f'attempt ended {int(age)} s ago; wait at least {MIN_AGE_S} s for provider usage')
    fetch = OpenRouterFetch(Path(plan['key_source_root']) / plan['key_file'])
    directory = EvidenceStore(plan['evidence_root']).collection('unstarted-' + secrets.token_hex(12))
    with HostedLedger.open(Path(plan['ledger_root']), key_ref=plan['key_ref']) as ledger:
        current = ledger.snapshot()
        grant = current['grants'][-1]
        if grant['state'] != 'reserved' or grant['run_id'] != run_id or grant['request_ids'] or grant['generation_ids']:
            raise SystemExit("last grant is not this attempt's unstarted reservation")
        prior = sum(g['settled_nano_usd'] for g in current['grants'][:-1])
        readings = []
        for i in range(READINGS):
            if i:
                time.sleep(INTERVAL_S)
            status, body, peer = fetch('/api/v1/key')
            if status != 200:
                raise SystemExit('key usage unavailable; ledger untouched')
            _write_new(directory / f'key-{i:02d}.body', body)
            readings.append(dict(file=f'key-{i:02d}.body', sha256=hashlib.sha256(body).hexdigest(), tls_peer_sha256=peer,
                                 usage_nano_usd=nano_ceil(_parse(body)['usage'], exact=False)))
        values = {r['usage_nano_usd'] for r in readings}
        if values != {prior}:
            raise SystemExit('key usage differs from prior settled total; ledger untouched')
        record = dict(schema_version=1, kind='mcpbench.hosted-unstarted-proof', grant_id=grant['grant_id'], run_id=run_id,
                      agent_returncode=observation['returncode'], agent_output_entries=0,
                      prior_settled_nano_usd=prior, settled_nano_usd=0, attempt_age_s=int(age), readings=readings)
        _write_new(directory / 'proof.json', canonical_bytes(record))
        after = ledger.reconcile_unstarted(grant['grant_id'], canonical_hash(record))
        print(json.dumps(dict(state=after['grants'][-1]['state'], settled_nano_usd=0, ledger_hash=canonical_hash(after),
                              proof_sha256=canonical_hash(record)), indent=1))
    return 0


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
