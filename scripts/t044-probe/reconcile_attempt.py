#!/usr/bin/env python3
"""Reviewed operator reconciliation of a stranded hosted grant (BUG-050).

A paid attempt whose evidence could not be bundled leaves its grant 'reserved',
which blocks admission. This rebuilds the bundle from the attempt's preserved
agent artifacts and settles it only through the same host verifier the live
launcher uses (GenerationSettlement: generation records, exact charges, key
usage equal to prior settlement plus this grant, endpoint pin). The verifier is
first run as a dry run; `settle` is called only when it already proves the
charge, because a failed settle would commit the grant 'unknown' permanently.

usage: reconcile_attempt.py <run_root> [--adopt-shared]
  --adopt-shared  after a verified settlement, copy the ledger to the shared
                  ledger root (only if none exists yet).
"""
import json
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from contracts.validate import canonical_bytes, canonical_hash, load_bytes  # noqa: E402
from eval.runner.artifacts import Artifacts  # noqa: E402
from eval.runner.hosted import collect_hosted_bundle  # noqa: E402
from launcher.hosted_evidence import GenerationSettlement, OpenRouterFetch, endpoint_pin_path, load_plan  # noqa: E402
from launcher.hosted_ledger import HostedLedger, verified_matches  # noqa: E402
from hosted_runner import SHARED_LEDGER  # noqa: E402


def jsonl(path):
    return [json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()]


def main(argv):
    if not argv or argv[0].startswith('-'):
        print(__doc__, file=sys.stderr)
        return 2
    run_root = Path(argv[0]).resolve()
    adopt = '--adopt-shared' in argv[1:]
    plan = load_plan(run_root / 'live-plan.json')
    if 'planned_run' in plan:  # T045: shared artifacts parent, attempt named by the frozen plan
        attempt = Path(plan['artifacts_parent']) / plan['planned_run']['run_id']
        if not attempt.is_dir():
            raise SystemExit('planned attempt directory missing')
    else:
        attempts = sorted((run_root / 'attempts').glob('run-*'))
        if len(attempts) != 1:
            raise SystemExit('expected exactly one attempt')
        attempt = attempts[0]
    ledger_root = Path(plan['ledger_root'])
    with HostedLedger.open(ledger_root, key_ref=plan['key_ref']) as ledger:
        rows = ledger.db.execute('SELECT body FROM snapshots ORDER BY sequence').fetchall()
        snaps = [load_bytes(r[0]) for r in rows]
        current = ledger.snapshot()
        state = current['grants'][-1]['state']
        if state not in ('reserved', 'unknown'):
            raise SystemExit('last grant is %s; nothing to reconcile' % state)
        invocation = json.loads((attempt / 'agent-input/transport/request.json').read_text())
        published = attempt / 'evaluator/evidence/hosted-bundle.json'
        if state == 'unknown':
            # Held at settlement (identity/settlement records lagged, BUG-063): use
            # the bundle the launcher already published as immutable evidence.
            bundle = load_bytes(published.read_bytes())
        else:
            launch = json.loads((attempt / 'journal/hosted-launch.json').read_text())
            core = {'agent': jsonl(attempt / 'evaluator/events/agent.jsonl'), 'mcp': jsonl(attempt / 'evaluator/events/mcp.jsonl')}
            bundle = collect_hosted_bundle(Artifacts(attempt / 'agent-output/transport'), invocation=invocation, launch=launch,
                                           ledger_before=snaps[-2], ledger_reserved=snaps[-1], core_streams=core)
        if bundle['ledger_after']['grants'][-1]['grant_id'] != current['grants'][-1]['grant_id']:
            raise SystemExit('attempt does not own the outstanding grant')
        config = invocation['config']
        fetch = OpenRouterFetch(Path(plan['key_source_root']) / plan['key_file'])
        verifier = GenerationSettlement(plan['evidence_root'], fetch, provider_name=config['provider_display_name'],
                                        model_id=plan['model_id'],
                                        endpoint_pin=endpoint_pin_path(SHARED_LEDGER if adopt else ledger_root,
                                                                       plan['model_id'], plan['provider_slug']))
        # Dry run: proof must already match before any irreversible commit.
        if adopt and (SHARED_LEDGER / 'ledger.sqlite').exists():
            raise SystemExit('shared ledger already exists; refusing to adopt')
        if adopt:
            SHARED_LEDGER.mkdir(mode=0o700, parents=True, exist_ok=True)
        proof = verifier(json.loads(json.dumps(bundle)))
        if not verified_matches(proof, bundle['ledger_after']):
            raise SystemExit('provider proof does not match the proposed settlement; ledger untouched')
        if state == 'unknown':
            after = ledger.reconcile_held(bundle, proof)
        else:
            after = ledger.settle(bundle, verifier=lambda _b: proof)
        grant = after['grants'][-1]
        print(json.dumps(dict(state=grant['state'], settled_nano_usd=grant['settled_nano_usd'], reconciled_from=state,
                              ledger_hash=canonical_hash(after), proof_sha256=proof.proof_sha256), indent=1))
        if grant['state'] == 'settled' and state == 'unknown':
            late = dict(schema_version=1, kind='mcpbench.hosted-late-settlement', grant_id=grant['grant_id'],
                        ledger_hash=canonical_hash(after), proposed_grant_hash=canonical_hash(bundle['ledger_after']['grants'][-1]),
                        proof_sha256=proof.proof_sha256, settlement_verified=True)
            fd = os.open(attempt / 'evaluator/evidence/hosted-settled-late.json', os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, 'wb') as stream:
                stream.write(canonical_bytes(late))
        if grant['state'] != 'settled':
            raise SystemExit('settlement not committed')
    if adopt:
        for name in ('ledger.sqlite', 'tip.json'):
            shutil.copy2(ledger_root / name, SHARED_LEDGER / name)
            (SHARED_LEDGER / name).chmod(0o600)
        (SHARED_LEDGER / 'lock').touch(mode=0o600)
        print(json.dumps(dict(adopted=str(SHARED_LEDGER))))
    return 0


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
