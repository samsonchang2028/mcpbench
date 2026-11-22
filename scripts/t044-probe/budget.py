"""OpenRouter effective spend gate (matches launcher.hosted_evidence key receipt).

Read-only: two authenticated GETs, never a model call. Any HTTP error, non-JSON
body, missing `data` object or missing/non-numeric field raises BudgetUnavailable
instead of being read as a zero balance, so an outage or a bad key can no longer
masquerade as "no credits". Amounts are exact Decimals parsed from the JSON
lexemes (never floats). The key is never printed or included in errors.
"""
import http.client
import json
import ssl
from decimal import Decimal
from pathlib import Path

HOST = 'openrouter.ai'
PROJECT_CAP_USD = Decimal('10')
DEFAULT_KEY = Path.home() / '.config/mcpbench-secrets/openrouter-api-key'


class BudgetUnavailable(RuntimeError):
    """The balance could not be established; callers must stop, not assume zero."""


def _get(path, key):
    conn = http.client.HTTPSConnection(HOST, 443, context=ssl.create_default_context(), timeout=20)
    try:
        conn.request('GET', path, headers={'Authorization': 'Bearer ' + key.decode('utf-8')})
        resp = conn.getresponse()
        raw = resp.read()
        status = resp.status
    except (OSError, http.client.HTTPException) as exc:
        raise BudgetUnavailable(f'{path}: transport error {type(exc).__name__}') from None
    finally:
        conn.close()
    return status, raw


def _data(path, status, raw):
    try:
        body = json.loads(raw, parse_float=Decimal, parse_int=Decimal)
    except ValueError:
        raise BudgetUnavailable(f'{path}: HTTP {status}, non-JSON body') from None
    if status != 200:
        message = body.get('error', {}).get('message') if isinstance(body, dict) and isinstance(body.get('error'), dict) else None
        raise BudgetUnavailable(f'{path}: HTTP {status}' + (f' ({message})' if message else ''))
    data = body.get('data') if isinstance(body, dict) else None
    if not isinstance(data, dict):
        raise BudgetUnavailable(f'{path}: response has no data object')
    return data


def _amount(data, field, path, *, optional=False):
    value = data.get(field)
    if value is None and optional:
        return None
    if not isinstance(value, Decimal) or not value.is_finite() or value < 0:
        raise BudgetUnavailable(f'{path}: missing or invalid {field}')
    return value


def snapshot(key_path=None, *, fetch=_get):
    key = Path(key_path or DEFAULT_KEY).read_bytes().strip()
    if not key:
        raise BudgetUnavailable('key file is empty')
    credits = _data('/api/v1/credits', *fetch('/api/v1/credits', key))
    key_doc = _data('/api/v1/key', *fetch('/api/v1/key', key))
    total = _amount(credits, 'total_credits', '/api/v1/credits')
    usage = _amount(credits, 'total_usage', '/api/v1/credits')
    limit = _amount(key_doc, 'limit', '/api/v1/key', optional=True)  # null = no key limit
    if limit is None:
        key_rem = None
    else:
        key_rem = _amount(key_doc, 'limit_remaining', '/api/v1/key')
    account = max(Decimal(0), total - usage)
    bounds = [account, PROJECT_CAP_USD] + ([] if key_rem is None else [key_rem, limit])
    return dict(total_credits=total, total_usage=usage, account_remaining=account,
                key_limit_usd=limit, key_limit_remaining=key_rem,
                project_cap_usd=PROJECT_CAP_USD, effective_remaining_usd=min(bounds))


def spend_allowed(key_path=None):
    return snapshot(key_path)['effective_remaining_usd'] > 0


def printable(snap):
    """JSON-safe copy with exact decimal strings."""
    return {k: (None if v is None else str(v)) for k, v in snap.items()}


if __name__ == '__main__':
    import sys
    try:
        print(json.dumps(printable(snapshot()), indent=1))
    except BudgetUnavailable as exc:
        print(json.dumps(dict(error='budget_unavailable', detail=str(exc))), file=sys.stderr)
        raise SystemExit(3)
