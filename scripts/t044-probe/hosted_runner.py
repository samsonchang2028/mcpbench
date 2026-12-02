"""Shared admission, image build, and supervised --hosted-live execution."""
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import time
from decimal import Decimal

ROOT = Path(__file__).resolve().parents[2]
KEY = Path.home() / '.config/mcpbench-secrets/openrouter-api-key'
CONTROL = ROOT / 'artifacts/private/t019-20261109-01/control-template'
PASSFILE = ROOT / 'artifacts/private/t018-20261108-01/service.pgpass'
# One ledger per OpenRouter key, shared by every paid run on that key: admission
# requires key usage <= committed settlement and settlement requires key usage ==
# prior settlement + this run, so per-run ledgers would reject every run after the
# first charge and a rotated key cannot reuse its predecessor's ledger (BUG-083).
# Retired ledgers stay in place, read-only and never reopened:
#   key 1 'openrouter-key': artifacts/private/openrouter-ledger (expired 2026-11-28;
#   $0.33419728 settled, run-t051-014's zero-call reservation left open).
# The $10 lifetime tranche spans keys: the current key's provider-side limit may not
# exceed $10 minus what retired ledgers settled (enforced in credits_ok).
RETIRED_SETTLED_USD = Decimal('0.33419728')
KEY_LIMIT_MAX_USD = Decimal('10') - RETIRED_SETTLED_USD
KEY_REF = 'openrouter-key-2'
SHARED_LEDGER = ROOT / 'artifacts/private/openrouter-ledger-k2'
RETIRED_LEDGERS = (ROOT / 'artifacts/private/openrouter-ledger',)
DECL = dict(account_zdr_enforced=True, data_collection='deny', optional_logging=False, byok=False,
            dedicated_key=True, other_consumers=False)


@dataclass(frozen=True)
class HostedRunConfig:
    out_dir: Path
    image_tag: str
    task_id: str
    admit_scope: str
    private_dir_prefix: str
    budgets: dict
    # Trusted operator retrieval selection (launcher --retrieval). None keeps the
    # legacy smoke3 exposure, which only admits the three smoke tools.
    retrieval: dict | None = None
    # T045: one artifacts parent for every planned attempt, and the frozen
    # run-plan IDs for this attempt (launcher live-plan `planned_run`).
    artifacts_parent: Path | None = None
    planned_run: dict | None = None
    # Hosted inference profile (contracts/hosted_validate.py PROFILES). The P1
    # defaults keep every existing runner's live plan byte-identical; T048 sets
    # the P2 Gemma pair. load_plan rejects any other pair or budget mix.
    model_id: str = 'openai/gpt-oss-20b'
    provider_slug: str = 'amazon-bedrock/eu-west-1'


def require(ok, code):
    if not ok:
        raise SystemExit(code)


def credits_ok(attempts=10, wait_s=30):
    # Runs before admission, reservation or any attempt artifact, so a transient
    # transport failure (e.g. DNS gaierror, BUG-075) is retried, never assumed.
    from budget import BudgetUnavailable, snapshot
    for i in range(attempts):
        try:
            snap = snapshot(KEY)
            if snap['key_limit_usd'] > KEY_LIMIT_MAX_USD:  # BUG-083: lifetime tranche across keys
                raise SystemExit(f'key limit exceeds remaining lifetime tranche ({KEY_LIMIT_MAX_USD} USD); lower it')
            return snap['effective_remaining_usd'] > 0
        except BudgetUnavailable as exc:
            if 'transport error' not in str(exc) or i == attempts - 1:
                raise
            print(json.dumps(dict(credits_check_retry=i + 1, error=str(exc))), file=sys.stderr, flush=True)
            time.sleep(wait_s)


def db_ready():
    out = subprocess.check_output(
        ['docker', 'ps', '--filter', 'label=com.docker.compose.project=mcpbench',
         '--filter', 'label=com.docker.compose.service=db', '--format', '{{.Status}}'], text=True).strip()
    require(out and 'healthy' in out, 5)


def admit(cfg: HostedRunConfig, *, retries=3, pause_s=45):
    sys.path.insert(0, str(ROOT))
    from launcher import resource_monitor as rm
    paths = [str(ROOT), '/var/lib/docker']
    cfg.out_dir.mkdir(parents=True, exist_ok=True)
    last = None
    for attempt in range(1, retries + 1):
        doc = rm.admission(cfg.admit_scope, paths)
        last = doc
        (cfg.out_dir / f'admission-attempt-{attempt}.json').write_text(json.dumps(doc, indent=1, default=str))
        if doc['passed']:
            (cfg.out_dir / 'admission.json').write_text(json.dumps(doc, indent=1, default=str))
            return doc
        checks = doc.get('checks', {})
        if (attempt < retries and not checks.get('ram') and checks.get('disk') and checks.get('baseline')
                and checks.get('swap_not_sustained')):
            time.sleep(pause_s)
    require(last is not None and last['passed'], 3)


def private_dir(path):
    path = Path(path)
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = path.stat()
    require(stat.S_IMODE(info.st_mode) == 0o700 and info.st_uid == os.getuid(), 2)
    return path


def build_images(cfg: HostedRunConfig):
    head = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
    require(not subprocess.check_output(['git', 'status', '--porcelain', '--untracked-files=no'], cwd=ROOT, text=True).strip(), 2)
    rows = {}
    for name, dockerfile, target in (('evaluator', 'containers/evaluator.Dockerfile', None),
                                     ('mcp', 'containers/go.Dockerfile', 'mcp'),
                                     ('gateway', 'containers/go.Dockerfile', 'gateway'),
                                     ('agent', 'containers/go.Dockerfile', 'agent')):
        tag = f'mcpbench-{name}:{cfg.image_tag}'
        cmd = ['docker', 'build', '--pull=false']
        if target:
            cmd += ['--target', target]
        cmd += ['-f', str(ROOT / dockerfile), '-t', tag, str(ROOT)]
        subprocess.check_call(cmd, cwd=ROOT)
        rows[name] = subprocess.check_output(['docker', 'image', 'inspect', '-f', '{{.Id}}', tag], text=True).strip()
    doc = dict(head=head, images=rows, built_at=datetime.now(timezone.utc).isoformat())
    (cfg.out_dir / 'images.json').write_text(json.dumps(doc, indent=1))
    return rows


def owned_cids():
    return subprocess.check_output(
        ['docker', 'ps', '-aq', '--filter', 'label=org.mcpbench.owner=mcpbench'], text=True).strip().split()


def cleanup_owned():
    """Drop stale owned mcp/gateway containers so loopback :18081 is not hijacked."""
    for cid in owned_cids():
        if cid:
            subprocess.run(['docker', 'rm', '-f', cid], capture_output=True, timeout=30)


def owned_oom():
    for cid in owned_cids():
        r = subprocess.run(['docker', 'inspect', '--format', '{{.State.OOMKilled}}', cid],
                           capture_output=True, text=True, timeout=10)
        if r.returncode == 0 and r.stdout.strip() == 'true':
            return True
    return False


def write_plan(cfg: HostedRunConfig, images, run_root):
    run_root = private_dir(run_root)
    ledger = private_dir(SHARED_LEDGER)
    evidence = private_dir(run_root / 'evidence')
    artifacts = private_dir(cfg.artifacts_parent or run_root / 'attempts')
    plan = dict(
        schema_version=1, kind='mcpbench.hosted-live-plan', images=images,
        service_passfile=str(PASSFILE), control_source=str(CONTROL),
        artifacts_parent=str(artifacts), ledger_root=str(ledger),
        key_ref=KEY_REF, key_source_root=str(KEY.parent),
        key_file=KEY.name, evidence_root=str(evidence),
        task_id=cfg.task_id, model_id=cfg.model_id,
        provider_slug=cfg.provider_slug, budgets=cfg.budgets, declarations=DECL)
    if cfg.planned_run is not None:
        plan['planned_run'] = dict(cfg.planned_run)
    plan_path = run_root / 'live-plan.json'
    fd = os.open(plan_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'w') as stream:
        json.dump(plan, stream, indent=1)
        stream.write('\n')
    return plan_path


def write_selection(cfg: HostedRunConfig, run_root):
    path = Path(run_root) / 'retrieval-selection.json'
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'w') as stream:
        json.dump(cfg.retrieval, stream, sort_keys=True)
        stream.write('\n')
    return path


def supervised_launch(cfg: HostedRunConfig, plan_path, stamp, selection=None):
    sys.path.insert(0, str(ROOT))
    from launcher import resource_monitor as rm
    reference = rm.container_baseline()
    env = os.environ.copy()
    env['PYTHONPATH'] = str(ROOT)
    proc = subprocess.Popen(
        [str(ROOT / '.venv/bin/python'), '-m', 'launcher', '--hosted-live', str(plan_path)]
        + ([] if selection is None else ['--retrieval', str(selection)]),
        cwd=ROOT, env=env, start_new_session=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def interrupt():
        outcome = rm.popen_interrupt(proc)()
        for cid in owned_cids():
            subprocess.run(['docker', 'kill', '--signal', 'KILL', cid], capture_output=True, timeout=10)
        return outcome

    monitor = rm.Supervisor(owned_oom=owned_oom).run(proc.poll, interrupt, reference=reference)
    (cfg.out_dir / f'monitor-{stamp}.json').write_text(json.dumps(monitor, indent=1, default=str))
    try:
        out, err = proc.communicate(timeout=600)
    except subprocess.TimeoutExpired:
        proc.kill()
        out, err = proc.communicate()
    code = monitor['exit']['returncode'] if monitor.get('exit') else proc.returncode
    return code, out.decode('utf-8', errors='replace').strip(), err.decode('utf-8', errors='replace').strip(), monitor


def run(cfg: HostedRunConfig, mode='run'):
    require(PASSFILE.is_file() and CONTROL.is_dir() and KEY.is_file(), 2)
    if mode == 'build-only':
        admit(cfg)
        build_images(cfg)
        print(json.dumps(json.loads((cfg.out_dir / 'images.json').read_text()), indent=1))
        return 0
    if not credits_ok():
        from budget import snapshot
        snap = snapshot()
        print(json.dumps(dict(error='no_effective_credits', account_remaining=str(snap['account_remaining']),
                            effective_remaining_usd=str(snap['effective_remaining_usd']))), file=sys.stderr)
        raise SystemExit(4)
    db_ready()
    admit(cfg)
    images = build_images(cfg)
    cleanup_owned()
    stamp = datetime.now(timezone.utc).strftime('%Y%m%d-%H%M')
    plan = write_plan(cfg, images, ROOT / f'artifacts/private/{cfg.private_dir_prefix}-{stamp}')
    selection = None if cfg.retrieval is None else write_selection(cfg, plan.parent)
    code, stdout, stderr, monitor = supervised_launch(cfg, plan, stamp, selection)
    cleanup_owned()
    record = dict(plan=str(plan), retrieval=cfg.retrieval, returncode=code, stdout=stdout, stderr=stderr,
                  monitor_trigger=monitor.get('trigger'), interrupted=monitor.get('interrupted'),
                  supervision_ended=monitor.get('supervision_ended'))
    (cfg.out_dir / f'attempt-{stamp}.json').write_text(json.dumps(record, indent=1))
    print(json.dumps(record, indent=1))
    if monitor.get('interrupted'):
        return 6
    return code