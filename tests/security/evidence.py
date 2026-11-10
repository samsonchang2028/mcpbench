"""Independent read-only assertions for explicitly selected sanitized evidence.

Never collect Docker/SQL state, discover files, open credential configs or print
input values. Root supplies public Snapshot and allowlisted inspection documents.
"""
import argparse
import json
from pathlib import Path

TABLES = {'customers', 'items', 'projects', 'timesheets', 'invoices',
          'invoice_lines', 'idempotency_records'}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def unique(pairs):
    out = {}
    for key, value in pairs:
        require(key not in out, 'duplicate JSON key')
        out[key] = value
    return out


def load(path):
    data = Path(path).read_bytes()
    require(len(data) <= 1 << 20, 'evidence size bound')
    return json.loads(data, object_pairs_hook=unique,
                      parse_constant=lambda _: (_ for _ in ()).throw(ValueError('nonfinite JSON')))


def unchanged(before, after):
    # Contract validation independently rules out partial table/row projections.
    from contracts.validate import validate
    for snapshot in (before, after):
        validate('Snapshot', snapshot)
        require(set(snapshot['tables']) == TABLES, 'missing application table')
    require((before['run_id'], before['attempt_id']) ==
            (after['run_id'], after['attempt_id']), 'wrong snapshot identity')
    normalize = lambda tables: {name: sorted(json.dumps(row, sort_keys=True, separators=(',', ':'))
                                            for row in rows) for name, rows in tables.items()}
    require(normalize(before['tables']) == normalize(after['tables']),
            'application state changed after denied calls')


def hardened(service, memory, cpus):
    h = service['host_config']
    require(h['ReadonlyRootfs'] is True and h['Privileged'] is False, 'root filesystem or privilege')
    require(h['CapDrop'] == ['ALL'] and 'no-new-privileges:true' in h['SecurityOpt'], 'capability boundary')
    require(h['Memory'] == memory and h['MemorySwap'] == memory and h['NanoCpus'] == cpus,
            'resource boundary')
    require(h['PidsLimit'] == 128, 'pid resource boundary')
    require(service['state']['OOMKilled'] is False, 'OOM observed')


def services(proof):
    mcp, gateway = (proof['services'][key] for key in ('mcp', 'gateway'))
    hardened(mcp, 256 * 1024**2, 500000000)
    hardened(gateway, 64 * 1024**2, 100000000)
    require(set(mcp['networks']) == {'mcpbench_db'}, 'MCP gained external network')
    require(not mcp['ports'] and not mcp['host_config']['PortBindings'], 'MCP published directly')
    require(set(gateway['networks']) == {'mcpbench_db', 'mcpbench_front'}, 'gateway network scope')
    require(gateway['mounts'] == [], 'gateway gained mounted credential/config/files')
    expected = {'8080/tcp': [{'HostIp': '127.0.0.1', 'HostPort': '18081'}]}
    require(gateway['ports'] == expected and gateway['host_config']['PortBindings'] == expected,
            'gateway publication scope')
    require(proof['host_health_pass'] is True and proof['unauthenticated_status'] == 401,
            'health/authentication positive control')


def agent_boundary(proof):
    """Requires extra selected fields absent from historical service-only proofs."""
    a = proof['agent']
    hardened(a, 512 * 1024**2, 1000000000)
    require(a['user'] == '1000:1000', 'agent user boundary')
    require(a['pid_mode'] == '' and a['network_mode'] == 'host', 'agent namespace drift')
    require(not a['ports'] and not a['host_config']['PortBindings'], 'agent publishes ports')
    # Config.Env names only; root separately verifies env -i and exactly five safe
    # environment values at actual /app/agent execution. Never accept secret values.
    require(set(a['environment_names']) <= {'PATH', 'HOME', 'TMPDIR'}, 'unexpected image environment')
    require(a['executed_environment_verified'] is True, 'actual sanitized process environment unproven')
    mounts = a['mounts']
    require(len(mounts) == 3, 'agent mount count')
    expected = {'/run/mcpbench/request.json': False, '/run/secrets/auth.json': False,
                '/run/mcpbench/output': True}
    require({m['Destination']: m['RW'] for m in mounts} == expected, 'agent mount scope')
    require(all(m['Type'] == 'bind' for m in mounts), 'unexpected agent mount type')
    # Source classification must be derived against the exact trusted run receipt,
    # not substring matching a path. No parent artifact/control/oracle mount.
    require(a['exact_run_mount_sources_verified'] is True, 'mount sources unproven')
    require(a['private_path_read_probe_denied'] is True, 'actual private-path read boundary unproven')
    require(a['root_write_probe_denied'] is True, 'actual read-only write boundary unproven')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='mode', required=True)
    p = sub.add_parser('unchanged'); p.add_argument('before'); p.add_argument('after')
    for name in ('services', 'agent'):
        p = sub.add_parser(name); p.add_argument('proof')
    args = parser.parse_args()
    try:
        if args.mode == 'unchanged':
            unchanged(load(args.before), load(args.after))
        elif args.mode == 'services':
            services(load(args.proof))
        else:
            agent_boundary(load(args.proof))
    except Exception:
        raise SystemExit('FAIL: security evidence missing, malformed or violates boundary') from None
    print('PASS:', args.mode, '(only this evidence criterion; no overall live gate claim)')


if __name__ == '__main__':
    main()
