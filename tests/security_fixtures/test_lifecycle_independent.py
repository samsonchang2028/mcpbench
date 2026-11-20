"""Independent guards using in-memory query recording, never real SQL."""
from contextlib import contextmanager
from copy import deepcopy
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from contracts.validate import ContractError
from db import fixture_registry as registry, manage, lifecycle
from eval.grading.oracle import RunScope
from test_registry_independent import mapping, metadata, PEER


class RecordingConnection:
    def __init__(self, migration, exists=False):
        self.migration = migration
        self.exists = exists
        self.calls = []

    def execute(self, query, params=None):
        text = query if isinstance(query, str) else query.as_string()
        self.calls.append((text, params))
        value = None
        if 'FROM bench_control.schema_migrations' in text:
            value = self.migration
        elif 'FROM pg_namespace' in text:
            value = (1,) if self.exists else None
        return SimpleNamespace(fetchone=lambda: value, rowcount=1)


@contextmanager
def transaction(*args, **kwargs):
    yield


class LifecycleIndependentTests(unittest.TestCase):
    def test_prepare_peer_requires_explicit_id_and_tenant_before_connection_use(self):
        for tenant, fixture_id in (('TENANT-002', registry.BASELINE_ID),
                                    ('TENANT-001', PEER), ('TENANT-999', PEER),
                                    ('TENANT-002', '../peer.json')):
            conn = Mock()
            with self.subTest(tenant=tenant, selected=fixture_id):
                with self.assertRaises((ValueError, ContractError)):
                    manage.prepare(conn, mapping(tenant), fixture_id=fixture_id)
                conn.execute.assert_not_called()

    def test_all_public_mutators_reject_bad_metadata_before_application_mutation(self):
        peer = registry.load(PEER)
        wrong = list(metadata(peer)); wrong[1] = '0' * 64
        for tenant in ('TENANT-001', 'TENANT-002', 'TENANT-999'):
            for row in (None, tuple(wrong), metadata(registry.load()), metadata(peer)):
                if row and row[3] == tenant and row[1] != '0' * 64:
                    continue
                for function in (manage.migrate, manage.seed, manage.rollback):
                    conn = RecordingConnection(row, exists=True)
                    with self.subTest(tenant=tenant, row=row, operation=function.__name__):
                        with patch.object(manage, '_transaction', transaction), patch.object(
                                manage, '_mapping', return_value=mapping(tenant)):
                            with self.assertRaises((ValueError, ContractError)):
                                function(conn, 'run-test')
                        self.assertTrue(conn.calls)
                        self.assertTrue(all(query.startswith('SELECT') for query, _ in conn.calls))

    def test_baseline_zero_exception_is_narrow_and_peer_never_inferred(self):
        original = mapping()
        variants = [dict(original, tenant_id='TENANT-002'), dict(original, tenant_id='TENANT-999'),
                    dict(original, phase='executing', agent_token_sha256='a' * 64),
                    dict(original, phase='agent_sealed', generation=1),
                    dict(original, agent_token_sha256='a' * 64),
                    dict(original, verifier_token_sha256='a' * 64),
                    dict(original, verifier_scope={'invoice_id': 'INV-001'})]
        self.assertEqual(manage._registered_fixture(RecordingConnection(None), original,
                                                   allow_baseline_zero=True), registry.load())
        with self.assertRaises(ValueError):
            manage._registered_fixture(RecordingConnection(None, exists=True), original,
                                       allow_baseline_zero=True)
        with self.assertRaises(ValueError):
            manage._registered_fixture(RecordingConnection(None), original)
        for value in variants:
            with self.subTest(changed=value):
                with self.assertRaises((ValueError, ContractError)):
                    manage._registered_fixture(RecordingConnection(None), value,
                                               allow_baseline_zero=True)

    def backend(self, conn, value):
        backend = lifecycle.PostgresBackend(controller_factory=lambda _: None,
                                            grader_factory=lambda _: None)
        @contextmanager
        def scoped(*args, **kwargs):
            yield conn
        backend._transaction = scoped
        backend._mapping = lambda *args, **kwargs: deepcopy(value)
        return backend

    def test_reset_and_cleanup_missing_wrong_identity_and_active_state_never_write(self):
        source = registry.load(PEER)
        original = mapping('TENANT-002')
        original.update(phase='agent_sealed', generation=1)
        scope = RunScope(original['run_id'], original['attempt_id'], 'test-key')
        wrong = list(metadata(source)); wrong[2] = 'other-version'
        for row in (None, tuple(wrong), metadata(registry.load())):
            for operation in ('reset_seed', 'mark_cleaned'):
                conn = RecordingConnection(row)
                backend = self.backend(conn, original)
                with self.subTest(operation=operation, row=row):
                    with self.assertRaisesRegex(ContractError, '^lifecycle backend failed$'):
                        if operation == 'reset_seed':
                            backend.reset_seed(scope, original['schema_name'], source)
                        else:
                            backend.mark_cleaned(scope)
                    self.assertTrue(all(q.startswith('SELECT') for q, _ in conn.calls))
                    self.assertIn(scope.run_id, backend._unsafe)
        for changed in ({'phase': 'executing', 'generation': 0, 'agent_token_sha256': 'a' * 64},
                        {'agent_token_sha256': 'a' * 64}, {'verifier_token_sha256': 'b' * 64}):
            for operation in ('reset_seed', 'mark_cleaned'):
                conn = RecordingConnection(metadata(source))
                backend = self.backend(conn, dict(original, **changed))
                with self.subTest(operation=operation, changed=changed):
                    with self.assertRaises(ContractError):
                        if operation == 'reset_seed':
                            backend.reset_seed(scope, original['schema_name'], source)
                        else:
                            backend.mark_cleaned(scope)
                    self.assertFalse(any(q.startswith(('DELETE', 'UPDATE', 'INSERT')) for q, _ in conn.calls))

    def test_peer_reset_only_deletes_exact_registered_schema_and_seven_tables(self):
        source = registry.load(PEER)
        value = mapping('TENANT-002')
        value.update(phase='agent_sealed', generation=1)
        conn = RecordingConnection(metadata(source))
        backend = self.backend(conn, value)
        backend._tables = lambda *args: deepcopy(source['seed'])
        scope = RunScope(value['run_id'], value['attempt_id'], 'test-key')
        with patch.object(manage, '_check_shape'), patch.object(manage, '_seed',
                                                               return_value=source['seed_hash']) as seed:
            self.assertTrue(backend.reset_seed(scope, value['schema_name'], source))
            seed.assert_called_once_with(conn, value, source)
        deletes = [q for q, _ in conn.calls if q.startswith('DELETE')]
        expected = {f'DELETE FROM "{value["schema_name"]}"."{table}"' for table in manage.TABLES}
        self.assertEqual(set(deletes), expected)
        self.assertEqual(len(deletes), 7)
        self.assertFalse(any('CASCADE' in q or 'TRUNCATE' in q for q, _ in conn.calls))

    def test_peer_cleanup_uses_peer_fingerprint_and_only_updates_own_registry(self):
        source = registry.load(PEER)
        value = mapping('TENANT-002')
        value.update(phase='agent_sealed', generation=1)
        conn = RecordingConnection(metadata(source))
        backend = self.backend(conn, value)
        backend._tables = lambda *args: deepcopy(source['seed'])
        scope = RunScope(value['run_id'], value['attempt_id'], 'test-key')
        with patch.object(manage, '_check_shape'):
            self.assertTrue(backend.mark_cleaned(scope))
        updates = [(q, params) for q, params in conn.calls if q.startswith('UPDATE')]
        self.assertEqual(len(updates), 1)
        self.assertIn('WHERE run_id=%s', updates[0][0])
        self.assertEqual(updates[0][1][-1], value['run_id'])


if __name__ == '__main__':
    unittest.main()
