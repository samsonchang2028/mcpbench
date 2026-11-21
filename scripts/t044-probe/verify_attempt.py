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
    doc = json.loads(images.read_text())
    head, rows = doc.get('head', ''), doc.get('images', {})
    git_head = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
    if head != git_head:
        changed = subprocess.check_output(
            ['git', 'diff', '--name-only', head, git_head], cwd=ROOT, text=True).splitlines()
        prefixes = ('cmd/', 'internal/', 'launcher/', 'containers/', 'eval/', 'contracts/',
                      'go.mod', 'go.sum')
        if any(p == 'go.mod' or p == 'go.sum' or p.startswith(prefixes) for p in changed):
            fail(f'images stale since {head[:12]}; run build-only')
    for name, image_id in rows.items():
        try:
            actual = subprocess.check_output(
                ['docker', 'image', 'inspect', '-f', '{{.Id}}', f'mcpbench-{name}:paid-live'], text=True).strip()
        except subprocess.CalledProcessError:
            fail(f'missing mcpbench-{name}:paid-live')
        if actual != image_id:
            fail(f'docker tag drift for {name}')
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