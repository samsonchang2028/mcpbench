"""Synthetic hosted launch lifecycle: no Docker, SQL service, network or real key."""
from copy import deepcopy
from datetime import timedelta
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from contracts.validate import canonical_bytes, canonical_hash, load_bytes, load_file
from contracts.hosted_runtime_validate import runtime_task, validate as runtime_validate
from eval.runner.artifacts import Artifacts
from eval.runner.test_lifecycle import ScriptedBackend
from eval.runner import test_lifecycle as lifecycle_fixtures
from launcher.hosted import HostedLauncher, HostedDockerTransport, PinnedEvidenceStore, PrivateSources
from launcher.hosted_ledger import HostedLedger
from launcher.test_hosted_ledger import fictional_verifier
from eval.runner.hosted import contains_key_material
from launcher.test_run import ScriptedTransport, Clock
from launcher.transport import Outcome

ROOT=Path(__file__).resolve().parents[1]


class FakeProofs:
    def verify(self,*_): pass


class SyntheticLauncher(HostedLauncher):
    def admission_from_proofs(self,config,mapping,before,now):
        value=load_file(ROOT/'contracts/hosted/v1/admission.example.json')
        value.update(run_id=mapping['run_id'],attempt_id=mapping['attempt_id'],ledger_hash=canonical_hash(before),config_hash=canonical_hash(config))
        for name in ('admitted_at','endpoint_checked_at','privacy_checked_at','compatibility_checked_at','key_checked_at'):
            value[name]=now.isoformat().replace('+00:00','Z')
        return value


class SyntheticTransport(ScriptedTransport):
    def bind_hosted(self,sources,launch): self.launch=launch
    def execute(self,child,phase,paths,timeout,quota):
        if child!='agent':
            outcome=super().execute(child,phase,paths,timeout,quota)
            if child=='verifier':
                target=paths['verifier-output']/'transport/events.jsonl'
                events=[load_bytes(line) for line in target.read_bytes().splitlines()]
                stream=str(uuid4())
                for event in events:event.update(schema_version=2,stream_id=stream)
                target.write_bytes(b''.join(canonical_bytes(e)+b'\n' for e in events))
            return outcome
        self.calls.append((child,phase,timeout))
        invocation=load_bytes((paths['agent-input']/'transport/request.json').read_bytes())
        base=load_file(ROOT/'contracts/hosted/v1/bundle.example.json')
        request=invocation['request']
        bind={key:request[key] for key in ('run_id','attempt_id','config_hash','admission_hash','grant_id')}
        result=deepcopy(base['result']);result.update(bind)
        result['agent_result'].update(run_id=request['run_id'],attempt_id=request['attempt_id'])
        self.backend.tables=deepcopy(self.backend.saved['tables'])
        result['agent_result']['final_answer']['invoice_id']=self.backend.saved['tables']['invoices'][0]['invoice_id']
        agent_stream,hosted_stream=str(uuid4()),str(uuid4())
        calls=deepcopy(base['calls'])
        for call in calls:call.update(bind,stream_id=hosted_stream,agent_stream_id=agent_stream)
        records=deepcopy(base['trace']['records'])
        for event in records:event.update(bind,stream_id=hosted_stream,agent_stream_id=agent_stream)
        core=dict(schema_version=2,stream_id=agent_stream,run_id=request['run_id'],attempt_id=request['attempt_id'],
                  source='agent',timestamp=self.clock.wall().isoformat().replace('+00:00','Z'),event_id='agent-1',sequence=1,
                  event_type='agent.finished',phase='agent',status='ok',elapsed_ms=20,data={'result':result['agent_result']})
        output=Artifacts(paths['agent-output'])
        output.write('transport/result.json',result['agent_result'],contract='AgentResult')
        output.write('transport/hosted-result.json',result,contract='HostedResult')
        for name,rows in [('events.jsonl',[core]),('hosted-events.jsonl',records),('hosted-calls.jsonl',calls)]:
            output.write_bytes('transport/'+name,b''.join(canonical_bytes(row)+b'\n' for row in rows))
        mcp=lifecycle_fixtures.LifecycleTests.invoice_trace(None,self.backend)
        mcp_stream=str(uuid4())
        for row in mcp:row.update(schema_version=2,stream_id=mcp_stream)
        Artifacts(paths['mcp-output']).write_bytes('trace/events.jsonl',b''.join(canonical_bytes(e)+b'\n' for e in mcp))
        self.clock.now+=.001
        return Outcome(0,True,'exited',None,self.clock.now)


class HostedTests(unittest.TestCase):
    def test_runtime_metadata_retains_frozen_oracle_hash(self):
        backend=ScriptedBackend();config=load_file(ROOT/'contracts/hosted/v1/config.example.json')
        task=runtime_task(backend.task,config)
        self.assertEqual(task['source_task_hash'],canonical_hash(backend.task))
        self.assertEqual(task['budgets']['context_tokens'],8192)
        self.assertEqual(backend.task['budgets']['context_tokens'],4096)
        task['budgets']['output_tokens']=512
        with self.assertRaises(ValueError):runtime_validate('HostedRuntimeTask',task)

    def test_default_missing_proof_store_fails_closed(self):
        with tempfile.TemporaryDirectory() as root:
            with self.assertRaises(ValueError):PinnedEvidenceStore(root,{})

    @unittest.skipUnless(os.getuid()==1000 and os.getgid()==1000,'fixed launch identity requires UID/GID1000')
    def test_complete_hosted_lifecycle_preserves_oracle_and_exact_cost(self):
        with tempfile.TemporaryDirectory() as root:
            os.chmod(root,0o700);root=Path(root)
            keyroot=root/'keys';keyroot.mkdir(mode=0o700)
            key=keyroot/'fictional';key.write_bytes(b'FICTIONAL-TEST-NOT-A-CREDENTIAL');key.chmod(0o400)
            parent=root/'runs';parent.mkdir(mode=0o700)
            clock=Clock();backend=ScriptedBackend();transport=SyntheticTransport(clock,backend)
            operator=dict(hosted_config=load_file(ROOT/'contracts/hosted/v1/config.example.json'),key_ref='fictional-key-reference',key_source_root=str(keyroot),key_file='fictional')
            with HostedLedger.create(root/'ledger',key_ref=operator['key_ref']) as ledger:
                launcher=SyntheticLauncher(parent,transport,ledger,operator,proofs=FakeProofs(),settlement_verifier=fictional_verifier,monotonic=clock.mono,wall=clock.wall)
                final=launcher.run(backend.task,backend.fixture,dict(mapping=deepcopy(backend.mapping),idempotency_key=backend.scope.idempotency_key),{'database.json':b'{}','controller.pgpass':b'fictional-controller','grader.pgpass':b'fictional-grader'})
                evaluation=Artifacts(launcher.paths['evaluator']).read(final['outputs']['evaluation'],'EvaluationResult')
                self.assertTrue(final['original_pass'])
                self.assertTrue(evaluation['comparison_valid'])
                self.assertEqual(evaluation['metrics']['cost_usd'],0.000000220)
                self.assertEqual(ledger.snapshot()['grants'][0]['settled_nano_usd'],220)
                self.assertEqual(backend.tables,backend.seed)
                command=HostedDockerTransport({'agent':'sha256:'+'a'*64,'evaluator':'sha256:'+'b'*64,'mcp':'sha256:'+'c'*64,'gateway':'sha256:'+'d'*64},'/fictional/service')
                command.bind_hosted(launcher.sources,transport.launch)
                verifier=command.command('verifier','verify',launcher.paths)
                self.assertNotIn('openrouter-api-key',' '.join(verifier))

    @unittest.skipUnless(os.getuid()==1000 and os.getgid()==1000,'fixed launch identity requires UID/GID1000')
    def test_settlement_ack_write_failure_reports_committed_charge_and_invalid_comparison(self):
        write=Artifacts.write
        def fail_ack(files,path,*args,**kwargs):
            if path=='evidence/hosted-settled.json':
                raise OSError('synthetic_ack_write_failure')
            return write(files,path,*args,**kwargs)
        with tempfile.TemporaryDirectory() as root:
            os.chmod(root,0o700);root=Path(root)
            keyroot=root/'keys';keyroot.mkdir(mode=0o700)
            key=keyroot/'fictional';key.write_bytes(b'FICTIONAL-TEST-NOT-A-CREDENTIAL');key.chmod(0o400)
            parent=root/'runs';parent.mkdir(mode=0o700)
            clock=Clock();backend=ScriptedBackend();transport=SyntheticTransport(clock,backend)
            operator=dict(hosted_config=load_file(ROOT/'contracts/hosted/v1/config.example.json'),key_ref='fictional-key-reference',key_source_root=str(keyroot),key_file='fictional')
            with HostedLedger.create(root/'ledger',key_ref=operator['key_ref']) as ledger:
                launcher=SyntheticLauncher(parent,transport,ledger,operator,proofs=FakeProofs(),settlement_verifier=fictional_verifier,monotonic=clock.mono,wall=clock.wall)
                with patch.object(Artifacts,'write',fail_ack):
                    final=launcher.run(backend.task,backend.fixture,dict(mapping=deepcopy(backend.mapping),idempotency_key=backend.scope.idempotency_key),{'database.json':b'{}','controller.pgpass':b'fictional-controller','grader.pgpass':b'fictional-grader'})
                evaluation=Artifacts(launcher.paths['evaluator']).read(final['outputs']['evaluation'],'EvaluationResult')
                self.assertTrue(final['original_pass'])
                self.assertFalse(evaluation['comparison_valid'])
                self.assertTrue((launcher.files.root/'evidence/hosted-bundle.json').is_file())
                self.assertTrue((launcher.files.root/'evidence/hosted-metrics.json').is_file())
                self.assertFalse((launcher.files.root/'evidence/hosted-settled.json').exists())
                self.assertEqual(ledger.snapshot()['grants'][0]['settled_nano_usd'],220)
                self.assertEqual(ledger.snapshot()['grants'][0]['state'],'settled')
                incomplete=launcher.host.load('journal/hosted-incomplete.json')
                self.assertEqual(incomplete,dict(schema_version=1,reason='hosted_evidence_incomplete',
                    settlement_status='committed',reservation_released=True,settlement_acknowledged=False))

    @unittest.skipUnless(os.getuid()==1000 and os.getgid()==1000,'fixed launch identity requires UID/GID1000')
    def test_default_settlement_holds_agent_reported_costs_unverified(self):
        with tempfile.TemporaryDirectory() as root:
            os.chmod(root,0o700);root=Path(root)
            keyroot=root/'keys';keyroot.mkdir(mode=0o700)
            key=keyroot/'fictional';key.write_bytes(b'FICTIONAL-TEST-NOT-A-CREDENTIAL');key.chmod(0o400)
            parent=root/'runs';parent.mkdir(mode=0o700)
            clock=Clock();backend=ScriptedBackend();transport=SyntheticTransport(clock,backend)
            operator=dict(hosted_config=load_file(ROOT/'contracts/hosted/v1/config.example.json'),key_ref='fictional-key-reference',key_source_root=str(keyroot),key_file='fictional')
            with HostedLedger.create(root/'ledger',key_ref=operator['key_ref']) as ledger:
                launcher=SyntheticLauncher(parent,transport,ledger,operator,proofs=FakeProofs(),monotonic=clock.mono,wall=clock.wall)
                final=launcher.run(backend.task,backend.fixture,dict(mapping=deepcopy(backend.mapping),idempotency_key=backend.scope.idempotency_key),{'database.json':b'{}','controller.pgpass':b'fictional-controller','grader.pgpass':b'fictional-grader'})
                evaluation=Artifacts(launcher.paths['evaluator']).read(final['outputs']['evaluation'],'EvaluationResult')
                self.assertTrue(final['original_pass'])
                # BUG-063: settlement is enforced by the export, not the evaluation;
                # the cost basis and the ledger hold still say unverified.
                self.assertTrue(evaluation['comparison_valid'])
                self.assertTrue(evaluation['metrics']['cost_basis'].startswith('agent-reported unverified'))
                grant=ledger.snapshot()['grants'][0]
                self.assertEqual((grant['state'],grant['settled_nano_usd'],grant['outstanding_nano_usd']),('unknown',0,grant['granted_nano_usd']))
                settled=launcher.files.load('evidence/hosted-settled.json')
                self.assertFalse(settled['settlement_verified'])
                self.assertNotEqual(settled['ledger_hash'],settled['proposed_ledger_hash'])
                self.assertEqual(launcher.host.load('journal/hosted-incomplete.json')['reason'],'hosted_settlement_unverified')

    @unittest.skipUnless(os.getuid()==1000 and os.getgid()==1000,'fixed launch identity requires UID/GID1000')
    def test_failed_freshness_recheck_strands_no_reservation(self):
        class StaleAtLaunch(FakeProofs):
            calls=0
            def verify(self,*_):
                StaleAtLaunch.calls+=1
                if StaleAtLaunch.calls>1:raise ValueError('hosted_evidence_stale')
        with tempfile.TemporaryDirectory() as root:
            os.chmod(root,0o700);root=Path(root)
            parent=root/'runs';parent.mkdir(mode=0o700)
            clock=Clock();backend=ScriptedBackend();transport=SyntheticTransport(clock,backend)
            operator=dict(hosted_config=load_file(ROOT/'contracts/hosted/v1/config.example.json'),key_ref='fictional-key-reference',key_source_root=str(root/'keys'),key_file='fictional')
            with HostedLedger.create(root/'ledger',key_ref=operator['key_ref']) as ledger:
                initial=ledger.snapshot()
                launcher=SyntheticLauncher(parent,transport,ledger,operator,proofs=StaleAtLaunch(),monotonic=clock.mono,wall=clock.wall)
                with self.assertRaises(ValueError):
                    launcher.run(backend.task,backend.fixture,dict(mapping=deepcopy(backend.mapping),idempotency_key=backend.scope.idempotency_key),{'database.json':b'{}','controller.pgpass':b'fictional-controller','grader.pgpass':b'fictional-grader'})
                self.assertEqual(ledger.snapshot(),initial)
                self.assertFalse(any(call[0]=='agent' for call in transport.calls))

    def test_key_shaped_material_detected_without_echo(self):
        for raw in (b'{"x":"sk-or-v1-fictional"}',b'{"x":"\\u0073k-or-v1-fictional"}',b'Authorization: Bearer abcdefghijklmnopqrstuvwx'):
            with self.subTest(raw=len(raw)):self.assertTrue(contains_key_material(raw))
        self.assertFalse(contains_key_material(b'{"invoice_id":"inv-1"}'))

    def test_fictional_example_receipt_rejected(self):
        from launcher.hosted import fictional_example_hashes
        hashes=fictional_example_hashes()
        for name in ('config.example.json','admission.example.json','bundle.example.json'):
            self.assertIn(canonical_hash(load_file(ROOT/'contracts/hosted/v1'/name)),hashes)

    def test_receipt_contract_requires_collection_attestation(self):
        receipt=dict(schema_version=1,kind='key',source='authenticated_provider_metadata',checked_at='2026-01-01T00:00:00Z',
                     collection_run_id='collection-run',attestation_sha256='0'*64,claims={})
        runtime_validate('HostedEvidenceReceipt',receipt)
        for field in ('collection_run_id','attestation_sha256'):
            with self.subTest(field=field):
                bad=deepcopy(receipt);bad.pop(field)
                with self.assertRaises(ValueError):runtime_validate('HostedEvidenceReceipt',bad)
        bad=deepcopy(receipt);bad['collection_run_id']=''
        with self.assertRaises(ValueError):runtime_validate('HostedEvidenceReceipt',bad)
