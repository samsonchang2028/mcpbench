#!/usr/bin/env python3
"""T022/T044 preflight: no OpenRouter spend. Records checks under artifacts/admission/t044-probe-latest/."""
import hashlib
import http.client
import json
import os
import socket
import ssl
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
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
    key = (Path.home() / '.config/mcpbench-secrets/openrouter-api-key').read_bytes().strip()
    headers = {'Authorization': 'Bearer ' + key.decode('utf-8')}
    ctx = ssl.create_default_context()
    c = http.client.HTTPSConnection('openrouter.ai', 443, context=ctx, timeout=20)
    c.request('GET', '/api/v1/credits', headers=headers)
    credits = json.loads(c.getresponse().read()).get('data', {})
    c.close()
    c = http.client.HTTPSConnection('openrouter.ai', 443, context=ctx, timeout=20)
    c.request('GET', '/api/v1/key', headers=headers)
    key_doc = json.loads(c.getresponse().read()).get('data', {})
    c.close()
    total = float(credits.get('total_credits', 0))
    usage = float(credits.get('total_usage', 0))
    account = max(0.0, total - usage)
    key_rem = float(key_doc.get('limit_remaining', 0))
    effective = min(account, key_rem, float(key_doc.get('limit') or 10))
    if effective <= 0:
        raise ValueError(
            f'account_remaining={account} key_limit_remaining={key_rem} total_credits={total} usage={usage}')
    return dict(total_credits=total, total_usage=usage, account_remaining=account,
                key_limit_remaining=key_rem, effective_remaining_usd=effective)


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


def _paths():
    for rel in ('artifacts/private/t018-20261108-01/service.pgpass',
                'artifacts/private/t019-20261109-01/control-template'):
        p = ROOT / rel
        if not p.exists():
            raise ValueError('missing ' + rel)
    return 'ok'


if __name__ == '__main__':
    raise SystemExit(main())