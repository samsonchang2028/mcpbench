"""OpenRouter effective spend gate (matches launcher.hosted_evidence key receipt)."""
import http.client
import json
import ssl
from pathlib import Path

HOST = 'openrouter.ai'


def _get(path, key):
    conn = http.client.HTTPSConnection(HOST, 443, context=ssl.create_default_context(), timeout=20)
    conn.request('GET', path, headers={'Authorization': 'Bearer ' + key.decode('utf-8')})
    body = json.loads(conn.getresponse().read())
    conn.close()
    return body.get('data', {})


def snapshot(key_path=None):
    key_path = Path(key_path or Path.home() / '.config/mcpbench-secrets/openrouter-api-key')
    key = key_path.read_bytes().strip()
    credits = _get('/api/v1/credits', key)
    key_doc = _get('/api/v1/key', key)
    total = float(credits.get('total_credits', 0))
    usage = float(credits.get('total_usage', 0))
    account = max(0.0, total - usage)
    key_rem = float(key_doc.get('limit_remaining', 0))
    limit = float(key_doc.get('limit') or 10)
    effective = min(account, key_rem, limit)
    return dict(total_credits=total, total_usage=usage, account_remaining=account,
                key_limit_remaining=key_rem, key_limit_usd=limit, effective_remaining_usd=effective)


def spend_allowed(key_path=None):
    return snapshot(key_path)['effective_remaining_usd'] > 0