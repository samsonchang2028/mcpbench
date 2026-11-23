#!/usr/bin/env python3
"""Reviewed reconciliation of a held grant whose model response was lost.

When a dispatched request's reply is lost there is no generation id, so the
generation-record verifier cannot run. The remaining provider-side proof is the
dedicated key's cumulative usage. This settles the last grant only if:
  * it is held 'unknown' with no generation ids,
  * its attempt ended at least MIN_AGE_S ago (provider usage lag),
  * three host-fetched /api/v1/key readings, INTERVAL_S apart, are identical,
  * usage - prior settled total lies within [0, granted].
The grant settles at exactly that delta. Fetched bodies and a proof record are
kept in the plan's evidence root. Admission receipts already enforce a dedicated
key with no other consumers, so the delta is attributable to this grant.

usage: reconcile_lost.py <run_root>
"""
import hashlib
import json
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
    attempt = Path(plan['artifacts_parent']) / plan['planned_run']['run_id'] if 'planned_run' in plan else \
        next((run_root / 'attempts').glob('run-*'))
    result = attempt / 'agent-output/transport/hosted-result.json'
    usage = json.loads(result.read_text())['usage']
    if not usage or any(u['generation_id'] is not None for u in usage) or not any(u['status'] == 'unknown' for u in usage):
        raise SystemExit('not a lost-response attempt; use reconcile_attempt.py')
    age = time.time() - result.stat().st_mtime
    if age < MIN_AGE_S:
        raise SystemExit(f'attempt ended {int(age)} s ago; wait at least {MIN_AGE_S} s for provider usage')
    fetch = OpenRouterFetch(Path(plan['key_source_root']) / plan['key_file'])
    directory = EvidenceStore(plan['evidence_root']).collection('lost-' + secrets.token_hex(12))
    with HostedLedger.open(Path(plan['ledger_root']), key_ref=plan['key_ref']) as ledger:
        current = ledger.snapshot()
        grant = current['grants'][-1]
        if grant['state'] != 'unknown' or grant['generation_ids'] or grant['run_id'] != plan.get('planned_run', {}).get('run_id', grant['run_id']):
            raise SystemExit('last grant is not this attempt\'s held lost-response grant')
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
        if len(values) != 1:
            raise SystemExit('key usage still changing; ledger untouched')
        delta = values.pop() - prior
        if not 0 <= delta <= grant['granted_nano_usd']:
            raise SystemExit('key usage outside [prior, prior + grant]; ledger untouched')
        record = dict(schema_version=1, kind='mcpbench.hosted-lost-response-proof', grant_id=grant['grant_id'],
                      request_ids=grant['request_ids'], prior_settled_nano_usd=prior, settled_nano_usd=delta,
                      attempt_age_s=int(age), readings=readings)
        _write_new(directory / 'proof.json', canonical_bytes(record))
        after = ledger.reconcile_lost(grant['grant_id'], delta, canonical_hash(record))
        print(json.dumps(dict(state=after['grants'][-1]['state'], settled_nano_usd=delta, ledger_hash=canonical_hash(after),
                              proof_sha256=canonical_hash(record)), indent=1))
    return 0


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
