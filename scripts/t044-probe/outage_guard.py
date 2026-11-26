"""Provider outage guard for serial hosted campaigns (added after the T048 probe).

During T048 a provider outage turned four launched attempts (9-12) into infrastructure failures
(first model call `transport_unknown`, zero tokens) and four more were refused before launch.
Under the never-re-run rule a launched attempt is spent, so the runner must stop launching as soon
as an outage is visible and resume only when the pinned endpoint is healthy again.

  attempt_hit_outage(run_dir)   True when a launched attempt never got one successful model call
                                and at least one call failed at transport/provider level.
  endpoint_healthy(...)         public OpenRouter endpoint listing (no key, no user data): the
                                pinned endpoint is listed, status 0 and recent uptime >= threshold.
  wait_until_healthy(...)       pause at least min_wait_s, then poll until `consecutive` healthy
                                checks in a row, or give up after max_wait_s (caller stops).

This never re-runs or drops an attempt: it only delays the next launch. Attempts refused before
launch (no run directory) stay eligible under the existing not-started rule.
"""
import json
import time
import urllib.request
from pathlib import Path

ENDPOINTS_URL = 'https://openrouter.ai/api/v1/models/{model}/endpoints'
OUTAGE_ERROR_KINDS = frozenset({'transport_unknown', 'permanent'})


def attempt_hit_outage(run_dir):
    p = Path(run_dir) / 'agent-output/transport/hosted-result.json'
    if not p.exists():
        return False
    usage = json.loads(p.read_text()).get('usage') or []
    if any(u.get('status') == 'success' for u in usage):
        return False
    return any(u.get('error_kind') in OUTAGE_ERROR_KINDS for u in usage)


def _fetch(url, timeout=20):
    req = urllib.request.Request(url, headers={'User-Agent': 'mcpbench-outage-guard/1'})
    with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 (fixed https URL)
        return json.loads(r.read())


def endpoint_healthy(model_id, provider_tag, *, min_uptime=99.0, fetch=_fetch):
    try:
        data = fetch(ENDPOINTS_URL.format(model=model_id))['data']
    except Exception:  # network trouble counts as not healthy; the caller keeps waiting
        return False
    rows = [e for e in data.get('endpoints', []) if e.get('tag') == provider_tag]
    if len(rows) != 1 or rows[0].get('status') != 0:
        return False
    up = rows[0].get('uptime_last_5m')
    return up is None or up >= min_uptime


def wait_until_healthy(model_id, provider_tag, *, min_wait_s=600, poll_s=60, consecutive=3,
                       max_wait_s=6 * 3600, sleep=time.sleep, clock=time.monotonic, check=None, log=print):
    check = check or (lambda: endpoint_healthy(model_id, provider_tag))
    start = clock()
    log(json.dumps(dict(outage_guard='paused', model=model_id, provider=provider_tag, min_wait_s=min_wait_s)))
    sleep(min_wait_s)
    streak = 0
    while clock() - start < max_wait_s:
        streak = streak + 1 if check() else 0
        if streak >= consecutive:
            log(json.dumps(dict(outage_guard='resumed', waited_s=round(clock() - start))))
            return True
        sleep(poll_s)
    log(json.dumps(dict(outage_guard='gave_up', waited_s=round(clock() - start))))
    return False
