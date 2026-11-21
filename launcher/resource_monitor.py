"""Resource admission sampler and run supervisor (BUG054). Importing performs no I/O.

Thresholds are the unchanged IMPLEMENTATION_PLAN rules: admission needs >=20 GiB
available RAM, >=20 GiB free disk and no sustained swap over a 60-second sample;
during a run, abort if available RAM stays below 8 GiB for three samples, swap
activity persists over three samples, an owned container is OOM-killed or an
existing service regresses. Every sample carries both clocks. The supervisor
re-polls after each sleep and again immediately before any signal, and records a
detected condition separately from an actual interruption.
"""
from datetime import datetime, timezone
import json
import os
import shutil
import subprocess
import time

GiB = 1 << 30
ADMIT_RAM = 20 * GiB
ADMIT_DISK = 20 * GiB
ABORT_RAM = 8 * GiB
STREAK = 3
INTERVAL = 2.0


def _wall():
    return datetime.now(timezone.utc).isoformat()


def host_sample(monotonic=time.monotonic, wall=_wall):
    ram = None
    with open('/proc/meminfo') as stream:
        for line in stream:
            if line.startswith('MemAvailable:'):
                ram = int(line.split()[1]) * 1024
    swap = {}
    with open('/proc/vmstat') as stream:
        for line in stream:
            key, value = line.split()
            if key in ('pswpin', 'pswpout'):
                swap[key] = int(value)
    if ram is None or set(swap) != {'pswpin', 'pswpout'}:
        raise ValueError('host_sample_unavailable')
    return dict(monotonic=monotonic(), wall_utc=wall(), available_ram_bytes=ram, **swap)


def container_baseline(run=subprocess.run):
    """Status/health/OOM of every existing container; raises if unobservable."""
    ids = run(['docker', 'ps', '-aq', '--no-trunc'], capture_output=True, text=True,
              timeout=20, check=True).stdout.split()
    if not ids:
        return []
    p = run(['docker', 'inspect', '-f', '{{.Id}} {{json .State}}', *ids], capture_output=True,
            text=True, timeout=30, check=False)
    rows = []
    for line in p.stdout.splitlines():
        cid, state = line.split(' ', 1)
        state = json.loads(state)
        rows.append(dict(cid=cid, status=state['Status'], oom_killed=state['OOMKilled'],
                         health=(state.get('Health') or {}).get('Status')))
    # A container removed between ps and inspect is absent, not an error; any
    # other inspect failure leaves the baseline unobservable.
    missing = set(ids) - {r['cid'] for r in rows}
    errors = [line for line in p.stderr.splitlines() if line.strip()]
    if p.returncode and (not missing or len(errors) != len(missing) or
                         not all('No such object' in line for line in errors) or
                         not all(any(cid in line for line in errors) for cid in missing)):
        raise ValueError('baseline_unobservable')
    return sorted(rows, key=lambda r: r['cid'])


def regressions(before, after):
    """Existing containers that stopped, became unhealthy or were OOM-killed."""
    now = {r['cid']: r for r in after}
    bad = []
    for row in before:
        cur = now.get(row['cid'])
        if cur is None or cur['oom_killed'] and not row['oom_killed'] or \
                row['status'] == 'running' and cur['status'] != 'running' or \
                row['health'] == 'healthy' and cur['health'] not in ('healthy', None):
            bad.append(row['cid'])
    return bad


def swap_streak(samples):
    """Longest run of consecutive intervals with any swap-in/out change."""
    best = cur = 0
    for a, b in zip(samples, samples[1:]):
        if b['pswpin'] != a['pswpin'] or b['pswpout'] != a['pswpout']:
            cur += 1
            best = max(best, cur)
        else:
            cur = 0
    return best


def admission(scope, paths, *, duration=60.0, sample=host_sample, baseline=container_baseline,
              sleep=time.sleep, monotonic=time.monotonic, disk=shutil.disk_usage):
    before = baseline()
    samples = [sample()]
    while samples[-1]['monotonic'] - samples[0]['monotonic'] < duration:
        sleep(INTERVAL)
        samples.append(sample())
    after = baseline()
    free = {str(p): disk(p).free for p in paths}
    streak = swap_streak(samples)
    checks = dict(
        duration_s=round(samples[-1]['monotonic'] - samples[0]['monotonic'], 3),
        ram=min(s['available_ram_bytes'] for s in samples) >= ADMIT_RAM,
        disk=all(v >= ADMIT_DISK for v in free.values()),
        swap_strict_zero=swap_streak(samples) == 0,
        swap_max_consecutive_intervals=streak,
        swap_not_sustained=streak < STREAK,
        baseline=not regressions(before, after) and before == after,
    )
    checks['ram_min_gib'] = round(min(s['available_ram_bytes'] for s in samples) / GiB, 3)
    passed = checks['duration_s'] >= duration and all(
        checks[k] for k in ('ram', 'disk', 'swap_not_sustained', 'baseline'))
    return dict(schema_version=1, scope=scope, samples=samples, disk_free_bytes=free,
                baseline_before=before, baseline_after=after, checks=checks, passed=passed)


class Supervisor:
    """Watch one child via poll()/interrupt() callables until it exits."""

    def __init__(self, *, sample=host_sample, baseline=container_baseline, owned_oom=lambda: False,
                 sleep=time.sleep, monotonic=time.monotonic, wall=_wall, interval=INTERVAL):
        self.sample, self.baseline, self.owned_oom = sample, baseline, owned_oom
        self.sleep, self.monotonic, self.wall, self.interval = sleep, monotonic, wall, interval

    def _observe(self, fn):
        """One retry; persistent failure is a recorded stop condition, never a crash."""
        for _ in range(2):
            try:
                return fn()
            except Exception:
                continue
        return None

    def _sample(self):
        s = self._observe(self.sample)
        return s if s is not None else dict(monotonic=self.monotonic(), wall_utc=self.wall(),
                                            unavailable=True)

    def _condition(self, samples, reference):
        if samples[-1].get('unavailable'):
            return 'monitor_unavailable'
        samples = [s for s in samples if not s.get('unavailable')]
        tail = samples[-STREAK:]
        if len(tail) == STREAK and all(s['available_ram_bytes'] < ABORT_RAM for s in tail):
            return 'ram_below_8gib'
        if len(samples) > STREAK and swap_streak(samples[-(STREAK + 1):]) >= STREAK:
            return 'swap_sustained'
        oom = self._observe(self.owned_oom)
        if oom is None:
            return 'monitor_unavailable'
        if oom:
            return 'owned_oom'
        if reference is not None:
            current = self._observe(self.baseline)
            if current is None:
                return 'monitor_unavailable'
            if regressions(reference, current):
                return 'service_regression'
        return None

    def run(self, poll, interrupt, *, reference=None):
        record = dict(samples=[self._sample()], trigger=None, pre_signal_sample=None,
                      signal_record=None, exit=None, interrupted=False)
        samples = record['samples']
        while True:
            code = poll()
            if code is not None:
                record['exit'] = dict(returncode=code, observed_monotonic=self.monotonic(),
                                      observed_wall_utc=self.wall())
                return record
            self.sleep(self.interval)
            samples.append(self._sample())
            condition = self._condition(samples, reference)
            if condition is None:
                continue
            record['trigger'] = dict(condition=condition, detected_monotonic=samples[-1]['monotonic'],
                                     detected_wall_utc=samples[-1]['wall_utc'])
            fresh = self._sample()
            record['pre_signal_sample'] = fresh
            code = poll()
            if code is not None:
                record['signal_record'] = dict(attempted=False, reason='exited_before_signal')
                record['exit'] = dict(returncode=code, observed_monotonic=self.monotonic(),
                                      observed_wall_utc=self.wall())
                return record
            if self._condition(samples + [fresh], reference) is None:
                record['trigger']['cleared_on_repoll'] = True
                samples.append(fresh)
                record['trigger'] = None
                continue
            sent_m, sent_w = self.monotonic(), self.wall()
            try:
                outcome = interrupt()
            except Exception as e:  # recorded, never assumed delivered
                outcome = 'failed:' + type(e).__name__
            delivered = outcome == 'delivered'
            record['signal_record'] = dict(attempted=True, sent_monotonic=sent_m, sent_wall_utc=sent_w,
                                           outcome=outcome)
            deadline = self.monotonic() + 30
            while (code := poll()) is None and self.monotonic() < deadline:
                self.sleep(0.1)
            record['exit'] = None if code is None else dict(
                returncode=code, observed_monotonic=self.monotonic(), observed_wall_utc=self.wall())
            record['interrupted'] = delivered
            return record


def popen_interrupt(process):
    def interrupt():
        if process.poll() is not None:
            return 'not_running'
        os.killpg(process.pid, 15)
        return 'delivered'
    return interrupt


def docker_interrupt(cid, run=subprocess.run):
    def interrupt():
        r = run(['docker', 'kill', '--signal', 'KILL', cid], capture_output=True, timeout=10)
        return 'delivered' if r.returncode == 0 else 'failed:docker_kill'
    return interrupt
