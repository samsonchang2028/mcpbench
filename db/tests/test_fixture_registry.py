"""Offline immutable fixture and established lifecycle identity checks."""
from copy import deepcopy
from pathlib import Path
import re
import unittest
from unittest.mock import Mock, patch

from contracts.validate import ROOT, ContractError, load_file, seed_hash
from db import fixture_registry as registry, manage, lifecycle
from eval.grading.oracle import RunScope, registration


class FixtureRegistryTests(unittest.TestCase):
    def setUp(self):
        self.mapping = load_file(ROOT / 'v1/run-mapping.example.json')

    def metadata(self, source):
        return (1, manage.migration_digest(), source['fixture_version'], source['tenant_id'], source['seed_hash'])

    def test_baseline_default_and_distinct_security_canary(self):
        baseline, peer = registry.load(), registry.load(registry.SECURITY_PEER_ID)
        self.assertEqual(baseline, manage.fixture())
        self.assertNotEqual(baseline['tenant_id'], peer['tenant_id'])
        self.assertNotEqual(baseline['fixture_id'], peer['fixture_id'])
        self.assertEqual(peer['fixture_version'], '1')
        self.assertTrue({r['name'] for r in baseline['seed']['customers']}.isdisjoint(
            {r['name'] for r in peer['seed']['customers']}))
        self.assertEqual(peer['seed_hash'], seed_hash(peer))

    def test_registered_versions_match_existing_bootstrap_constraint(self):
        # Version numbers belong to each fixture ID. Both registrations must
        # satisfy the real unchanged control-plane schema, not only JSON shape.
        bootstrap = (Path(manage.__file__).parent / 'bootstrap.sql').read_text()
        constraint = re.search(r"fixture_version text NOT NULL CHECK \(fixture_version = '([^']+)'\)",
                               bootstrap)
        self.assertIsNotNone(constraint)
        for fixture_id in (registry.BASELINE_ID, registry.SECURITY_PEER_ID):
            self.assertEqual(registry.load(fixture_id)['fixture_version'], constraint.group(1))

    def test_unknown_paths_and_self_consistent_tampering_reject(self):
        for bad in ('unknown', 'db/fixtures/security-peer-v1.json', '../fixture.json', None, {}):
            with self.assertRaises(ValueError):
                registry.load(bad)
        source = registry.load(registry.SECURITY_PEER_ID)
        source['seed']['customers'][0]['name'] = 'Changed'
        source['seed_hash'] = seed_hash(source)
        with patch.object(registry, 'load_file', return_value=source):
            with self.assertRaises(ValueError):
                registry.load(registry.SECURITY_PEER_ID)

    def test_every_metadata_field_is_pinned_and_missing_rejects(self):
        for fixture_id in (registry.BASELINE_ID, registry.SECURITY_PEER_ID):
            source = registry.load(fixture_id)
            mapping = dict(self.mapping, tenant_id=source['tenant_id'])
            row = self.metadata(source)
            self.assertEqual(registry.resolve(mapping, row), source)
            for bad in (None, (), (True, *row[1:]), *[
                    (*row[:i], 'wrong', *row[i+1:]) for i in range(5)]):
                with self.subTest(fixture=fixture_id, bad=bad):
                    with self.assertRaises(ValueError):
                        registry.resolve(mapping, bad)
            with self.assertRaises(ValueError):
                registry.resolve(dict(mapping, tenant_id='TENANT-999'), row)

    def test_full_content_and_migration_pin(self):
        source = registry.load()
        altered = deepcopy(source)
        altered['fixture_id'] = registry.SECURITY_PEER_ID
        with self.assertRaises(ValueError):
            registry.registered(altered)
        with patch.object(registry.hashlib, 'sha256') as digest:
            digest.return_value.hexdigest.return_value = '0' * 64
            with self.assertRaises(ValueError):
                registry.load()

    def test_peer_does_not_enter_benchmark_oracle(self):
        peer = registry.load(registry.SECURITY_PEER_ID)
        mapping = dict(self.mapping, tenant_id=peer['tenant_id'])
        with self.assertRaises(ValueError):
            registration(mapping, RunScope(mapping['run_id'], mapping['attempt_id'], 'test-key'), peer)

    def test_missing_metadata_zero_exception_is_baseline_only_and_absent(self):
        mapping = dict(self.mapping, phase='prepared', generation=0,
                       agent_token_sha256=None, verifier_token_sha256=None, verifier_scope=None)
        conn = Mock()
        conn.execute.return_value.fetchone.return_value = None
        self.assertEqual(manage._registered_fixture(conn, mapping, allow_baseline_zero=True), registry.load())
        for changed, allow, schema_exists in (({}, False, False), ({}, True, True),
                ({'tenant_id': 'TENANT-002'}, True, False),
                ({'phase': 'agent_sealed', 'generation': 1}, True, False),
                ({'agent_token_sha256': 'a' * 64}, True, False)):
            conn.execute.return_value.fetchone.side_effect = None
            conn.execute.return_value.fetchone.return_value = None
            if schema_exists:
                conn.execute.return_value.fetchone.side_effect = [None, (1,)]
            with self.assertRaises(manage.DatabaseStateError):
                manage._registered_fixture(conn, dict(mapping, **changed), allow_baseline_zero=allow)

    def test_prepare_peer_requires_explicit_id_before_database_writes(self):
        mapping = dict(self.mapping, phase='prepared', generation=0, agent_token_sha256=None,
                       tenant_id='TENANT-002')
        conn = Mock()
        with self.assertRaises(manage.DatabaseStateError):
            manage.prepare(conn, mapping)
        conn.execute.assert_not_called()

    def test_peer_lifecycle_reset_and_cleanup_use_registered_metadata(self):
        from db.tests.test_lifecycle import Connection
        from types import SimpleNamespace
        peer = registry.load(registry.SECURITY_PEER_ID)
        mapping = dict(self.mapping, tenant_id=peer['tenant_id'], phase='agent_sealed',
                       generation=1, agent_token_sha256=None)
        scope = RunScope(mapping['run_id'], mapping['attempt_id'], 'test-key')
        metadata = self.metadata(peer)
        connections = []
        def factory(role):
            def connect(deadline):
                conn = Connection(role, mapping, tables=peer['seed'])
                original = conn.execute
                def execute(query, params=None):
                    result = original(query, params)
                    if isinstance(query, str) and 'SELECT version,migration_sha256' in query:
                        return SimpleNamespace(fetchone=lambda: metadata)
                    return result
                conn.execute = execute
                connections.append(conn)
                return conn
            return connect
        def backend():
            return lifecycle.PostgresBackend(controller_factory=factory('controller'),
                                              grader_factory=factory('grader'))
        with patch.object(manage, '_seed', return_value=peer['seed_hash']) as reseed:
            self.assertTrue(backend().reset_seed(scope, mapping['schema_name'], peer))
            self.assertEqual(reseed.call_args.args[2], peer)
        self.assertTrue(backend().mark_cleaned(scope))
        self.assertEqual(connections[-1].mapping['phase'], 'cleaned')
        for source, row in ((registry.load(), metadata), (peer, None)):
            metadata = row
            with self.assertRaises(ContractError):
                backend().reset_seed(scope, mapping['schema_name'], source)
            self.assertFalse(any(q.startswith('DELETE FROM') for q, _ in connections[-1].calls))


if __name__ == '__main__':
    unittest.main()
