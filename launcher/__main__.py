"""Admitted deterministic T019 entrypoint. Never calls the native model service."""
from datetime import datetime, timedelta, timezone
import hashlib
import json
import re
import os
from pathlib import Path
import secrets
import stat
import sys

from contracts.validate import load_bytes, load_file, validate
from eval.runner.artifacts import Artifacts
from .run import Launcher, utc
from .transport import DockerTransport

ROOT=Path(__file__).resolve().parents[1]


def private_bytes(path):
    path=Path(path).absolute()
    Artifacts(path.parent)  # owner-only and no symlink in any ancestor
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,'rb') as stream:
        info=os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode)!=0o600 or info.st_uid!=os.getuid():
            raise ValueError('private_file')
        raw=stream.read(1024**2+1)
    if not raw or len(raw)>1024**2:raise ValueError('private_limit')
    return raw


def main(argv=None):
    args=sys.argv[1:] if argv is None else argv
    if len(args)==2 and args[0]=='--hosted-config':
        return hosted_main(args[1])
    if len(args)==2 and args[0]=='--hosted-live':
        return hosted_main(args[1],live=True)
    if len(args)==4 and args[0]=='--hosted-config' and args[2]=='--retrieval':
        return hosted_main(args[1],retrieval=args[3])
    if len(args)==4 and args[0]=='--hosted-live' and args[2]=='--retrieval':
        return hosted_main(args[1],live=True,retrieval=args[3])
    if len(args)!=2 or args[0]!='--config':
        print('mcpbench: expected private launcher config',file=sys.stderr);return 2
    try:
        config=load_bytes(private_bytes(args[1]))
        if set(config)!={'schema_version','images','service_passfile','control_source','artifacts_parent','scenario'} or config['schema_version']!=1:
            raise ValueError('launch_config')
        scenario=config['scenario']
        if scenario not in {'smoke','wrong-write','lost-reply','reads10'}:raise ValueError('scripted_scenario')
        for key in ('service_passfile','control_source','artifacts_parent'):
            if type(config[key]) is not str or not Path(config[key]).is_absolute():raise ValueError('fixed_paths')
        # Validate the service-only credential's file boundary without reading or
        # copying its bytes into the evaluator or agent input trees.
        service=Path(config['service_passfile']);Artifacts(service.parent)
        info=service.lstat()
        if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode)!=0o600 or info.st_uid!=os.getuid():raise ValueError('service_credential')
        control={name:private_bytes(Path(config['control_source'])/name) for name in ('database.json','controller.pgpass','grader.pgpass')}
        # reads10 (T024): every one of the ten tools on the ten-tool invoice task.
        task=load_file(ROOT/'eval/fixtures/v1/tasks'/('baseline-invoice.json' if scenario=='reads10' else 'smoke-invoice.json'))
        fixture=load_file(ROOT/'eval/fixtures/v1/fixture.json')
        run_id='run-'+secrets.token_hex(12);attempt='attempt-'+secrets.token_hex(12)
        mapping=dict(schema_version=1,run_id=run_id,attempt_id=attempt,tenant_id=fixture['tenant_id'],
            principal_id=task['principal_id'],allowed_tools=task['permitted_tools'],
            schema_name='r_'+hashlib.sha256(run_id.encode()).hexdigest()[:32],phase='prepared',generation=0,
            not_after=utc(datetime.now(timezone.utc)+timedelta(seconds=300)),agent_token_sha256=None,
            verifier_token_sha256=None,verifier_scope=None,lock_marker=0,workflow_kind='draft_invoice')
        validate('RunMapping',mapping)
        script=(ROOT/'tests/integration/scripted-agent/main.go').read_bytes()
        model=dict(tag='scripted-t019-'+scenario,digest=hashlib.sha256(script+scenario.encode()).hexdigest(),
                   context_tokens=4096,output_tokens=512,temperature=0,seed=None,think=None,keep_alive=None)
        runtime=dict(mapping=mapping,idempotency_key='idem-'+secrets.token_hex(12),model=model,
                     trace_paths=['events/agent.jsonl','events/mcp.jsonl'])
        driver=DockerTransport(config['images'],service)
        driver.metadata=dict(images=config['images'],scenario=scenario,scripted=True,native_inference=False)
        launcher=Launcher(config['artifacts_parent'],driver)
        result=launcher.run(task,fixture,runtime,control)
        evaluation=Artifacts(launcher.paths['evaluator']).read(result['outputs']['evaluation'],'EvaluationResult')
        expected_original=scenario!='wrong-write'
        if result['original_pass']!=expected_original or not evaluation['comparison_valid']:
            raise ValueError('integration_assertions')
        print(json.dumps(dict(run_id=run_id,scenario=scenario,original_pass=result['original_pass'],
                              comparison_valid=evaluation['comparison_valid'],native_inference=False)))
        return 0
    except Exception:
        print('mcpbench: integration failed; preserve attempt and inspect quarantine',file=sys.stderr)
        return 1


def hosted_main(path, *, live=False, retrieval=None):
    """Explicit operator entry; only invoke after the applicable runtime gate.

    --hosted-live collects fresh provider evidence on the host and injects the
    T044 attestation and settlement verifiers. --hosted-config with --retrieval
    adds a trusted operator strategy/index pin (hosted v2 request). Without
    live, the default verifiers reject and grants stay held.
    """
    from .hosted import HostedDockerTransport, HostedLauncher, load_operator
    from .hosted_ledger import HostedLedger
    from .hosted_retrieval import load_selection
    try:
        selection=None if retrieval is None else load_selection(retrieval)
        verifiers={}
        if live:
            from .hosted_evidence import OpenRouterFetch, live_operator, load_plan
            plan=load_plan(path)
            ledger_root,key_ref=plan['ledger_root'],plan['key_ref']
        else:
            operator=load_operator(path)
            ledger_root,key_ref=operator['ledger_root'],operator['key_ref']
        ledger_root = Path(ledger_root)
        if ledger_root.joinpath('ledger.sqlite').is_file():
            ledger_cm = HostedLedger.open(ledger_root, key_ref=key_ref)
        else:
            ledger_cm = HostedLedger.create(ledger_root, key_ref=key_ref)
        with ledger_cm as ledger:
            if live:
                fetch=OpenRouterFetch(Path(plan['key_source_root'])/plan['key_file'])
                operator,proofs,settlement=live_operator(plan,ledger,fetch)
                verifiers=dict(proofs=proofs,settlement_verifier=settlement)
            else:
                operator=load_operator(path)
            from eval.fixtures.heldout import registered_tasks, task_path
            if operator['task_id'] not in registered_tasks():
                raise ValueError('unregistered_task')
            task=load_file(task_path(operator['task_id']))
            fixture=load_file(ROOT/'eval/fixtures/v1/fixture.json')
            run_id='run-'+secrets.token_hex(12);attempt='attempt-'+secrets.token_hex(12)
            if live and 'planned_run' in plan:
                run_id,attempt=plan['planned_run']['run_id'],plan['planned_run']['attempt_id']
            mapping=dict(schema_version=1,run_id=run_id,attempt_id=attempt,tenant_id=fixture['tenant_id'],
                principal_id=task['principal_id'],allowed_tools=task['permitted_tools'],
                schema_name='r_'+hashlib.sha256(run_id.encode()).hexdigest()[:32],phase='prepared',generation=0,
                not_after=utc(datetime.now(timezone.utc)+timedelta(seconds=300)),agent_token_sha256=None,
                verifier_token_sha256=None,verifier_scope=None,lock_marker=0,workflow_kind=task['expected_state']['kind'])
            validate('RunMapping',mapping)
            service=Path(operator['service_passfile']);Artifacts(service.parent)
            info=service.lstat()
            if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode)!=0o600 or info.st_uid!=os.getuid() or info.st_nlink!=1:
                raise ValueError('service_credential')
            control={name:private_bytes(Path(operator['control_source'])/name) for name in ('database.json','controller.pgpass','grader.pgpass')}
            driver=HostedDockerTransport(operator['images'],service)
            driver.catalog_size=10 if selection is None else selection.catalog_size
            driver.catalog_family='1' if selection is None else selection.catalog_family
            driver.metadata=dict(images=operator['images'],backend='openrouter',native_inference=False,scripted=False)
            launcher=HostedLauncher(operator['artifacts_parent'],driver,ledger,operator,selection=selection,**verifiers)
            result=launcher.run(task,fixture,dict(mapping=mapping,idempotency_key='idem-'+secrets.token_hex(12)),control)
        summary=dict(run_id=run_id,original_pass=result['original_pass'],backend='openrouter')
        if selection is not None:
            summary['strategy']=selection.strategy
        print(json.dumps(summary))
        return 0
    except Exception as error:
        reason=error.args[0] if isinstance(error,ValueError) and error.args else None
        code=reason if isinstance(reason,str) and reason.startswith('hosted_') and len(reason)<=64 and reason.replace('_','').isalnum() else type(error).__name__
        # Detail is printed only for short lowercase launcher phrases (no digits,
        # hyphens or other characters a key or token would contain).
        if (isinstance(error, ValueError) and isinstance(reason, str) and not code.startswith('hosted_')
                and re.fullmatch(r'[a-z][a-z_ ]{0,63}', reason)):
            print(f'mcpbench: hosted detail: {reason}', file=sys.stderr)
        print(f'mcpbench: hosted run blocked or incomplete ({code}); preserve ledger and attempt',file=sys.stderr)
        return 1

if __name__=='__main__':raise SystemExit(main())