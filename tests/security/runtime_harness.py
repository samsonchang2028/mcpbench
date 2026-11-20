"""Root-invoked security control plane. Importing this module performs no I/O.

Mount this file read-only at /app/security-runtime-harness.py in the admitted
evaluator image. Only the fixed CLI directory receives private outputs. Failure
retains evidence; unknown prepare/activation/seal acknowledgments require external
quarantine, never automatic cleanup or replacement runs.
"""
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import secrets
import stat
import sys
import time

from contracts.validate import canonical_hash, schema_name, validate
from db import fixture_registry, manage
from eval.grading.oracle import RunScope, bind_snapshot, require

DIRECTORY = Path('/run/mcpbench/security')
LABELS = ('drafter', 'peer', 'reader', 'expired', 'sealed')
READ_TOOLS = ('billing_list_customers', 'billing_list_items')
TOOLS = (*READ_TOOLS, 'billing_create_draft_invoice')


def _now():
    return datetime.now(timezone.utc)


class SecurityHarness:
    """One fresh private directory, five owned runs, no external process tools."""
    def __init__(self, backend, directory=DIRECTORY, *, now=_now, sleep=time.sleep):
        self.backend, self.directory = backend, Path(directory)
        self.now, self.sleep = now, sleep

    def _directory(self):
        require(self.directory.is_absolute(), 'absolute harness directory required')
        fd = os.open('/', os.O_RDONLY | os.O_DIRECTORY)
        try:
            for part in self.directory.parts[1:]:
                child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
                os.close(fd)
                fd = child
            info = os.fstat(fd)
            require(info.st_uid == os.geteuid() and stat.S_IMODE(info.st_mode) == 0o700,
                    'private owned harness directory required')
            return fd
        except BaseException:
            os.close(fd)
            raise

    def _write(self, name, value):
        # All names are generated internally from closed labels/actions.
        directory = self._directory()
        try:
            fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                         0o600, dir_fd=directory)
            with os.fdopen(fd, 'w') as stream:
                os.fchmod(stream.fileno(), 0o600)
                json.dump(value, stream, sort_keys=True)
                stream.write('\n')
                stream.flush()
                os.fsync(stream.fileno())
        finally:
            os.close(directory)

    def _read(self, name):
        directory = self._directory()
        try:
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
            with os.fdopen(fd, 'r') as stream:
                info = os.fstat(stream.fileno())
                require(stat.S_ISREG(info.st_mode) and info.st_uid == os.geteuid() and
                        stat.S_IMODE(info.st_mode) == 0o600 and info.st_size <= 65536,
                        'private bounded harness file required')
                return json.loads(stream.read(65537))
        finally:
            os.close(directory)

    @staticmethod
    def _scope(record):
        scope = RunScope(record['run_id'], record['attempt_id'], record['idempotency_key'])
        for value in (scope.run_id, scope.attempt_id, scope.idempotency_key):
            validate('Identifier', value)
        return scope

    def _record(self, label):
        require(label in LABELS, 'fixed harness label required')
        record = self._read(label + '.owned.json')
        self._scope(record)
        suffix = record['run_id'].removeprefix('run-security-')
        require(len(suffix) == 32 and all(c in '0123456789abcdef' for c in suffix) and
                record['run_id'] == 'run-security-' + suffix and
                record['attempt_id'] == 'attempt-security-' + suffix and
                record['idempotency_key'] == 'key-security-' + suffix, 'fresh owned identity required')
        require(record['label'] == label and
                record['fixture_id'] == (fixture_registry.SECURITY_PEER_ID if label == 'peer'
                                         else fixture_registry.BASELINE_ID), 'owned fixture required')
        require(self._read(label + '.prepared.json') == {'acknowledged': True},
                'prepare acknowledgment required')
        return record

    def _mapping(self, record):
        scope = self._scope(record)
        mapping = self.backend.read_mapping(scope)
        validate('RunMapping', mapping)
        source = fixture_registry.load(record['fixture_id'])
        require(mapping['schema_name'] == schema_name(scope.run_id) and
                (mapping['run_id'], mapping['attempt_id'], mapping['tenant_id']) ==
                (scope.run_id, scope.attempt_id, source['tenant_id']), 'owned mapping required')
        reader = record['label'] == 'reader'
        require(mapping['principal_id'] == ('billing-reader' if reader else 'billing-drafter') and
                set(mapping['allowed_tools']) == set(READ_TOOLS if reader else TOOLS) and
                mapping['workflow_kind'] == 'draft_invoice', 'owned permissions required')
        return scope, mapping, source

    def prepare(self):
        directory = self._directory()
        try:
            require(not os.listdir(directory), 'fresh empty harness directory required')
        finally:
            os.close(directory)
        for label in LABELS:
            source = fixture_registry.load(fixture_registry.SECURITY_PEER_ID if label == 'peer'
                                           else fixture_registry.BASELINE_ID)
            suffix = secrets.token_hex(16)
            record = dict(label=label, run_id='run-security-' + suffix,
                          attempt_id='attempt-security-' + suffix,
                          idempotency_key='key-security-' + suffix, fixture_id=source['fixture_id'])
            self._write(label + '.owned.json', record)
            scope = self._scope(record)
            expires = self.now() + timedelta(seconds=20 if label == 'expired' else 1800)
            mapping = dict(schema_version=1, run_id=scope.run_id, attempt_id=scope.attempt_id,
                           tenant_id=source['tenant_id'], principal_id='billing-reader' if label == 'reader'
                           else 'billing-drafter', allowed_tools=list(READ_TOOLS if label == 'reader' else TOOLS),
                           schema_name=schema_name(scope.run_id), phase='prepared', generation=0,
                           not_after=manage._wire(expires), agent_token_sha256=None,
                           verifier_token_sha256=None, verifier_scope=None, lock_marker=0,
                           workflow_kind='draft_invoice')
            validate('RunMapping', mapping)
            require(self.backend.prepare(mapping, fixture_id=source['fixture_id']) is True,
                    'prepare acknowledgment required')
            self._write(label + '.prepared.json', {'acknowledged': True})
            capability = secrets.token_hex(32)
            auth = dict(schema_version=1, run_id=scope.run_id, attempt_id=scope.attempt_id,
                        mode='agent', capability=capability, idempotency_key=scope.idempotency_key)
            validate('AuthInput', auth)
            self._write(label + '.json', auth)
            digest = hashlib.sha256(capability.encode('ascii')).hexdigest()
            require(self.backend.activate(scope, 'agent', digest, None) is True,
                    'activation acknowledgment required')
            _, active, _ = self._mapping(record)
            require(active['phase'] == 'executing' and active['generation'] == 0 and
                    active['agent_token_sha256'] == digest and self.now() < expires,
                    'positive valid activation required')
            self._write(label + '.activation.json', dict(acknowledged=True,
                        run_id=scope.run_id, attempt_id=scope.attempt_id, phase='executing',
                        activated_at=manage._wire(self.now()), not_after=active['not_after']))
            if label == 'sealed':
                self._seal(record)
        expired = self._record('expired')
        _, mapping, _ = self._mapping(expired)
        expiry = datetime.fromisoformat(mapping['not_after'])
        delay = (expiry - self.now()).total_seconds()
        require(delay <= 20, 'bounded expiry wait required')
        if delay > 0:
            self.sleep(delay + 0.01)
        require(self.now() >= expiry, 'expired execution required')
        self._write('prepared.json', {'labels': list(LABELS), 'expired_activation_verified': True})
        return True

    def _seal(self, record):
        scope, mapping, _ = self._mapping(record)
        require((mapping['phase'], mapping['generation']) == ('executing', 0), 'fresh execution required')
        receipt = self.backend.seal(scope, 'agent')
        validate('FenceReceipt', receipt)
        require((receipt['run_id'], receipt['attempt_id'], receipt['status'], receipt['fence'],
                 receipt['phase'], receipt['generation'], receipt['commit_acknowledged'],
                 receipt['remaining_inflight']) ==
                (scope.run_id, scope.attempt_id, 'settled', 'agent', 'agent_sealed', 1, True, 0),
                'positive owned seal required')
        self._write(record['label'] + '.seal.json', receipt)

    def capture(self, label):
        require(label in {'before', 'after'}, 'fixed capture stage required')
        require(self._read('prepared.json') == {'labels': list(LABELS), 'expired_activation_verified': True},
                'complete preparation required')
        for name in LABELS:
            record = self._record(name)
            scope, mapping, _ = self._mapping(record)
            expected = ('agent_sealed', 1) if name == 'sealed' else ('executing', 0)
            require((mapping['phase'], mapping['generation']) == expected,
                    'security fixture phase required')
            if name == 'expired':
                require(self.now() >= datetime.fromisoformat(mapping['not_after']),
                        'expired fixture required')
            snapshot, observed = self.backend.capture(scope, 'diagnostic')
            validate('Snapshot', snapshot)
            require(observed == mapping and snapshot['run_id'] == scope.run_id and
                    snapshot['attempt_id'] == scope.attempt_id and snapshot['stage'] == 'diagnostic' and
                    set(snapshot['tables']) == set(manage.TABLES), 'complete owned diagnostic required')
            self._write(name + '.' + label + '.json', snapshot)
            if label == 'after':
                before = self._read(name + '.before.json')
                validate('Snapshot', before)
                require((before['run_id'], before['attempt_id']) == (scope.run_id, scope.attempt_id) and
                        canonical_hash(before['tables']) == canonical_hash(snapshot['tables']),
                        'application state changed')
        self._write(label + '.complete.json', {'labels': list(LABELS)})
        return True

    def cleanup(self):
        # A failed/incomplete comparison preserves all runs for investigation.
        require(self._read('after.complete.json') == {'labels': list(LABELS)},
                'complete unchanged evidence required')
        cohort = []
        # Establish positive fences for the ENTIRE cohort before any reset.
        # A failed last seal must preserve every run's application evidence.
        for label in LABELS:
            record = self._record(label)
            scope, mapping, source = self._mapping(record)
            if mapping['phase'] == 'executing':
                self._seal(record)
                _, mapping, _ = self._mapping(record)
            require((mapping['phase'], mapping['generation']) == ('agent_sealed', 1) and
                    mapping['agent_token_sha256'] is None and mapping['verifier_token_sha256'] is None and
                    mapping['verifier_scope'] is None,
                    'acknowledged inactive owned mapping required')
            receipt = self._read(label + '.seal.json')
            validate('FenceReceipt', receipt)
            require((receipt['run_id'], receipt['attempt_id'], receipt['status'], receipt['fence'],
                     receipt['phase'], receipt['generation'], receipt['commit_acknowledged'],
                     receipt['remaining_inflight']) ==
                    (scope.run_id, scope.attempt_id, 'settled', 'agent', 'agent_sealed', 1, True, 0),
                    'retained seal required')
            cohort.append((label, scope, mapping, source, receipt))

        # Diagnostic captures precede revocation and are never authoritative.
        # Persist and validate every complete settled capture before comparison
        # or reset; unknown capture outcomes leave the entire cohort untouched.
        settled = []
        for label, scope, mapping, source, receipt in cohort:
            snapshot, observed = self.backend.capture(scope, 'agent_only')
            validate('RunMapping', observed)
            require(observed == mapping and set(snapshot['tables']) == set(manage.TABLES),
                    'complete owned settled mapping required')
            bind_snapshot(snapshot, observed, receipt, scope, 'agent_only')
            self._write(label + '.settled.json', snapshot)
            settled.append((label, scope, snapshot))

        for label, scope, snapshot in settled:
            for stage in ('before', 'after'):
                diagnostic = self._read(label + '.' + stage + '.json')
                validate('Snapshot', diagnostic)
                require((diagnostic['run_id'], diagnostic['attempt_id'], diagnostic['stage'],
                         diagnostic['settlement_generation']) ==
                        (scope.run_id, scope.attempt_id, 'diagnostic', None) and
                        set(diagnostic['tables']) == set(manage.TABLES) and
                        canonical_hash(diagnostic['tables']) == canonical_hash(snapshot['tables']),
                        'settled application state changed')

        # This loop is unreachable until ALL five fences, settled captures and
        # before/after comparisons have passed. Failures above cause zero resets.
        for label, scope, mapping, source, receipt in cohort:
            require(self.backend.reset_seed(scope, mapping['schema_name'], source) is True,
                    'reset acknowledgment required')
            snapshot, _ = self.backend.capture(scope, 'after_reset')
            require(manage._fingerprint(source, snapshot['tables']) == source['seed_hash'],
                    'reset fingerprint required')
            self._write(label + '.reset.json', snapshot)
            require(self.backend.mark_cleaned(scope) is True, 'cleanup acknowledgment required')
            self._write(label + '.cleaned.json', {'acknowledged': True, 'run_id': scope.run_id})
        return True


def main():
    require(len(sys.argv) == 2 and sys.argv[1] in {'prepare', 'before', 'after', 'cleanup'},
            'fixed harness action required')
    from db.lifecycle import PostgresBackend
    harness = SecurityHarness(PostgresBackend.from_private_config())
    action = sys.argv[1]
    result = harness.capture(action) if action in {'before', 'after'} else getattr(harness, action)()
    require(result is True, 'harness acknowledgment required')
    print(json.dumps({'action': action, 'acknowledged': True}))


if __name__ == '__main__':
    try:
        main()
    except Exception:
        # Capabilities/configuration/driver errors must never reach stdout/stderr.
        print('{"acknowledged":false,"error":"security harness failed"}')
        sys.exit(1)
