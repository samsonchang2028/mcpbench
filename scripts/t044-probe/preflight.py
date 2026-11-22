#!/usr/bin/env python3
"""T022/T044 preflight: no OpenRouter spend. Records checks under artifacts/admission/t044-probe-latest/."""
import hashlib
import json
import os
import socket
import ssl
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
OUT = ROOT / 'artifacts/admission/t044-probe-latest'


def check(name, fn):
    try:
        detail = fn()
        return dict(name=name, ok=True, detail=detail)
    except Exception as error:
        return dict(name=name, ok=False, detail=str(error))


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    rows = []
    rows.append(check('git_clean', lambda: (subprocess.check_output(
        ['git', 'status', '--porcelain', '--untracked-files=no'], cwd=ROOT, text=True).strip() or 'clean')))
    rows.append(check('db_compose_healthy', lambda: _db_healthy()))
    rows.append(check('mcpbench_db_network', lambda: _db_network()))
    rows.append(check('openrouter_dns', lambda: socket.getaddrinfo('openrouter.ai', 443)[0][4][0]))
    rows.append(check('openrouter_tls', lambda: _tls_peer()))
    rows.append(check('credits_available', lambda: _credits()))
    rows.append(check('key_file_mode', lambda: _key_mode()))
    rows.append(check('paths_exist', lambda: _paths()))
    rows.append(check('ram_instant', lambda: _ram_instant()))
    rows.append(check('images_head_sync', lambda: _images_head_sync()))
    doc = dict(schema_version=1, at=datetime.now(timezone.utc).isoformat(), checks=rows,
               passed=all(r['ok'] for r in rows if r['name'] != 'credits_available'))
    (OUT / 'preflight.json').write_text(json.dumps(doc, indent=1))
    print(json.dumps(doc, indent=1))
    return 0 if doc['passed'] else 2


def _db_healthy():
    out = subprocess.check_output(
        ['docker', 'ps', '--filter', 'label=com.docker.compose.project=mcpbench',
         '--filter', 'label=com.docker.compose.service=db', '--format', '{{.Status}}'], text=True).strip()
    if 'healthy' not in out:
        raise ValueError(out or 'db not running')
    return out


def _db_network():
    net = json.loads(subprocess.check_output(['docker', 'network', 'inspect', '--format', '{{json .}}', 'mcpbench_db'], text=True))
    if net.get('Internal') is not True:
        raise ValueError('network not internal')
    return dict(name=net.get('Name'), internal=True)


def _tls_peer():
    ctx = ssl.create_default_context()
    with ctx.wrap_socket(socket.socket(), server_hostname='openrouter.ai') as sock:
        sock.settimeout(20)
        sock.connect(('openrouter.ai', 443))
        cert = sock.getpeercert(binary_form=True)
    return hashlib.sha256(cert).hexdigest()


def _credits():
    from budget import printable, snapshot
    snap = snapshot()
    if snap['effective_remaining_usd'] <= 0:
        raise ValueError(
            'account_remaining=%(account_remaining)s key_limit_remaining=%(key_limit_remaining)s '
            'total_credits=%(total_credits)s usage=%(total_usage)s' % snap)
    return printable(snap)


def _key_mode():
    path = Path.home() / '.config/mcpbench-secrets/openrouter-api-key'
    st = path.stat()
    if oct(st.st_mode & 0o777) != '0o400':
        raise ValueError(oct(st.st_mode & 0o777))
    return '0400'


def _ram_instant():
    sys.path.insert(0, str(ROOT))
    from launcher.resource_monitor import ADMIT_RAM, host_sample
    sample = host_sample()
    gib = round(sample['available_ram_bytes'] / (1024 ** 3), 3)
    if sample['available_ram_bytes'] < ADMIT_RAM:
        raise ValueError(f'instant_available_gib={gib} need>={round(ADMIT_RAM / (1024 ** 3), 3)}')
    return f'instant_available_gib={gib}'


_CODE_PREFIXES = (
    'cmd/', 'internal/', 'launcher/', 'containers/', 'eval/', 'contracts/', 'catalog/',
    'db/', 'observability/', 'tests/', 'go.mod', 'go.sum', 'compose.yaml',
)


def _images_head_sync():
    path = OUT / 'images.json'
    if not path.is_file():
        raise ValueError('missing images.json; run run_t044_probe.py build-only')
    doc = json.loads(path.read_text())
    recorded = doc['head']
    git_head = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
    if recorded == git_head:
        return f'head={git_head[:12]}'
    # Rebuild required when application/contract bytes changed since the recorded build.
    if recorded != git_head:
        changed = subprocess.check_output(
            ['git', 'diff', '--name-only', recorded, git_head], cwd=ROOT, text=True).splitlines()
        if any(p == 'go.mod' or p == 'go.sum' or p.startswith(_CODE_PREFIXES) for p in changed):
            raise ValueError(
                f'images stale: code changed since {recorded[:12]}; run build-only (git {git_head[:12]})')
    for name, image_id in doc['images'].items():
        tag = f'mcpbench-{name}:paid-live'
        try:
            actual = subprocess.check_output(['docker', 'image', 'inspect', '-f', '{{.Id}}', tag], text=True).strip()
        except subprocess.CalledProcessError:
            raise ValueError(f'missing docker tag {tag}; run build-only') from None
        if actual != image_id:
            raise ValueError(f'{tag} id drift; run build-only')
    if recorded == git_head:
        return f'head={git_head[:12]}'
    return f'images_ok recorded={recorded[:12]} git={git_head[:12]} docs_only_drift'


def _paths():
    for rel in ('artifacts/private/t018-20261108-01/service.pgpass',
                'artifacts/private/t019-20261109-01/control-template'):
        p = ROOT / rel
        if not p.exists():
            raise ValueError('missing ' + rel)
    return 'ok'


if __name__ == '__main__':
    raise SystemExit(main())