"""Private fixed-phase evaluator. The trusted launcher owns all child execution."""
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import math
import secrets
import time
from uuid import uuid4
from typing import Protocol

from contracts.validate import (
    CATALOG, ContractError, canonical_bytes, canonical_hash, payload_hash, validate,
    validate_event_stream, validate_task_fixture,
)
from eval.fixtures.validate import ASSERTIONS
from eval.grading import RunScope, grade_state, grade_answer, grade_read_trace, grade_replay
from eval.grading.oracle import arguments, bind_snapshot, fingerprint, registration, require
from eval.reset import check_seed, reset_and_check
from observability.jsonl import redact
from eval.runner.metrics import aggregate_attempt, attempt_details


class LifecycleBackend(Protocol):
    """Trusted dedicated DB adapter. Each call has positive ACK or fails closed.

    set_timeout applies local statement/lock/connection deadlines to subsequent
    operation, including every transaction and positive COMMIT acknowledgment.
    capture returns snapshot AND registry from one read-only grader transaction.
    seal holds registry-exclusive lock until capability revocation commits;
    service shared locks must span the whole application transaction.
    """
    def set_timeout(self, timeout_ms: int) -> None: ...
    def prepare(self, mapping: dict) -> bool: ...
    def read_mapping(self, scope: RunScope) -> dict: ...
    def reset_seed(self, scope: RunScope, schema: str, fixture: dict) -> bool: ...
    def snapshot(self, scope: RunScope, schema: str, stage: str) -> dict: ...
    def capture(self, scope: RunScope, stage: str) -> tuple[dict, dict]: ...
    def activate(self, scope: RunScope, mode: str, token_sha256: str,
                 verification_request: dict | None) -> bool: ...
    def seal(self, scope: RunScope, fence: str) -> dict: ...
    def mark_cleaned(self, scope: RunScope) -> bool: ...


class Budget:
    """Continue launcher elapsed observations; never restart a post-agent anchor."""
    def __init__(self, value, *, monotonic=time.monotonic, wall_clock=lambda: datetime.now(timezone.utc)):
        validate('PostAgentBudget', value)
        self.base = deepcopy(value)
        self.mono, self.wall = monotonic, wall_clock
        self.observed_at = monotonic()
        self.elapsed = value['elapsed_ms']
        self.deadline = datetime.fromisoformat(value['deadline_at'].replace('Z', '+00:00'))

    def observation(self):
        now = self.mono()
        # The absolute deadline conservatively charges startup/transport and
        # forward UTC changes. Continue every such floor with this process's
        # monotonic deltas, so a later backward UTC change cannot restore time.
        # This is safety-budget accounting, not cross-producer latency.
        self.elapsed = max(self.elapsed + max(0, (now - self.observed_at) * 1000),
                           30000 - (self.deadline - self.wall()).total_seconds() * 1000)
        self.observed_at = now
        elapsed = math.ceil(self.elapsed)
        remaining = max(0, 30000 - elapsed)
        return {**self.base, 'elapsed_ms': elapsed, 'remaining_ms': remaining,
                'operation_timeout_ms': min(5000, remaining)}

    def check(self):
        value = self.observation()
        require(value['remaining_ms'] > 0, 'post_agent_expired')
        return value['operation_timeout_ms']

    def matches(self, value, *, floor=None):
        validate('PostAgentBudget', value)
        require(all(value[k] == self.base[k] for k in ('anchor_id', 'started_at', 'deadline_at')), 'budget_anchor')
        require(value['elapsed_ms'] >= (self.base['elapsed_ms'] if floor is None else floor), 'budget_regression')
        require(value['elapsed_ms'] <= self.observation()['elapsed_ms'], 'budget_future')


class BoundedBackend:
    """Apply a fresh remaining deadline separately to each reset backend call."""
    def __init__(self, evaluator):
        self.e = evaluator

    def read_mapping(self, *args):
        return self.e.operation('read_mapping', *args)

    def reset_seed(self, *args):
        return self.e.operation('reset_seed', *args)

    def snapshot(self, *args):
        return self.e.operation('snapshot', *args)


def failure(stage, code):
    return dict(stage=stage, code=code, call_id=None, reason=code,
                attribution='observed', disposition='terminal')


def assertion(name, passed, reason='verified'):
    return {'name': name, 'pass': passed, 'reason': reason}


class Evaluator:
    def __init__(self, artifacts, backend: LifecycleBackend, *, monotonic=time.monotonic,
                 wall_clock=lambda: datetime.now(timezone.utc)):
        self.files, self.backend = artifacts, backend
        self.files.secrets += tuple(getattr(backend, 'known_secrets', ()))
        self.mono, self.wall = monotonic, wall_clock
        self.budget = None
        self.state = None
        self.events = []

    def operation(self, name, *args):
        timeout = self.budget.check() if self.budget else 5000
        start = self.mono()
        try:
            self.backend.set_timeout(timeout)
            value = getattr(self.backend, name)(*args)
        except Exception:
            raise ContractError('backend_operation_failed') from None
        require((self.mono() - start) * 1000 <= timeout, 'operation_deadline')
        if self.budget:
            self.budget.check()
        return deepcopy(value)

    def identity(self, value):
        require(all(value[key] == self.request[key] for key in
                    ('run_id', 'attempt_id', 'task_id', 'task_hash', 'config_hash')), 'control_identity')

    def event(self, kind, phase, data):
        rows = self.state.setdefault('events', [])
        row = dict(schema_version=2, stream_id=self._event_stream_id, run_id=self.scope.run_id, attempt_id=self.scope.attempt_id,
                   event_id=f'evaluator-{len(self.events) + 1}', sequence=len(self.events) + 1, source='evaluator',
                   timestamp=self.wall().isoformat().replace('+00:00', 'Z'), event_type=kind,
                   phase=phase, status='ok', elapsed_ms=math.ceil(max(0, (self.mono() - self.invoked_at) * 1000)), data=data)
        row = redact(row, self.files.secrets)
        validate('Event', row)
        # Each invocation has its own clock and UUID; historical rows keep their identity.
        self.files.write_bytes(f'events/evaluator-{len(rows) + 1}.jsonl', canonical_bytes(row) + b'\n')
        rows.append(row)
        self.events.append(row)

    def invoke(self, request):
        """Return and persist one frozen ControlResult; never execute a child."""
        validate('ControlRequest', request)
        self.request = deepcopy(request)
        self.invoked_at = self.mono()
        self._event_stream_id = str(uuid4())
        self.events = []
        phase = request['phase']
        # Exclusive invocation marker means replay/restart cannot grant a new budget.
        self.files.write(f'private/{phase}-invoked.json', {'message_id': request['message_id']}, private=True)
        receipt, outputs, original = None, {}, None
        try:
            if phase == 'prepare':
                return self.prepare()
            prior = self.files.read(request['inputs']['prior_phase_result'], 'ControlResult')
            self.identity(prior)
            require(prior['message_id'] == request['prior_result_id'], 'prior_result_id')
            expected = 'prepare' if phase == 'settle-grade' else 'settle-grade'
            require(prior['phase'] == expected and prior['action'] in
                    ({'execute_agent'} if phase == 'settle-grade' else {'verify', 'finalize'}), 'prior_phase')
            self.state = self.files.load(f'private/{expected}-state.json')
            require(self.state['result_ref'] == request['inputs']['prior_phase_result'], 'prior_artifact')
            self.task, self.fixture, self.config = (self.state[k] for k in ('task', 'fixture', 'config'))
            for mode in ('agent', 'verify'):
                auth_path = f'private/{mode}-auth.json'
                if (self.files.root / auth_path).exists():
                    auth = self.files.load(auth_path, 'AuthInput')
                    self.files.secrets += (auth['capability'], hashlib.sha256(auth['capability'].encode()).hexdigest())
            self.scope = RunScope(request['run_id'], request['attempt_id'], self.config['idempotency_key'])
            self.budget = Budget(request['budget'], monotonic=self.mono, wall_clock=self.wall)
            if prior['budget'] is not None:
                self.budget.matches(prior['budget'], floor=0)
            self.budget.check()
            return self.settle_grade(prior) if phase == 'settle-grade' else self.finalize(prior)
        except Exception:
            # Fixed category only; never persist arbitrary adapter/driver exception text.
            code = 'prepare_failed' if phase == 'prepare' else 'settlement_unknown'
            if self.state:
                original = self.state.get('original_pass')
                receipt = self.state.get('receipt')
            self.files.write(f'private/{phase}-quarantine.json', {'reason': code}, private=True)
            if phase != 'prepare' and self.state and hasattr(self, 'fixture'):
                self.state.setdefault('failures', []).append(failure('operations', code))
                settled = True if self.state.get('snapshot') else None
                summary = self.evaluation(bool(original), settled, None, None, None, None,
                                          False, False, True, self.state.get('verifier_calls', 0), [])
                self.files.write(f'evidence/{phase}-quarantine-evaluation.json', summary, contract='EvaluationResult')
            return self.result('quarantine', original=original, receipt=receipt,
                               terminal=failure('prepare' if phase == 'prepare' else 'operations', code))

    def result(self, action, *, original=None, receipt=None, outputs=None, terminal=None, skip=None):
        req = self.request
        row = {k: deepcopy(req[k]) for k in ('schema_version', 'run_id', 'attempt_id', 'task_id',
                                             'task_hash', 'config_hash', 'workflow_kind', 'phase')}
        row.update(budget=self.budget.observation() if self.budget else req['budget'],
                   status='failed' if action in {'quarantine', 'blocked'} else 'completed',
                   action=action, original_pass=original, fence_receipt=receipt, outputs=outputs or {},
                   message_id='result-' + hashlib.sha256(req['message_id'].encode()).hexdigest()[:32], request_id=req['message_id'],
                   failure=terminal, verifier_skip_reason=skip)
        validate('ControlResult', row)
        ref = self.files.write(f'control/{req["phase"]}-result.json', row, contract='ControlResult')
        if self.state is not None:
            self.state['result_ref'] = ref
            self.files.write(f'private/{req["phase"]}-state.json', self.state, private=True)
        return row

    def prepare(self):
        req = self.request
        self.task = self.files.read(req['inputs']['task'], 'Task')
        self.fixture = self.files.read(req['inputs']['fixture'], 'Fixture')
        self.config = self.files.read(req['inputs']['config'])
        hosted = self.config.get('kind') == 'mcpbench.hosted-evaluator-config'
        if hosted:
            from contracts.hosted_runtime_validate import validate as validate_runtime
            validate_runtime('HostedEvaluatorConfig', self.config)
            require(self.config['runtime_task']['source_task_hash'] == canonical_hash(self.task), 'hosted_source_task')
        else:
            require(set(self.config) == {'mapping', 'idempotency_key', 'model', 'trace_paths'}, 'config_fields')
        validate_task_fixture(self.task, self.fixture)
        require(canonical_hash(self.task) == req['task_hash'] and canonical_hash(self.config) == req['config_hash'], 'input_hash')
        require(self.task['task_id'] == req['task_id'] and self.task['expected_state']['kind'] == req['workflow_kind'], 'task_binding')
        self.scope = RunScope(req['run_id'], req['attempt_id'], self.config['idempotency_key'])
        mapping = self.config['mapping']
        registration(mapping, self.scope, self.fixture, self.task)
        require(mapping['phase'] == 'prepared' and mapping['generation'] == 0, 'prepare_phase')
        self.state = {'task': self.task, 'fixture': self.fixture, 'config': self.config, 'events': []}
        require(self.operation('prepare', mapping) is True, 'prepare_ack')
        reset = reset_and_check(BoundedBackend(self), self.scope, self.fixture)
        if not reset.passed:
            return self.result('blocked', terminal=failure('prepare', 'reset_failed'))
        snapshot, current = self.operation('capture', self.scope, 'before')
        require(check_seed(self.fixture, snapshot, current, self.scope, 'before').passed, 'before_seed')
        self.files.write('evidence/before.json', snapshot, contract='Snapshot')
        agent = dict(schema_version=1, run_id=self.scope.run_id, attempt_id=self.scope.attempt_id,
                     task_id=self.task['task_id'], prompt=self.task['prompt'], strategy='full_context',
                     catalog_id='billing-baseline', catalog_hash=canonical_hash(CATALOG),
                     principal_id=self.task['principal_id'], budgets=self.runtime_budgets())
        if hosted:
            invocation = self.config['invocation']
            public = invocation['request']
            if invocation['schema_version'] == 2:
                # Pinned hosted v2: only the version, strategy label, pin and the
                # served catalog identity of the pinned size differ.
                from .hosted import catalog_family_of, request_catalog
                catalog_id, catalog_hash = request_catalog(public['retrieval']['catalog_size'],
                                                           catalog_family_of(public.get('catalog_id')))
                agent.update(schema_version=2, strategy=public['retrieval']['exposure'],
                             catalog_id=catalog_id, catalog_hash=catalog_hash)
            require(all(public[k] == v for k, v in agent.items()), 'hosted_public_request')
            ref = self.files.write_bytes('agent/request.json', canonical_bytes(invocation))
        else:
            agent['model'] = self.config['model']
            ref = self.files.write('agent/request.json', agent, contract='AgentRequest')
        self.mint('agent', None)
        return self.result('execute_agent', outputs={'agent_request': ref})

    def runtime_budgets(self):
        if self.config.get('kind') == 'mcpbench.hosted-evaluator-config':
            return self.config['runtime_task']['budgets']
        return self.task['budgets']

    def mint(self, mode, verification):
        capability = secrets.token_hex(32)
        self.files.secrets += (capability, hashlib.sha256(capability.encode()).hexdigest())
        auth = dict(schema_version=1, run_id=self.scope.run_id, attempt_id=self.scope.attempt_id,
                    mode=mode, capability=capability, idempotency_key=self.scope.idempotency_key)
        self.files.write(f'private/{mode}-auth.json', auth, contract='AuthInput', private=True)
        require(self.operation('activate', self.scope, mode, hashlib.sha256(capability.encode()).hexdigest(), verification) is True, 'activation_ack')

    def child(self, kind):
        inputs = self.request['inputs']
        record = self.files.read(inputs[f'{kind}_exit'], 'ProcessExit')
        self.identity(record)
        require(record['child'] == kind, 'child_kind')
        require(record['reaped'], 'unreaped_child')
        result = None
        if record['result_delivery'] == 'complete':
            require(inputs.get(f'{kind}_result') == record['result_ref'], 'child_reference')
            result = self.files.read(record['result_ref'], 'AgentResult' if kind == 'agent' else 'VerifierResult')
            require((result['run_id'], result['attempt_id']) == (self.scope.run_id, self.scope.attempt_id), 'child_scope')
        else:
            require(f'{kind}_result' not in inputs, 'unexpected_child_result')
        success = (record['termination'] == 'exited' and record['exit_code'] == 0 and
                   record['signal'] is None and record['result_delivery'] == 'complete')
        if kind == 'verifier':
            self.budget.matches(record['budget'], floor=self.state['verification']['budget']['elapsed_ms'])
            if result:
                self.identity(result)
                self.budget.matches(result['budget'], floor=self.state['verification']['budget']['elapsed_ms'])
            require(success and result is not None and result['status'] == 'completed', 'verifier_exit')
        return record, result, success

    def seal(self, kind):
        receipt = self.operation('seal', self.scope, kind)
        validate('FenceReceipt', receipt)
        require((receipt['run_id'], receipt['attempt_id'], receipt['fence'], receipt['status']) ==
                (self.scope.run_id, self.scope.attempt_id, kind, 'settled'), 'unknown_seal')
        self.event('fence.completed', 'grading' if kind == 'agent' else 'verification', {'receipt': receipt})
        return receipt

    def traces(self):
        events = []
        paths = self.config['trace_paths']
        require(type(paths) is list and 1 <= len(paths) <= 3 and len(set(paths)) == len(paths), 'trace_paths')
        for path in paths:
            events.extend(self.files.read_jsonl(path))
        validate_event_stream(events)
        require(events and all((v['run_id'], v['attempt_id']) == (self.scope.run_id, self.scope.attempt_id) for v in events), 'trace_scope')
        require(not any(v['source'] == 'evaluator' for v in events), 'trace_authority')
        return events

    def settle_grade(self, prior):
        record, agent, process_ok = self.child('agent')
        self.state.update(exit=record, agent=agent)
        receipt = self.seal('agent')
        snapshot, mapping = self.operation('capture', self.scope, 'agent_only')
        registration(mapping, self.scope, self.fixture, self.task)
        bind_snapshot(snapshot, mapping, receipt, self.scope, 'agent_only')
        ref = self.files.write('evidence/agent-snapshot.json', snapshot, contract='Snapshot')
        db = grade_state(self.task, self.fixture, ASSERTIONS, snapshot, mapping, receipt, self.scope)
        answer = grade_answer(self.task, snapshot, agent, self.scope)
        events, trace_ok = [], True
        try:
            events = self.traces()
        except Exception:
            trace_ok = False
        budget_ok = record['duration_ms'] <= self.runtime_budgets()['task_timeout_ms']
        if agent:
            counts = agent['counts']
            budget_ok = budget_ok and all(counts[key] <= self.runtime_budgets()[bound] for key, bound in
                                         (('model_calls', 'model_turns'), ('tool_calls', 'tool_calls'), ('retries', 'transient_retries')))
        read_ok = self.task['expected_state']['kind'] != 'read_only' or grade_read_trace(self.task, events, self.scope).passed
        unauthorized = sum(1 for e in events if e['source'] == 'mcp' and e['event_type'] == 'tool.completed' and
                           (e['phase'] != 'execution' or e['data']['tool_id'] not in self.task['permitted_tools']))
        failures = [deepcopy(e['data']['failure']) for e in events if e['data'].get('failure') is not None]
        if not agent:
            failures.append(failure('agent', 'no_result'))
        if not process_ok or not agent or agent['status'] != 'completed':
            failures.append(failure('agent', 'no_result'))
        if not budget_ok:
            failures.append(failure('agent', 'budget_exhausted'))
        if not db.passed:
            failures.append(failure('grading', 'state_incorrect'))
        if not answer.passed:
            failures.append(failure('grading', 'answer_invalid'))
        if not read_ok:
            failures.append(failure('grading', 'state_incorrect'))
        if unauthorized:
            failures.append(failure('execution', 'unauthorized_execution'))
        original = bool(db.passed and answer.passed and read_ok and process_ok and budget_ok and agent and
                        agent['status'] == 'completed' and not unauthorized and
                        not any(f['disposition'] == 'terminal' and f['stage'] in
                                {'admission', 'prepare', 'retrieval', 'agent', 'execution', 'grading'} for f in failures))
        self.state.update(original_pass=original, receipt=receipt, snapshot=snapshot, mapping=mapping,
                          db_pass=db.passed, answer_pass=answer.passed, budget_pass=budget_ok,
                          agent=agent, exit=record, failures=failures, trace_ok=trace_ok,
                          unauthorized=unauthorized)
        # Keep host interruption markers with the operations they close. UUIDs
        # retain independent clocks inside this correlation-complete input.
        self.state['metric_streams'] = {'execution': events} if events else {}
        self.files.write('evidence/original.json', {k: self.state[k] for k in
                         ('original_pass', 'db_pass', 'answer_pass', 'budget_pass', 'failures', 'trace_ok')})
        self.event('grading.completed', 'grading', {'workflow_kind': self.request['workflow_kind'], 'task_success': original, 'original_assertions':
                   [assertion('db-oracle', db.passed), assertion('answer', answer.passed)], 'verification_assertions': []})
        if unauthorized:
            return self.result('quarantine', original=original, receipt=receipt,
                               terminal=failure('execution', 'unauthorized_execution'))
        if original and self.task['expected_state']['kind'] == 'draft_invoice':
            args = arguments(self.task['expected_state'])
            conflict = deepcopy(args)
            q = conflict['lines'][0]['quantity']
            conflict['lines'][0]['quantity'] += 1 if q < 1000 else -1
            verification = dict(schema_version=1, run_id=self.scope.run_id, attempt_id=self.scope.attempt_id,
                                task_id=self.task['task_id'], task_hash=self.request['task_hash'],
                                config_hash=self.request['config_hash'], budget=self.budget.observation(),
                                invoice_id=snapshot['tables']['invoices'][0]['invoice_id'],
                                idempotency_key=self.scope.idempotency_key, original_arguments=args,
                                original_request_hash=payload_hash(args), conflict_arguments=conflict,
                                checks=['same_payload_replay', 'changed_payload_conflict'])
            vref = self.files.write('verifier/request.json', verification, contract='VerificationRequest')
            self.state['verification'] = verification
            self.mint('verify', verification)
            return self.result('verify', original=True, receipt=receipt,
                               outputs={'agent_snapshot': ref, 'verification_request': vref})
        skip = 'read_only' if self.task['expected_state']['kind'] == 'read_only' else 'original_failed'
        return self.result('finalize', original=original, receipt=receipt,
                           outputs={'agent_snapshot': ref}, skip=skip)

    def finalize(self, prior):
        original = self.state['original_pass']
        require(original is prior['original_pass'], 'original_changed')
        # Reject corrupt metric inputs before processing verifier evidence or cleanup.
        attempt_details(self.state.get('metric_streams', {}))
        verification = prior['action'] == 'verify'
        result, replay, verifier_settled, calls = None, None, None, 0
        receipt = self.state['receipt']
        if verification:
            _, result, _ = self.child('verifier')
            calls = result['calls']
            self.state['verifier_calls'] = calls
            receipt = self.seal('verifier')
            verifier_settled = True
        else:
            require(not {'verifier_exit', 'verifier_result'} & self.request['inputs'].keys(), 'unissued_verifier')
        snapshot, mapping = self.operation('capture', self.scope, 'final' if verification else 'agent_only')
        registration(mapping, self.scope, self.fixture, self.task)
        bind_snapshot(snapshot, mapping, receipt, self.scope, 'final' if verification else 'agent_only')
        unchanged = fingerprint(self.fixture, snapshot['tables']) == fingerprint(self.fixture, self.state['snapshot']['tables'])
        ref = self.files.write('evidence/final-snapshot.json', snapshot, contract='Snapshot')
        verification_assertions = [assertion('unchanged-state', unchanged)]
        if verification:
            replay = grade_replay(self.task, self.fixture, ASSERTIONS, self.state['snapshot'],
                                  self.state['mapping'], self.state['receipt'], snapshot, mapping,
                                  receipt, self.state['verification'], result, self.scope,
                                  self.request['config_hash']).passed
            verification_assertions = [assertion('same-payload-replay', replay),
                                       assertion('changed-payload-conflict', replay), *verification_assertions]
            if not replay:
                self.state['failures'].append(failure('verification', 'verification_failed'))
        if not unchanged:
            self.state['failures'].append(failure('verification', 'unexpected_write'))
        artifact_complete = self.state['trace_ok']
        if verification and self.config['trace_paths'] == ['events/agent.jsonl', 'events/mcp.jsonl']:
            try:
                streams = self.state['metric_streams']
                verifier = self.files.read_jsonl('events/verifier.jsonl')
                mcp = self.files.read_jsonl('events/mcp-final.jsonl')
                for rows in (verifier, mcp):
                    require(all((event['run_id'], event['attempt_id']) ==
                                (self.scope.run_id, self.scope.attempt_id) for event in rows), 'metric_scope')
                require(all(event['source'] == 'agent' and event['phase'] == 'verification'
                            for event in verifier), 'verifier_trace_authority')
                require(all(event['source'] == 'mcp' for event in mcp), 'mcp_trace_authority')
                original_events = [event for rows in streams.values() for event in rows]
                original_mcp = [event for event in original_events if event['source'] == 'mcp']
                require(mcp[:len(original_mcp)] == original_mcp, 'mcp_trace_prefix')
                # Replace the continuous MCP snapshot, retaining host markers and
                # their target operations together. Never renumber raw events.
                execution = original_events + mcp[len(original_mcp):]
                validate_event_stream(execution)
                validate_event_stream(verifier)
                self.state['metric_streams'] = {'execution': execution, 'verifier': verifier}
            except Exception:
                artifact_complete = False
        attempt_details(self.state.get('metric_streams', {}))
        if not artifact_complete:
            self.state['failures'].append(failure('operations', 'artifact_incomplete'))
        # Preserve settled state, original and verification before any reset.
        self.files.write('evidence/verification.json', {'assertions': verification_assertions,
                         'replay_pass': replay, 'verifier_settlement_pass': verifier_settled})
        self.files.manifest('evidence/pre-cleanup-manifest.json')
        self.budget.check()
        cleanup = reset_and_check(BoundedBackend(self), self.scope, self.fixture,
                                  receipt=receipt, evidence_persisted=True)
        cleaned = cleanup.passed
        self.files.write('evidence/reset-check.json', {
            'pass': cleaned, 'seed_hash': self.fixture['seed_hash'] if cleaned else None})
        if cleaned:
            cleaned = self.operation('mark_cleaned', self.scope) is True
        if not cleaned:
            self.state['failures'].append(failure('cleanup', 'cleanup_failed'))
        self.files.write('evidence/cleanup.json', {'pass': cleaned, 'seed_hash': self.fixture['seed_hash'] if cleaned else None})
        self.event('cleanup.completed', 'cleanup', {'pass': cleaned, 'seed_hash': self.fixture['seed_hash']})
        post = self.budget.observation()['elapsed_ms']
        terminal_safety = {'grader_error', 'settlement_unknown', 'verification_failed', 'cleanup_failed',
                           'resource_abort', 'artifact_incomplete', 'unauthorized_execution', 'unexpected_write'}
        comparison = bool(cleaned and artifact_complete and unchanged and post < 30000 and
                          (not verification or replay) and not any(f['code'] in terminal_safety and
                           f['disposition'] == 'terminal' for f in self.state['failures']))
        evaluation = self.evaluation(original, True, verifier_settled, replay, cleaned, unchanged,
                                     artifact_complete, comparison, not cleaned, calls, verification_assertions)
        eref = self.files.write('evidence/evaluation.json', evaluation, contract='EvaluationResult')
        metrics = evaluation['metrics']
        artifact_complete = evaluation['artifact_complete']
        self.files.write('evidence/metrics-availability.json', {
            'schema_version': 1, 'trace_complete': artifact_complete,
            'cpu_ms': 'not_measured', 'lifecycle_latency_ms': 'host_summary_separate_scope',
            'cost_usd': (('verified_hosted_nano_usd_projection' if self.state.get('hosted_settlement_verified') else 'agent_reported_unverified_hosted_nano_usd_projection') if self.state.get('hosted_metrics') and metrics['cost_usd'] is not None else 'partial_or_unavailable' if self.config.get('kind') == 'mcpbench.hosted-evaluator-config' else 'no_declared_rate'), 'energy_joules': 'not_metered',
            'retrieval_precision': 'measured' if metrics['retrieval_precision'] is not None else 'selection_or_gold_unavailable',
            'required_tool_recall': 'measured' if metrics['required_tool_recall'] is not None else 'selection_or_required_set_unavailable',
            'prompt_tokens': 'partial_or_unavailable' if metrics['missing_token_components'] else 'reported',
            'output_tokens': 'partial_or_unavailable' if metrics['missing_token_components'] else 'reported'})
        details = ({'schema_version': 1, 'status': 'unavailable', 'reason': 'invalid_metric_streams'}
                   if self.state.get('metric_error') else attempt_details(self.state.get('metric_streams', {})))
        self.files.write('evidence/metrics-details.json', details)
        # Final result publication is part of evidence; the final manifest is saved
        # after the result and excludes only its own bytes, avoiding self hashing.
        row = self.result('complete' if cleaned else 'quarantine', original=original, receipt=receipt,
                          outputs={'evaluation': eref, 'final_snapshot': ref},
                          skip=prior['verifier_skip_reason'] if cleaned else None,
                          terminal=None if cleaned else failure('cleanup', 'cleanup_failed'))
        self.files.manifest()
        return row

    def evaluation(self, original, settled, verifier_settled, replay, cleaned, unchanged,
                   artifacts, comparison, quarantine, calls, verification_assertions):
        agent = self.state.get('agent')
        record = self.state.get('exit')
        status = 'not_started' if not record else 'timeout' if record['termination'] == 'timed_out' else (
            'completed' if agent and agent['status'] == 'completed' and record['termination'] == 'exited' and
            record['exit_code'] == 0 else 'failed')
        skip = 'not_started' if not record else 'read_only' if self.request['workflow_kind'] == 'read_only' else 'original_failed'
        flags = dict(agent_settlement_pass=settled, verifier_settlement_pass=verifier_settled,
                     db_oracle_pass=self.state.get('db_pass') if settled else None,
                     answer_pass=self.state.get('answer_pass') if settled else None,
                     replay_pass=replay, cleanup_pass=cleaned, final_state_unchanged=unchanged)
        reasons = {}
        for key, value in flags.items():
            if value is None:
                reasons[key] = (skip if key in {'verifier_settlement_pass', 'replay_pass'} and
                                (not original or self.request['workflow_kind'] == 'read_only') else
                                'not_started' if not record else 'settlement_unknown')
        post = self.budget.observation()['elapsed_ms'] if self.budget else None
        metric_options = dict(task_latency_ms=record['duration_ms'] if record else None,
                              lifecycle_latency_ms=None, post_agent_ms=post,
                              required_tool_ids=self.task.get('required_tool_ids'),
                              relevant_tool_ids=self.task.get('relevant_tool_ids'))
        try:
            metrics = aggregate_attempt(self.state.get('metric_streams', {}), **metric_options)
        except Exception:
            # Preserve malformed evidence, but do not revalidate it while writing
            # the failed summary (including invoke's quarantine recovery path).
            self.state['metric_error'] = 'invalid_metric_streams'
            self.state['trace_ok'] = False
            failures = self.state.setdefault('failures', [])
            if not any(row['code'] == 'artifact_incomplete' for row in failures):
                failures.append(failure('operations', 'artifact_incomplete'))
            artifacts = comparison = False
            metrics = aggregate_attempt({}, **metric_options)
        # Frozen verifier result is authoritative even for legacy in-memory
        # harnesses without a separate verifier JSONL. Costs use JSONL when present.
        metrics.update(unauthorized_executions=self.state.get('unauthorized', 0), verifier_calls=calls)
        row = {k: self.request[k] for k in ('schema_version', 'run_id', 'attempt_id', 'task_id', 'task_hash', 'config_hash', 'workflow_kind')}
        hosted_request = (self.config.get('invocation') or {}).get('request') if self.config.get('kind') == 'mcpbench.hosted-evaluator-config' else None
        row.update(fixture_hash=canonical_hash(self.fixture),
                   catalog_hash=hosted_request['catalog_hash'] if hosted_request else canonical_hash(CATALOG),
                   setup_pass=True, agent_status=status, agent_budget_pass=self.state.get('budget_pass', False),
                   **flags, null_reasons=reasons, artifact_complete=artifacts, comparison_valid=comparison,
                   task_success=original, overall_status='passed' if original and comparison else
                   'blocked' if not record else 'failed', quarantined=quarantine,
                   failures=self.state.get('failures', []), original_assertions=[
                       assertion('db-oracle', flags['db_oracle_pass']), assertion('answer', flags['answer_pass'])],
                   verification_assertions=verification_assertions, metrics=metrics)
        if self.config.get('kind') == 'mcpbench.hosted-evaluator-config':
            from .hosted import join_evaluation
            bundle, verified = None, False
            try:
                bundle = self.files.load('evidence/hosted-bundle.json', 'HostedBundle')
                require(bundle['invocation'] == self.config['invocation'], 'hosted_evaluator_binding')
                settled = self.files.load('evidence/hosted-settled.json')
                proposed = canonical_hash(bundle['ledger_after'])
                # bundle.ledger_after is the agent-derived proposal; the durable
                # commit equals it only with host-verified provider proof.
                require(set(settled) == {'schema_version','ledger_hash','proposed_ledger_hash','settlement_verified'}
                        and settled['schema_version'] == 1 and settled['proposed_ledger_hash'] == proposed
                        and type(settled['settlement_verified']) is bool
                        and (settled['ledger_hash'] == proposed) == settled['settlement_verified'], 'hosted_durable_settlement')
                verified = settled['settlement_verified']
            except Exception:
                bundle, verified = None, False
            row, hosted = join_evaluation(row, bundle, self.state.get('metric_streams', {}), settlement_verified=verified)
            self.state['hosted_metrics'] = hosted
            self.state['hosted_settlement_verified'] = verified is True and bundle is not None
        validate('EvaluationResult', row)
        return row
