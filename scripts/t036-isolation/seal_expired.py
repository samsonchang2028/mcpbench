"""Seal expired, non-terminal MCPBench run_registry rows as 'quarantined' (T036 check 3).

A launch that fails closed is retained for external quarantine (db/lifecycle.py), which left
its registry row in a live phase with token hashes recorded until `not_after`. This operator
step makes that boundary explicit: rows past `not_after` (plus a grace period) that never
reached 'cleaned' or 'quarantined' move to the terminal 'quarantined' phase with agent and
verifier token hashes cleared. Run schemas and evidence are kept. Prior row state is written
to a private 0600 artifact before the update. Dry run by default; `--apply` to commit.

Refuses to run while any MCPBench container exists or a campaign runner is active.
"""
import argparse
import datetime
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DB = 'mcpbench-db-1'
ROLE = 'mcpbench_bootstrap'
LIVE = "('prepared','executing','agent_sealed','verifying','final_sealed')"
WHERE = f"phase IN {LIVE} AND not_after < now() - interval '10 minutes'"


def psql(sql):
    out = subprocess.run(['docker', 'exec', '-i', DB, 'psql', '-U', ROLE, '-d', 'mcpbench', '-v', 'ON_ERROR_STOP=1',
                          '-At', '-c', sql], capture_output=True, text=True, timeout=60)
    if out.returncode:
        raise SystemExit(f'psql failed: {out.stderr.strip()[-300:]}')
    return out.stdout


def guard():
    owned = subprocess.run(['docker', 'ps', '-aq', '--filter', 'label=org.mcpbench.owner=mcpbench'],
                           capture_output=True, text=True, timeout=30).stdout.split()
    if owned:
        raise SystemExit(f'refusing: {len(owned)} MCPBench container(s) exist')
    procs = subprocess.run(['ps', '-eo', 'args'], capture_output=True, text=True).stdout
    if 'run_t034.py run' in procs or 'run_t033_pilot.py' in procs or ' -m launcher ' in procs:
        raise SystemExit('refusing: a runner or launcher is active')


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--apply', action='store_true')
    args = ap.parse_args(argv)
    guard()
    rows = [json.loads(line) for line in psql(
        f"SELECT row_to_json(r) FROM bench_control.run_registry r WHERE {WHERE} ORDER BY run_id").splitlines() if line]
    print(json.dumps(dict(candidates=len(rows), by_phase={p: sum(r['phase'] == p for r in rows)
                                                            for p in sorted({r['phase'] for r in rows})})))
    if not args.apply or not rows:
        return 0
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%d-%H%M%S')
    path = ROOT / f'artifacts/private/t036-seal-{stamp}.json'
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'w') as stream:
        json.dump(dict(kind='mcpbench.registry-seal-before', rows=rows), stream, sort_keys=True)
    ids = ','.join("'" + r['run_id'] + "'" for r in rows)
    changed = psql(f"BEGIN; UPDATE bench_control.run_registry SET phase='quarantined', agent_token_sha256=NULL, "
                   f"verifier_token_sha256=NULL WHERE run_id IN ({ids}) AND {WHERE}; COMMIT;")
    print(json.dumps(dict(applied=changed.strip().splitlines(), before=str(path.relative_to(ROOT)))))
    return 0


if __name__ == '__main__':
    sys.exit(main())
