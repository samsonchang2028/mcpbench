"""Offline typed launcher proofs. Scripted backend/children never prove live SQL."""
from copy import deepcopy
from datetime import timedelta
import os
from pathlib import Path
import tempfile
import time
import unittest
import unittest.mock
from unittest.mock import patch

from contracts.validate import canonical_bytes, load_bytes, validate
from eval.runner import Artifacts, Evaluator, Budget
from eval.runner.test_lifecycle import ScriptedBackend, NOW, example
from eval.runner import test_lifecycle as fixtures
from launcher.run import Launcher
from launcher.transport import DockerTransport, Outcome


class DockerLoggingTests(unittest.TestCase):
    def setUp(self):
        self.driver=DockerTransport({'agent':'sha256:'+'a'*64,'evaluator':'sha256:'+'b'*64,
                                     'mcp':'sha256:'+'c'*64,'gateway':'sha256:'+'d'*64},'/nonexistent/service.pgpass')
        root=Path('/nonexistent/mcpbench-test')
        self.paths={name:root/name for name in ('control','evaluator','mcp-control','mcp-output',
                    'agent-input','agent-output','verifier-input','verifier-output')}

    def assert_bounded_local_logs(self, command):
        self.assertEqual(command[command.index('--log-driver')+1],'local')
        self.assertEqual([command[i+1] for i,arg in enumerate(command) if arg=='--log-opt'],
                         ['max-size=1m','max-file=1','compress=false'])

    def test_child_phase_commands_disable_compression_with_one_log_file(self):
        for child,phase in [('agent','run'),('verifier','verify'),('evaluator','prepare'),
                            ('evaluator','settle-grade'),('evaluator','finalize')]:
            with self.subTest(child=child,phase=phase):
                self.assert_bounded_local_logs(self.driver.command(child,phase,self.paths))

    def test_mcp_start_command_disables_compression_with_one_log_file(self):
        # Stop at the subprocess boundary: no Docker, files or health calls occur.
        with patch('launcher.transport.subprocess.run',side_effect=RuntimeError('captured_command')) as run:
            with self.assertRaisesRegex(RuntimeError,'captured_command'):
                self.driver.start_mcp(self.paths,time.monotonic()+1,lambda:None)
        run.assert_called_once()
        self.assert_bounded_local_logs(run.call_args.args[0])


class Clock:
    now = 0
    def mono(self): return self.now
    def wall(self): return NOW+timedelta(seconds=self.now)


class ScriptedTransport:
    def __init__(self, clock, backend):
        self.clock,self.backend=clock,backend
        self.calls=[]
        self.fail=None
        self.unreaped=False
        self.bad_trace=None
        self.no_mcp_trace=False

    def execute(self, child, phase, paths, timeout, quota):
        self.calls.append((child,phase,timeout))
        if self.fail == phase:
            return Outcome(1,True,'exited',None,self.clock.now)
        files=Artifacts(paths['evaluator'])
        if child=='evaluator':
            request=load_bytes((paths['control']/'request.json').read_bytes())
            value=Evaluator(files,self.backend,monotonic=self.clock.mono,wall_clock=self.clock.wall).invoke(request)
            code=int(value['action'] in {'blocked','quarantine'})
        else:
            output=Artifacts(paths[child+'-output'])
            request=load_bytes((paths[child+'-input']/'transport/request.json').read_bytes())
            if child=='agent':
                self.backend.tables=deepcopy(self.backend.saved['tables'])
                result=example('agent-result')
                result.update(run_id=request['run_id'],attempt_id=request['attempt_id'])
                event=dict(schema_version=1,run_id=request['run_id'],attempt_id=request['attempt_id'],source='agent',
                           timestamp=self.clock.wall().isoformat().replace('+00:00','Z'),event_id='agent-1',sequence=1,
                           event_type='agent.finished',phase='agent',status='ok',elapsed_ms=1,data={'result':result})
                output.write_bytes('transport/events.jsonl',canonical_bytes(event)+b'\n')
                events=fixtures.LifecycleTests.invoice_trace(None,self.backend)
                if not self.no_mcp_trace:
                    Artifacts(paths['mcp-output']).write_bytes('trace/events.jsonl',b''.join(canonical_bytes(e)+b'\n' for e in events))
            else:
                result=example('verifier-result')
                for key in ('run_id','attempt_id','task_id','task_hash','config_hash','budget','invoice_id','idempotency_key','original_request_hash'):
                    result[key]=request[key]
                result['budget']=Budget(request['budget'],monotonic=self.clock.mono,wall_clock=self.clock.wall).observation()
                # Verifier's independent agent producer starts at sequence1.
                event=dict(schema_version=1,run_id=request['run_id'],attempt_id=request['attempt_id'],source='agent',
                    timestamp=self.clock.wall().isoformat().replace('+00:00','Z'),event_id='agent-1',sequence=1,
                    event_type='tool.started',phase='verification',status='ok',elapsed_ms=1,call_id='verify-test',
                    data={'tool_id':'billing_create_draft_invoice','arguments':request['original_arguments'],'retry_index':0})
                terminal={**event,'event_id':'agent-2','sequence':2,'event_type':'tool.completed','data':{
                    'tool_id':'billing_create_draft_invoice','duration_ms':1,'tool_result':result['checks'][0]['tool_result']}}
                output.write_bytes('transport/events.jsonl',canonical_bytes(event)+b'\n'+canonical_bytes(terminal)+b'\n')
            output.write('transport/result.json',result,contract='AgentResult' if child=='agent' else 'VerifierResult')
            if self.bad_trace==child:(output.root/'transport/events.jsonl').write_bytes(b'{}\n')
            code=0
        self.clock.now+=.001
        return Outcome(code,not self.unreaped,'exited' if not self.unreaped else 'timed_out',None,self.clock.now)


class LauncherTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        os.chmod(self.tmp.name,0o700)
        self.clock=Clock();self.backend=ScriptedBackend()
        self.transport=ScriptedTransport(self.clock,self.backend)
        self.config=dict(mapping=deepcopy(self.backend.mapping),idempotency_key=self.backend.scope.idempotency_key,
                         model=example('agent-request')['model'],trace_paths=['events/agent.jsonl','events/mcp.jsonl'])
        self.control={'database.json':b'{}','controller.pgpass':b'synthetic-controller','grader.pgpass':b'synthetic-grader'}
        self.launcher=Launcher(self.tmp.name,self.transport,monotonic=self.clock.mono,wall=self.clock.wall)

    def run_attempt(self):
        return self.launcher.run(self.backend.task,self.backend.fixture,self.config,self.control)

    def test_typed_complete_and_restart_barrier(self):
        result=self.run_attempt()
        self.assertEqual(result['action'],'complete')
        self.assertTrue(result['original_pass'])
        files=Artifacts(self.launcher.paths['evaluator'])
        evaluation=files.read(result['outputs']['evaluation'],'EvaluationResult')
        self.assertTrue(evaluation['comparison_valid'])
        self.assertEqual(self.backend.tables,self.backend.seed)
        journal=Artifacts(self.launcher.root)
        chain=journal.load('journal/control-chain.json','ControlChain')
        self.assertEqual(len(chain['exits']),5)
        summary=journal.load('evidence/host-metrics.json')
        self.assertEqual(summary['lifecycle_latency_ms'], self.clock.now*1000)
        self.assertEqual(summary['evaluation_ref']['sha256'], result['outputs']['evaluation']['sha256'])
        self.assertEqual(summary['config_hash'], result['config_hash'])
        self.assertEqual(summary['campaign']['attempted_tasks'], 1)
        self.assertIsNone(evaluation['metrics']['lifecycle_latency_ms'])
        self.assertEqual((self.launcher.paths['control']/'result.json').read_bytes(),
                         (files.root/'control/finalize-result.json').read_bytes())
        self.assertEqual([x[:2] for x in self.transport.calls],[('evaluator','prepare'),('agent','run'),('evaluator','settle-grade'),('verifier','verify'),('evaluator','finalize')])
        self.assertTrue(all(timeout<=(10 if child=='evaluator' else 5) for child,phase,timeout in self.transport.calls if phase not in {'prepare','run'}))
        with self.assertRaises(FileExistsError):self.run_attempt()
        self.assertEqual(len(self.transport.calls),5)

    def test_evaluator_failure_outcomes_retain_exit_without_progression(self):
        scenarios = ('quarantine', 'missing', 'malformed', 'identity', 'budget',
                     'signaled', 'timed_out', 'unreaped', 'spawn_failed', 'expired', 'overdue', 'quota')
        for scenario in scenarios:
            with self.subTest(scenario=scenario):
                fixture = LauncherTests()
                fixture.setUp()
                try:
                    if scenario == 'quarantine':
                        fixture.backend.unknown = 'agent'
                    execute = fixture.transport.execute
                    def outcome(child, phase, paths, timeout, quota):
                        observed = execute(child, phase, paths, timeout, quota)
                        if child != 'evaluator' or phase != 'settle-grade':
                            return observed
                        target = paths['evaluator']/'control/settle-grade-result.json'
                        if scenario == 'missing':
                            target.unlink()
                        elif scenario == 'malformed':
                            target.write_bytes(b'{}\n')
                        elif scenario in {'identity', 'budget'}:
                            result = load_bytes(target.read_bytes())
                            if scenario == 'identity':
                                result['request_id'] = 'wrong-request'
                            else:
                                result['budget']['anchor_id'] = 'wrong-anchor'
                            target.write_bytes(canonical_bytes(result)+b'\n')
                        elif scenario == 'signaled':
                            return Outcome(None, True, 'terminated', 'SIGKILL', observed.ended_monotonic)
                        elif scenario == 'timed_out':
                            return Outcome(None, True, 'timed_out', 'SIGKILL', observed.ended_monotonic)
                        elif scenario == 'unreaped':
                            return Outcome(None, False, 'timed_out', None, observed.ended_monotonic)
                        elif scenario == 'spawn_failed':
                            return Outcome(None, False, 'spawn_failed', None, observed.ended_monotonic)
                        elif scenario == 'expired':
                            fixture.clock.now += 31
                        elif scenario == 'overdue':
                            fixture.clock.now += 11
                            return Outcome(0, True, 'exited', None, fixture.clock.now)
                        elif scenario == 'quota':
                            fixture.launcher.quota = lambda: (_ for _ in ()).throw(ValueError('artifact_limit'))
                        return Outcome(1 if scenario in {'missing','malformed','quarantine'} else 0,
                                       True, 'exited', None, observed.ended_monotonic)
                    fixture.transport.execute = outcome
                    with self.assertRaisesRegex(ValueError, 'quarantined'):
                        fixture.run_attempt()
                    root = fixture.launcher.root
                    record = Artifacts(root).load('journal/settle-grade-exit.json', 'ProcessExit')
                    if scenario in {'missing','malformed','quarantine'}:
                        self.assertEqual(record['exit_code'], 1)
                    if scenario in {'unreaped','spawn_failed'}:
                        self.assertFalse(record['reaped'])
                    if scenario in {'signaled','timed_out'}:
                        self.assertEqual(record['signal'], 'SIGKILL')
                    delivery = 'missing' if scenario in {'missing','spawn_failed'} else 'malformed' if scenario in {'malformed','identity','budget'} else 'complete'
                    self.assertEqual(record['result_delivery'], delivery)
                    if delivery == 'complete':
                        self.assertEqual((root/'journal/settle-grade-result.json').read_bytes(),
                                         (root/'evaluator/control/settle-grade-result.json').read_bytes())
                    self.assertEqual(fixture.backend.calls.count('reset'), 1)
                    self.assertNotIn('cleaned', fixture.backend.calls)
                    self.assertNotIn(('verifier','verify'), [call[:2] for call in fixture.transport.calls])
                    self.assertFalse((root/'journal/control-chain.json').exists())
                finally:
                    fixture.doCleanups()

    def test_slow_finalize_within_step_allowance_completes(self):
        # BUG-074: a 1000-tool finalize container took 5.2-6.0 s wall clock.
        execute, seen = self.transport.execute, []
        def slow(child, phase, paths, timeout, quota):
            observed = execute(child, phase, paths, timeout, quota)
            if child == 'evaluator' and phase == 'finalize':
                seen.append(timeout)
                self.clock.now += 6
                return Outcome(observed.returncode, True, 'exited', None, self.clock.now)
            return observed
        self.transport.execute = slow
        result = self.run_attempt()
        self.assertEqual(result['action'], 'complete')
        record = Artifacts(self.launcher.root).load('journal/finalize-exit.json', 'ProcessExit')
        self.assertGreater(record['duration_ms'], 5000)
        self.assertEqual(len(seen), 1)
        self.assertLessEqual(seen[0], 10)

    def test_real_artifact_capacity_preserves_reserved_failure_evidence(self):
        from eval.runner.artifacts import ArtifactError
        for scenario in ('near_exit1', 'over_exit1', 'over_success', 'near_expired', 'result_failure'):
            with self.subTest(scenario=scenario):
                fixture = LauncherTests()
                fixture.setUp()
                try:
                    if scenario.endswith('exit1'):
                        fixture.backend.unknown = 'agent'
                    execute = fixture.transport.execute
                    cap = 2 * 1024**2
                    retained_sizes = []
                    def fill_after_execution(child, phase, paths, timeout, quota):
                        observed = execute(child, phase, paths, timeout, quota)
                        if child == 'evaluator' and phase == 'settle-grade':
                            host = fixture.launcher.host
                            host.max_bytes = cap
                            fill = cap - host.size() + (1 if scenario.startswith('over_') else -1)
                            self.assertGreater(fill, 0)
                            payload = fixture.launcher.root/'retained-payload.json'
                            with payload.open('wb') as stream:
                                stream.truncate(fill)
                            os.chmod(payload, 0o600)
                            retained_sizes.append(fill)
                            # Exercise the real artifact writer, not a quota mock.
                            with self.assertRaisesRegex(ArtifactError, 'artifact_limit'):
                                host.write('journal/unreserved-probe.json', {'reason':'capacity'})
                            if scenario == 'near_expired':
                                fixture.clock.now += 31
                            if scenario == 'result_failure':
                                host.publish_control_result = lambda *args: (_ for _ in ()).throw(ArtifactError('injected_result_publish'))
                        return observed
                    fixture.transport.execute = fill_after_execution
                    with patch('launcher.run.LIMIT', cap):
                        with self.assertRaisesRegex(ValueError, 'quarantined'):
                            fixture.run_attempt()
                    host = fixture.launcher.host
                    record = host.load('journal/settle-grade-exit.json', 'ProcessExit')
                    self.assertEqual(record['exit_code'], 1 if scenario.endswith('exit1') else 0)
                    self.assertEqual(record['result_delivery'], 'complete')
                    if scenario == 'result_failure':
                        self.assertFalse((host.root/'journal/settle-grade-result.json').exists())
                        self.assertTrue((host.root/'journal/reserved-settle-grade-result.json').exists())
                    else:
                        self.assertEqual((host.root/'journal/settle-grade-result.json').read_bytes(),
                                         (host.root/'evaluator/control/settle-grade-result.json').read_bytes())
                    self.assertLess(host.size(), cap)
                    self.assertEqual((host.root/'retained-payload.json').stat().st_size, retained_sizes[0])
                    self.assertFalse((host.root/'journal/control-chain.json').exists())
                    self.assertTrue((host.root/'journal/quarantine.json').exists())
                    self.assertNotIn(('verifier','verify'), [x[:2] for x in fixture.transport.calls])
                    self.assertEqual(fixture.backend.calls.count('reset'), 1)
                    self.assertNotIn('cleaned', fixture.backend.calls)
                    with self.assertRaises(FileExistsError):
                        fixture.run_attempt()
                finally:
                    fixture.doCleanups()

    def test_quarantine_abandons_receipted_services(self):
        self.backend.reset_ok = False
        abandoned = []
        self.transport.abandon = lambda paths: abandoned.append(sorted(paths))
        with self.assertRaisesRegex(ValueError, 'quarantined'):
            self.run_attempt()
        self.assertEqual(len(abandoned), 1)

    def test_abandon_kills_only_receipted_service_cids(self):
        import subprocess, unittest.mock
        driver = DockerTransport({'agent': 'sha256:' + 'a' * 64, 'evaluator': 'sha256:' + 'b' * 64,
                                  'mcp': 'sha256:' + 'c' * 64, 'gateway': 'sha256:' + 'd' * 64}, '/nonexistent/p')
        driver.service_ids = {'mcp': 'e' * 64, 'gateway': 'not-a-cid'}
        calls = []
        def fake(args, **kw):
            calls.append(args)
            return subprocess.CompletedProcess(args, 0, b'log', b'')
        control = Path(self.tmp.name) / 'abandon-control'; control.mkdir(mode=0o700)
        with unittest.mock.patch('launcher.transport.subprocess.run', fake):
            driver.abandon({'control': control})
        self.assertEqual([a[:2] for a in calls], [['docker', 'logs'], ['docker', 'kill'], ['docker', 'rm']])
        self.assertTrue(all('e' * 64 in a for a in calls))
        self.assertEqual((control / 'mcp.stderr').read_bytes(), b'log')
        self.assertNotIn('mcp', driver.service_ids)

    def test_blocked_prepare_exit_one_retains_typed_result(self):
        self.backend.reset_ok = False
        with self.assertRaisesRegex(ValueError, 'quarantined'):
            self.run_attempt()
        record = Artifacts(self.launcher.root).load('journal/prepare-exit.json', 'ProcessExit')
        self.assertEqual(record['exit_code'], 1)
        self.assertEqual(record['result_delivery'], 'complete')
        result = Artifacts(self.launcher.root).load('journal/prepare-result.json', 'ControlResult')
        self.assertEqual(result['action'], 'blocked')
        self.assertEqual(len(self.transport.calls), 1)

    def test_transport_failure_quarantines_without_reset_or_retry(self):
        self.transport.fail='settle-grade'
        with self.assertRaisesRegex(ValueError,'quarantined'):self.run_attempt()
        self.assertTrue((self.launcher.root/'journal/quarantine.json').exists())
        self.assertEqual(self.backend.calls.count('reset'),1)  # initial prepare reset only
        self.assertNotIn('cleaned',self.backend.calls)
        with self.assertRaises(FileExistsError):self.run_attempt()

    def test_unknown_fence_never_cleanup(self):
        self.backend.unknown='agent'
        with self.assertRaisesRegex(ValueError,'quarantined'):self.run_attempt()
        self.assertNotIn('cleaned',self.backend.calls)
        self.assertEqual(self.backend.calls.count('reset'),1)

    def test_absent_mcp_trace_is_an_empty_stream_not_quarantine(self):
        # BUG-069: the MCP server opens its trace on the first tool call, so a run
        # without tool activity has no file. That is an empty stream: the attempt
        # proceeds to settle-grade instead of quarantining before the fence. (This
        # scripted fixture still claims a draft, so its later verifier trace copy
        # legitimately fails; a real run with a draft always has an MCP trace.)
        self.transport.no_mcp_trace=True
        with self.assertRaisesRegex(ValueError,'quarantined'):self.run_attempt()
        # Old behaviour raised original_trace_incomplete right after settle-grade;
        # now the attempt continues to the verifier.
        self.assertIn(('verifier','verify'),[x[:2] for x in self.transport.calls])
        self.assertEqual((self.launcher.paths['evaluator']/'events/mcp.jsonl').read_bytes(),b'\n')
        settled=Artifacts(self.launcher.paths['evaluator']).load('control/settle-grade-result.json')
        self.assertNotEqual((settled.get('failure') or {}).get('code'),'trace_incomplete')

    def test_missing_original_evidence_still_fences_before_quarantine(self):
        self.transport.bad_trace='agent'
        with self.assertRaisesRegex(ValueError,'quarantined'):self.run_attempt()
        self.assertIn('seal-agent',self.backend.calls)
        self.assertNotIn('cleaned',self.backend.calls)
        self.assertNotIn(('verifier','verify'),[x[:2] for x in self.transport.calls])
        self.assertEqual(self.backend.calls.count('reset'),1)

    def test_invalid_verifier_evidence_blocks_finalize_and_reset(self):
        self.transport.bad_trace='verifier'
        with self.assertRaisesRegex(ValueError,'quarantined'):self.run_attempt()
        self.assertIn('seal-agent',self.backend.calls)
        self.assertNotIn(('evaluator','finalize'),[x[:2] for x in self.transport.calls])
        self.assertNotIn('cleaned',self.backend.calls)
        self.assertEqual(self.backend.calls.count('reset'),1)

    def test_parent_symlink_rejected_before_child(self):
        alias=Path(self.tmp.name)/'alias';alias.symlink_to(self.tmp.name,target_is_directory=True)
        bad=Launcher(alias,self.transport)
        with self.assertRaises(Exception):bad.run(self.backend.task,self.backend.fixture,self.config,self.control)
        self.assertEqual(self.transport.calls,[])

    def test_aggregate_quota(self):
        self.run_attempt()
        with open(self.launcher.root/'overflow','wb') as out:out.truncate(100*1024**2)
        with self.assertRaisesRegex(ValueError,'artifact_limit'):self.launcher.quota()

    def test_quota_tolerates_entry_unlinked_during_walk(self):
        self.run_attempt()
        (self.launcher.root/'.publish-vanishing').write_bytes(b'x')
        real=Path.lstat
        def lstat(path,*a,**k):
            if path.name=='.publish-vanishing':raise FileNotFoundError(path)
            return real(path,*a,**k)
        with unittest.mock.patch.object(Path,'lstat',lstat):
            self.assertGreater(self.launcher.quota(),0)
        (self.launcher.root/'link').symlink_to('/etc/hostname')
        with self.assertRaisesRegex(ValueError,'artifact_symlink'):self.launcher.quota()

    def test_fixed_command_and_mounts(self):
        self.run_attempt()
        driver=DockerTransport({'agent':'sha256:'+'a'*64,'evaluator':'sha256:'+'b'*64,'mcp':'sha256:'+'c'*64,'gateway':'sha256:'+'d'*64},'/nonexistent/service.pgpass')
        command=driver.command('agent','run',self.launcher.paths)
        joined=' '.join(command)
        self.assertNotIn('shell',joined)
        self.assertIn('--network host',joined)
        self.assertEqual(command.count('--mount'),3)
        self.assertNotIn(str(self.launcher.paths['evaluator']),joined)
        self.assertNotIn(str(self.launcher.paths['control']),joined)
        self.assertIn('no-new-privileges:true',command)
        self.assertIn('/usr/bin/env',command)
        for pair in [('agent','finalize'),('shell','run')]:
            with self.assertRaises(ValueError):driver.command(*pair,self.launcher.paths)
        with self.assertRaises(ValueError):DockerTransport({'agent':'latest','evaluator':'latest','mcp':'latest'},'/nonexistent/service.pgpass')
