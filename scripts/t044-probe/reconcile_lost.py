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

--interrupted (BUG-085): the resource supervisor killed the launcher after the
request was dispatched but before settlement ran, so the grant is still
'reserved' with no recorded ids. Allowed only when no reply has a generation id
and no MCPBench-owned container remains; the amount proof is unchanged.

usage: reconcile_lost.py [--interrupted] <run_root>   (flag must come first)
"""
import hashlib
import json
import secrets
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from contracts.validate import canonical_bytes, canonical_hash  # noqa: E402
from launcher.hosted_evidence import EvidenceStore, OpenRouterFetch, _parse, _write_new, load_plan, nano_ceil  # noqa: E402
from launcher.hosted_ledger import HostedLedger  # noqa: E402

MIN_AGE_S, INTERVAL_S, READINGS = 600, 60, 3


def owned_containers():
    """Any remaining MCPBench-owned container (same query as hosted_runner.owned_cids)."""
    return subprocess.check_output(
        ['docker', 'ps', '-aq', '--filter', 'label=org.mcpbench.owner=mcpbench'], text=True).split()


def main(argv):
    interrupted = argv[:1] == ['--interrupted']
    argv = argv[1:] if interrupted else argv
    if len(argv) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    run_root = Path(argv[0]).resolve()
    plan = load_plan(run_root / 'live-plan.json')
    if interrupted and 'planned_run' not in plan:
        raise SystemExit('plan has no planned run')
    attempt = Path(plan['artifacts_parent']) / plan['planned_run']['run_id'] if 'planned_run' in plan else \
        next((run_root / 'attempts').glob('run-*'))
    result = attempt / 'agent-output/transport/hosted-result.json'
    usage = json.loads(result.read_text())['usage']
    if not usage or not any(u['status'] == 'unknown' and u['generation_id'] is None for u in usage):
        raise SystemExit('not a lost-response attempt; use reconcile_attempt.py')
    known = [u for u in usage if u['generation_id'] is not None]
    if interrupted and known:  # the ledger records request ids only in the proof for this path
        raise SystemExit('--interrupted is only for attempts with no generation ids')
    ended = result.stat().st_mtime
    if interrupted:
        # Same journal evidence as reconcile_unstarted --interrupted: no recorded agent exit.
        from reconcile_unstarted import termination_evidence
        _, journal_ended = termination_evidence(attempt, plan['planned_run']['run_id'], interrupted=True)
        ended = max(ended, journal_ended)
        if owned_containers():
            raise SystemExit('an MCPBench-owned container still exists; the agent may still be running')
    age = time.time() - ended
    if age < MIN_AGE_S:
        raise SystemExit(f'attempt ended {int(age)} s ago; wait at least {MIN_AGE_S} s for provider usage')
    fetch = OpenRouterFetch(Path(plan['key_source_root']) / plan['key_file'])
    directory = EvidenceStore(plan['evidence_root']).collection('lost-' + secrets.token_hex(12))
    with HostedLedger.open(Path(plan['ledger_root']), key_ref=plan['key_ref']) as ledger:
        current = ledger.snapshot()
        grant = current['grants'][-1]
        if grant['state'] != ('reserved' if interrupted else 'unknown') or grant['run_id'] != plan.get('planned_run', {}).get('run_id', grant['run_id']):
            raise SystemExit('last grant is not this attempt\'s held lost-response grant')
        prior = sum(g['settled_nano_usd'] for g in current['grants'][:-1])
        # Mixed attempt (BUG-073): verify every reply that has a generation record
        # exactly as GenerationSettlement does (identity, BYOK, endpoint pin, charge).
        from launcher.hosted_evidence import ENDPOINT_ID, endpoint_pin_path, final_endpoint
        config = json.loads((attempt / 'agent-input/transport/request.json').read_text())['config']
        pin = endpoint_pin_path(plan['ledger_root'], plan['model_id'], plan['provider_slug'])
        pinned = json.loads(pin.read_text())['endpoint_id'] if pin.exists() else None
        verified, lookups = 0, []
        for u in known:
            status, body, peer = fetch('/api/v1/generation?id=' + u['generation_id'])
            if status != 200:
                raise SystemExit('generation record unavailable; ledger untouched')
            data = _parse(body)
            name = 'generation-' + hashlib.sha256(u['generation_id'].encode()).hexdigest()[:32] + '.body'
            _write_new(directory / name, body)
            if (data.get('id') != u['generation_id'] or data.get('model') != plan['model_id'] or data.get('is_byok') is not False
                    or data.get('provider_name') != config['provider_display_name']):
                raise SystemExit('generation identity mismatch; ledger untouched')
            endpoint = final_endpoint(data, config['provider_display_name'])
            if pinned is not None and endpoint != pinned:
                raise SystemExit('endpoint pin mismatch; ledger untouched')
            charged = nano_ceil(data['total_cost'])
            if charged != u['cost_nano_usd']:
                raise SystemExit('generation charge mismatch; ledger untouched')
            verified += charged
            lookups.append(dict(generation_id=u['generation_id'], file=name, sha256=hashlib.sha256(body).hexdigest(),
                                tls_peer_sha256=peer, charged_nano_usd=charged))
        if sorted(u['generation_id'] for u in known) != sorted(grant['generation_ids']):
            raise SystemExit('grant generation ids differ from the attempt; ledger untouched')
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
        if not verified <= delta <= grant['granted_nano_usd']:
            raise SystemExit('key usage outside [prior + verified charges, prior + grant]; ledger untouched')
        record = dict(schema_version=1, kind='mcpbench.hosted-lost-response-proof', grant_id=grant['grant_id'],
                      request_ids=grant['request_ids'] or [u['request_id'] for u in usage],
                      termination='supervisor_interrupted' if interrupted else 'settled_unknown', prior_settled_nano_usd=prior, settled_nano_usd=delta,
                      attempt_age_s=int(age), readings=readings, verified_generation_charges_nano_usd=verified,
                      lost_response_charge_nano_usd=delta - verified, lookups=lookups)
        _write_new(directory / 'proof.json', canonical_bytes(record))
        after = ledger.reconcile_lost(grant['grant_id'], delta, canonical_hash(record), verified_generations=bool(known),
                                    interrupted=interrupted)
        print(json.dumps(dict(state=after['grants'][-1]['state'], settled_nano_usd=delta, ledger_hash=canonical_hash(after),
                              proof_sha256=canonical_hash(record)), indent=1))
    return 0


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
