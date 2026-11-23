"""T024 live control plane: one owned ten-tool drafter run. Importing performs no I/O.

Mount read-only at /app/t024-harness.py in the admitted evaluator image on the
internal mcpbench_db network. Only /run/mcpbench/t024 (owner-only) receives
private outputs. A failure retains the run and its evidence; cleanup resets only
after a positive seal and a complete settled capture.
"""
import hashlib
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
import secrets
import stat
import sys

from contracts.validate import schema_name, validate
from db import fixture_registry, manage
from eval.grading.oracle import RunScope, bind_snapshot, require

DIRECTORY = Path('/run/mcpbench/t024')


class Harness:
    def __init__(self, backend, directory=DIRECTORY, *, now=lambda: datetime.now(timezone.utc)):
        self.backend, self.directory, self.now = backend, Path(directory), now

    def _private(self):
        info = os.lstat(self.directory)
        require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.geteuid() and stat.S_IMODE(info.st_mode) == 0o700,
                'private owned harness directory required')

    def _write(self, name, value):
        self._private()
        fd = os.open(self.directory / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, 'w') as stream:
            json.dump(value, stream, sort_keys=True)
            stream.write('\n')
            stream.flush()
            os.fsync(stream.fileno())

    def _read(self, name):
        self._private()
        fd = os.open(self.directory / name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd) as stream:
            info = os.fstat(stream.fileno())
            require(stat.S_ISREG(info.st_mode) and stat.S_IMODE(info.st_mode) == 0o600 and info.st_size <= 65536,
                    'private bounded harness file required')
            return json.loads(stream.read(65537))

    def _scope(self):
        record = self._read('owned.json')
        scope = RunScope(record['run_id'], record['attempt_id'], record['idempotency_key'])
        for value in (scope.run_id, scope.attempt_id, scope.idempotency_key):
            validate('Identifier', value)
        return scope

    def _mapping(self, scope, tools):
        mapping = self.backend.read_mapping(scope)
        validate('RunMapping', mapping)
        require(mapping['schema_name'] == schema_name(scope.run_id) and mapping['principal_id'] == 'billing-drafter'
                and set(mapping['allowed_tools']) == set(tools) and mapping['workflow_kind'] == 'draft_invoice',
                'owned ten-tool mapping required')
        return mapping

    def prepare(self):
        self._private()
        require(not os.listdir(self.directory), 'fresh empty harness directory required')
        source = fixture_registry.load(fixture_registry.BASELINE_ID)
        tools = list(self.tools())
        suffix = secrets.token_hex(16)
        scope = RunScope('run-t024-' + suffix, 'attempt-t024-' + suffix, 'key-t024-' + suffix)
        self._write('owned.json', dict(run_id=scope.run_id, attempt_id=scope.attempt_id,
                                       idempotency_key=scope.idempotency_key, tools=tools))
        mapping = dict(schema_version=1, run_id=scope.run_id, attempt_id=scope.attempt_id,
                       tenant_id=source['tenant_id'], principal_id='billing-drafter', allowed_tools=tools,
                       schema_name=schema_name(scope.run_id), phase='prepared', generation=0,
                       not_after=manage._wire(self.now() + timedelta(seconds=900)), agent_token_sha256=None,
                       verifier_token_sha256=None, verifier_scope=None, lock_marker=0, workflow_kind='draft_invoice')
        validate('RunMapping', mapping)
        require(self.backend.prepare(mapping, fixture_id=source['fixture_id']) is True, 'prepare acknowledgment required')
        self._write('prepared.json', {'acknowledged': True})
        capability = secrets.token_hex(32)
        auth = dict(schema_version=1, run_id=scope.run_id, attempt_id=scope.attempt_id, mode='agent',
                    capability=capability, idempotency_key=scope.idempotency_key)
        validate('AuthInput', auth)
        self._write('auth.json', auth)
        digest = hashlib.sha256(capability.encode('ascii')).hexdigest()
        require(self.backend.activate(scope, 'agent', digest, None) is True, 'activation acknowledgment required')
        active = self._mapping(scope, tools)
        require(active['phase'] == 'executing' and active['generation'] == 0 and active['agent_token_sha256'] == digest,
                'positive activation required')
        return True

    @staticmethod
    def tools():
        task = json.loads((Path('/app/baseline-invoice.json')).read_text())
        require(len(task['permitted_tools']) == 10 and task['principal_id'] == 'billing-drafter', 'ten-tool task required')
        return task['permitted_tools']

    def cleanup(self):
        require(self._read('prepared.json') == {'acknowledged': True}, 'prepared run required')
        scope = self._scope()
        tools = self._read('owned.json')['tools']
        mapping = self._mapping(scope, tools)
        if mapping['phase'] == 'executing':
            receipt = self.backend.seal(scope, 'agent')
            validate('FenceReceipt', receipt)
            require((receipt['status'], receipt['phase'], receipt['generation'], receipt['commit_acknowledged'],
                     receipt['remaining_inflight']) == ('settled', 'agent_sealed', 1, True, 0), 'positive seal required')
            self._write('seal.json', receipt)
            mapping = self._mapping(scope, tools)
        receipt = self._read('seal.json')
        require((mapping['phase'], mapping['generation'], mapping['agent_token_sha256']) == ('agent_sealed', 1, None),
                'inactive owned mapping required')
        snapshot, observed = self.backend.capture(scope, 'agent_only')
        require(observed == mapping and set(snapshot['tables']) == set(manage.TABLES), 'complete settled capture required')
        bind_snapshot(snapshot, observed, receipt, scope, 'agent_only')
        self._write('settled.json', snapshot)
        # The live test created exactly one draft (two-hour SVC-CONSULT for CUST-001).
        invoices = snapshot['tables']['invoices']
        require(len(invoices) == 1 and invoices[0]['customer_id'] == 'CUST-001' and invoices[0]['total_cents'] == 25000,
                'exactly the expected draft required')
        source = fixture_registry.load(fixture_registry.BASELINE_ID)
        require(self.backend.reset_seed(scope, mapping['schema_name'], source) is True, 'reset acknowledgment required')
        after, _ = self.backend.capture(scope, 'after_reset')
        require(manage._fingerprint(source, after['tables']) == source['seed_hash'], 'reset fingerprint required')
        require(self.backend.mark_cleaned(scope) is True, 'cleanup acknowledgment required')
        self._write('cleaned.json', {'acknowledged': True, 'run_id': scope.run_id})
        return True


def main():
    require(len(sys.argv) == 2 and sys.argv[1] in {'prepare', 'cleanup'}, 'fixed harness action required')
    from db.lifecycle import PostgresBackend
    result = getattr(Harness(PostgresBackend.from_private_config()), sys.argv[1])()
    require(result is True, 'harness acknowledgment required')
    print(json.dumps({'action': sys.argv[1], 'acknowledged': True}))


if __name__ == '__main__':
    try:
        main()
    except Exception:
        print('{"acknowledged":false,"error":"t024 harness failed"}')
        sys.exit(1)
