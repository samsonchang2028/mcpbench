#!/usr/bin/env python3
"""Post-run structural checks for T044 probe artifacts (no secret reads)."""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT = ROOT / 'artifacts/admission/t044-probe-latest'


def fail(msg):
    print('FAIL:', msg, file=sys.stderr)
    raise SystemExit(1)


def main():
    base = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT
    adm = base / 'admission.json'
    if not adm.is_file():
        fail('missing admission.json')
    admission = json.loads(adm.read_text())
    if not admission.get('passed'):
        fail('admission did not pass')
    images = base / 'images.json'
    if not images.is_file():
        fail('missing images.json')
    head = json.loads(images.read_text()).get('head', '')
    git_head = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
    if head != git_head:
        fail(f'images head {head[:12]} != git {git_head[:12]}')
    attempts = sorted(base.glob('attempt-*.json'))
    if not attempts:
        fail('no attempt-*.json (live run not recorded)')
    latest = json.loads(attempts[-1].read_text())
    stamp = attempts[-1].stem.removeprefix('attempt-')
    monitor = base / f'monitor-{stamp}.json'
    if not monitor.is_file():
        fail(f'missing monitor-{stamp}.json')
    monitor_doc = json.loads(monitor.read_text())
    if monitor_doc.get('interrupted'):
        fail('monitor interrupted child')
    if latest.get('returncode') != 0:
        fail(f"launcher returncode {latest.get('returncode')}")
    print(json.dumps(dict(ok=True, admission_ram_min=admission['checks'].get('ram_min_gib'),
                          attempt=attempts[-1].name, supervision=monitor_doc.get('supervision_ended'))))


if __name__ == '__main__':
    main()