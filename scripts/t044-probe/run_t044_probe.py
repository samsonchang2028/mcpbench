#!/usr/bin/env python3
"""T044 bounded live probe (baseline-project, full_context). Requires OpenRouter credits.

Never prints or logs the API key. Stops before spend if credits are zero or
admission fails. Supervises the launcher with BUG054 monitor provenance.
"""
from datetime import datetime, timezone
import http.client
import json
import os
from pathlib import Path
import ssl
import stat
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / 'artifacts/admission/t044-probe-latest'
KEY = Path.home() / '.config/mcpbench-secrets/openrouter-api-key'
CONTROL = ROOT / 'artifacts/private/t019-20261109-01/control-template'
PASSFILE = ROOT / 'artifacts/private/t018-20261108-01/service.pgpass'
BUDGETS = dict(context_tokens=8192, completion_tokens=1024, reasoning_effort='low', temperature=0,
               model_requests=8, tool_calls=12, transient_retries=1, model_timeout_ms=120000, task_timeout_ms=300000)
DECL = dict(account_zdr_enforced=True, data_collection='deny', optional_logging=False, byok=False,
            dedicated_key=True, other_consumers=False)


def require(ok, code):
    if not ok:
        raise SystemExit(code)


def credits_ok():
    key = KEY.read_bytes().strip()
    c = http.client.HTTPSConnection('openrouter.ai', 443, context=ssl.create_default_context(), timeout=20)
    c.request('GET', '/api/v1/credits', headers={'Authorization': 'Bearer ' + key.decode('utf-8')})
    data = json.loads(c.getresponse().read()).get('data', {})
    c.close()
    return float(data.get('total_credits', 0)) > float(data.get('total_usage', 0))


def db_ready():
    out = subprocess.check_output(
        ['docker', 'ps', '--filter', 'label=com.docker.compose.project=mcpbench',
         '--filter', 'label=com.docker.compose.service=db', '--format', '{{.Status}}'], text=True).strip()
    require(out and 'healthy' in out, 5)


def admit(*, retries=3, pause_s=45):
    """Fresh 60s samples; retry only when RAM alone fails (transient host load)."""
    sys.path.insert(0, str(ROOT))
    from launcher import resource_monitor as rm
    scope = 'T044 live probe; baseline-project read-only'
    paths = [str(ROOT), '/var/lib/docker']
    last = None
    for attempt in range(1, retries + 1):
        doc = rm.admission(scope, paths)
        last = doc
        (OUT / f'admission-attempt-{attempt}.json').write_text(json.dumps(doc, indent=1, default=str))
        if doc['passed']:
            (OUT / 'admission.json').write_text(json.dumps(doc, indent=1, default=str))
            return doc
        checks = doc.get('checks', {})
        retry = (attempt < retries and not checks.get('ram') and checks.get('disk') and checks.get('baseline')
                 and checks.get('swap_not_sustained'))
        if retry:
            time.sleep(pause_s)
    require(last is not None and last['passed'], 3)


def private_dir(path):
    path = Path(path)
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = path.stat()
    require(stat.S_IMODE(info.st_mode) == 0o700 and info.st_uid == os.getuid(), 2)
    return path


def build_images():
    head = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
    require(not subprocess.check_output(['git', 'status', '--porcelain', '--untracked-files=no'], cwd=ROOT, text=True).strip(), 2)
    rows = {}
    for name, dockerfile, target in (('evaluator', 'containers/evaluator.Dockerfile', None),
                                     ('mcp', 'containers/go.Dockerfile', 'mcp'),
                                     ('gateway', 'containers/go.Dockerfile', 'gateway'),
                                     ('agent', 'containers/go.Dockerfile', 'agent')):
        tag = f'mcpbench-{name}:t044-probe'
        cmd = ['docker', 'build', '--pull=false']
        if target:
            cmd += ['--target', target]
        cmd += ['-f', str(ROOT / dockerfile), '-t', tag, str(ROOT)]
        subprocess.check_call(cmd, cwd=ROOT)
        rows[name] = subprocess.check_output(['docker', 'image', 'inspect', '-f', '{{.Id}}', tag], text=True).strip()
    doc = dict(head=head, images=rows, built_at=datetime.now(timezone.utc).isoformat())
    (OUT / 'images.json').write_text(json.dumps(doc, indent=1))
    return rows


def owned_cids():
    return subprocess.check_output(
        ['docker', 'ps', '-aq', '--filter', 'label=org.mcpbench.owner=mcpbench'], text=True).strip().split()


def owned_oom():
    for cid in owned_cids():
        r = subprocess.run(['docker', 'inspect', '--format', '{{.State.OOMKilled}}', cid],
                           capture_output=True, text=True, timeout=10)
        if r.returncode == 0 and r.stdout.strip() == 'true':
            return True
    return False


def write_plan(images, run_root):
    run_root = private_dir(run_root)
    ledger = private_dir(run_root / 'ledger')
    evidence = private_dir(run_root / 'evidence')
    artifacts = private_dir(run_root / 'attempts')
    plan = dict(
        schema_version=1, kind='mcpbench.hosted-live-plan', images=images,
        service_passfile=str(PASSFILE), control_source=str(CONTROL),
        artifacts_parent=str(artifacts), ledger_root=str(ledger),
        key_ref='openrouter-key', key_source_root=str(KEY.parent),
        key_file=KEY.name, evidence_root=str(evidence),
        task_id='baseline-project', model_id='openai/gpt-oss-20b',
        provider_slug='deepinfra/bf16', budgets=BUDGETS, declarations=DECL)
    plan_path = run_root / 'live-plan.json'
    fd = os.open(plan_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'w') as stream:
        json.dump(plan, stream, indent=1)
        stream.write('\n')
    return plan_path


def supervised_launch(plan_path, stamp):
    sys.path.insert(0, str(ROOT))
    from launcher import resource_monitor as rm
    reference = rm.container_baseline()
    env = os.environ.copy()
    env['PYTHONPATH'] = str(ROOT)
    proc = subprocess.Popen(
        [str(ROOT / '.venv/bin/python'), '-m', 'launcher', '--hosted-live', str(plan_path)],
        cwd=ROOT, env=env, start_new_session=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def interrupt():
        outcome = rm.popen_interrupt(proc)()
        for cid in owned_cids():
            subprocess.run(['docker', 'kill', '--signal', 'KILL', cid], capture_output=True, timeout=10)
        return outcome

    monitor = rm.Supervisor(owned_oom=owned_oom).run(proc.poll, interrupt, reference=reference)
    (OUT / f'monitor-{stamp}.json').write_text(json.dumps(monitor, indent=1, default=str))
    try:
        out, err = proc.communicate(timeout=60)
    except subprocess.TimeoutExpired:
        proc.kill()
        out, err = proc.communicate()
    code = monitor['exit']['returncode'] if monitor.get('exit') else proc.returncode
    return code, out.decode('utf-8', errors='replace').strip(), err.decode('utf-8', errors='replace').strip(), monitor


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    mode = sys.argv[1] if len(sys.argv) > 1 else 'run'
    require(PASSFILE.is_file() and CONTROL.is_dir() and KEY.is_file(), 2)
    if mode == 'build-only':
        admit()
        build_images()
        print(json.dumps(json.loads((OUT / 'images.json').read_text()), indent=1))
        return 0
    require(credits_ok(), 4)
    db_ready()
    admit()
    images = build_images()
    stamp = datetime.now(timezone.utc).strftime('%Y%m%d-%H%M')
    plan = write_plan(images, ROOT / f'artifacts/private/t044-probe-{stamp}')
    code, stdout, stderr, monitor = supervised_launch(plan, stamp)
    record = dict(plan=str(plan), returncode=code, stdout=stdout, stderr=stderr,
                  monitor_trigger=monitor.get('trigger'), interrupted=monitor.get('interrupted'),
                  supervision_ended=monitor.get('supervision_ended'))
    (OUT / f'attempt-{stamp}.json').write_text(json.dumps(record, indent=1))
    print(json.dumps(record, indent=1))
    if monitor.get('interrupted'):
        return 6
    return code


if __name__ == '__main__':
    raise SystemExit(main())