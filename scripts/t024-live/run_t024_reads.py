#!/usr/bin/env python3
"""T024 live PostgreSQL validation of all ten tools (no model, no paid call).

Fresh resource admission; one owned ten-tool drafter run prepared/activated by
tests/integration/t024_harness.py in the evaluator image on mcpbench_db; the real
MCP + gateway (launcher.transport.DockerTransport.start_mcp); the opt-in Go live
test from the host via 127.0.0.1:18081; stop; then seal/capture/reset/clean.
A failure retains the run and evidence (no cleanup). Capabilities never print.
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from contracts.validate import canonical_bytes  # noqa: E402
from launcher import resource_monitor as rm  # noqa: E402
from launcher.transport import DockerTransport  # noqa: E402

STAMP = datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')
OUT = ROOT / f'artifacts/admission/t024-live-{STAMP}'
PRIV = ROOT / f'artifacts/private/t024-live-{STAMP}'
H = PRIV / 'harness'
CONTROL = ROOT / 'artifacts/private/t019-20261109-01/control-template'
PASSFILE = ROOT / 'artifacts/private/t018-20261108-01/service.pgpass'
TAGS = dict(evaluator='mcpbench-evaluator:t024', mcp='mcpbench-mcp:t024', gateway='mcpbench-gateway:paid-live')


def log(step, **kw):
    row = dict(step=step, at=datetime.now(timezone.utc).isoformat(), **kw)
    with open(OUT / 'steps.jsonl', 'a') as f:
        f.write(json.dumps(row, sort_keys=True) + '\n')
    print(json.dumps(row, sort_keys=True), flush=True)


def private(path):
    path.mkdir(mode=0o700, parents=False, exist_ok=False)
    os.chmod(path, 0o700)
    return path


def docker(*args, timeout=60, check=True):
    return subprocess.run(['docker', *args], capture_output=True, text=True, timeout=timeout, check=check)


def harness(images, action):
    args = ['create', '--pull', 'never', '--user', '1000:1000', '--cap-drop', 'ALL',
            '--security-opt', 'no-new-privileges:true', '--read-only', '--memory', '512m', '--memory-swap', '512m',
            '--cpus', '0.5', '--pids-limit', '128', '--tmpfs', '/tmp:rw,noexec,nosuid,nodev,size=16777216,mode=1777',
            '--network', 'mcpbench_db', '--label', 'org.mcpbench.owner=mcpbench', '--label', 'org.mcpbench.task=T024',
            *DockerTransport.mount(CONTROL, '/run/mcpbench/control'),
            *DockerTransport.mount(H, '/run/mcpbench/t024', False),
            *DockerTransport.mount(ROOT / 'tests/integration/t024_harness.py', '/app/t024-harness.py'),
            *DockerTransport.mount(ROOT / 'eval/fixtures/v1/tasks/baseline-invoice.json', '/app/baseline-invoice.json'),
            '--env', 'PGHOST=db', '--env', 'PGDATABASE=mcpbench',
            '--entrypoint', 'python', images['evaluator'], '/app/t024-harness.py', action]
    cid = docker(*args).stdout.strip()
    p = docker('start', '--attach', cid, timeout=120, check=False)
    state = json.loads(docker('inspect', '--format', '{{json .State}}', cid).stdout)
    docker('rm', cid)
    ok = state['ExitCode'] == 0 and p.stdout.strip() == json.dumps({'action': action, 'acknowledged': True})
    log('harness', action=action, exit_code=state['ExitCode'], acknowledged=ok)
    if not ok:
        raise SystemExit(f'harness {action} failed; run and evidence retained, no cleanup')


def main():
    OUT.mkdir(parents=True)
    private(PRIV)
    private(H)
    doc = rm.admission('T024 live ten-tool PG validation (no model)', [str(ROOT), '/var/lib/docker'])
    (OUT / 'admission.json').write_text(json.dumps(doc, indent=1, default=str))
    if not doc['passed']:
        raise SystemExit('admission failed')
    head = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
    images = {k: docker('image', 'inspect', '-f', '{{.Id}}', v).stdout.strip() for k, v in TAGS.items()}
    images['agent'] = images['mcp']  # unused by start_mcp; DockerTransport requires the key
    (OUT / 'images.json').write_text(json.dumps(dict(head=head, images=images, tags=TAGS), indent=1))
    harness(images, 'prepare')
    auth = json.loads((H / 'auth.json').read_text())
    base = private(PRIV / 'service')
    paths = {'mcp-control': private(base / 'mcp-control'), 'mcp-output': private(base / 'mcp-output'),
             'control': private(base / 'control')}
    private(paths['mcp-output'] / 'trace')
    raw = canonical_bytes(dict(schema_version=1, run_id=auth['run_id'], attempt_id=auth['attempt_id'],
                               phase='execution', secrets=[auth['capability']])) + b'\n'
    fd = os.open(paths['mcp-control'] / 'config.json', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'wb') as f:
        f.write(raw)
    transport = DockerTransport(images, PASSFILE)
    passed = False
    try:
        transport.start_mcp(paths, time.monotonic() + 60, lambda: None)
        log('service_started', services=sorted(transport.service_ids))
        env = {'PATH': os.environ['PATH'], 'HOME': os.environ['HOME'], 'GOTOOLCHAIN': 'local', 'GOPROXY': 'off',
               'GOSUMDB': 'off', 'GOMAXPROCS': '1', 'GOFLAGS': '-mod=readonly',
               'MCPBENCH_INTEGRATION_LIVE': 'yes', 'MCPBENCH_INTEGRATION_AUTH': str(H / 'auth.json')}
        r = subprocess.run(['go', 'test', '-p=1', './tests/integration', '-run', '^TestLiveAllTenToolsExecuteSeededQueries$',
                            '-count=1', '-v'], cwd=ROOT, env=env, capture_output=True, text=True, timeout=300)
        text = r.stdout + r.stderr
        leaked = auth['capability'] in text or auth['idempotency_key'] in text
        (OUT / 'go-test.txt').write_text('[redacted: credential material detected]\n' if leaked else text)
        passes = sum(l.lstrip().startswith('--- PASS') for l in text.splitlines())
        skips = sum(l.lstrip().startswith('--- SKIP') for l in text.splitlines())
        passed = r.returncode == 0 and passes == 1 and skips == 0 and not leaked
        log('go_live', rc=r.returncode, passes=passes, skips=skips, credential_in_output=leaked, passed=passed)
    finally:
        transport.close(paths, 30)
        for service in ('mcp', 'gateway'):
            if (paths['control'] / f'{service}.stderr').exists():
                shutil.copyfile(paths['control'] / f'{service}.stderr', OUT / f'{service}.stderr')
        trace = paths['mcp-output'] / 'trace' / 'events.jsonl'
        tools = []
        if trace.exists():
            for line in trace.read_text().splitlines():
                e = json.loads(line)
                if e.get('event_type') == 'tool.completed':
                    tools.append(e['data']['tool_id'])
        log('service_stopped', completed_tools=sorted(set(tools)), completed_calls=len(tools))
    if not passed:
        log('result', passed=False, cleanup='skipped; evidence retained')
        raise SystemExit(1)
    harness(images, 'cleanup')
    log('result', passed=True)


if __name__ == '__main__':
    main()
