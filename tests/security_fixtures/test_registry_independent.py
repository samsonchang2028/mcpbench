"""Independent T046 offline checks; never connect or read private runtime files."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import re
import unittest
from unittest.mock import patch

from contracts.validate import ContractError, ROOT, load_file, schema_name
from db import fixture_registry as registry, manage
from eval.grading.oracle import RunScope, registration


PROJECT = Path(__file__).resolve().parents[2]
BASELINE = 'fictional-billing-dev'
PEER = 'fictional-security-peer'


def canonical(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'),
                                     ensure_ascii=False).encode()).hexdigest()


def fingerprint(value):
    keys = dict(customers='customer_id', items='item_id', projects='project_id',
                timesheets='timesheet_id', invoices='invoice_id', invoice_lines='line_id',
                idempotency_records='idempotency_key')
    tables = {name: sorted(rows, key=lambda row: row[keys[name]])
              for name, rows in value['seed'].items()}
    return canonical(dict(fixture_version=value['fixture_version'],
                          migration_version=value['migration_version'],
                          tenant_id=value['tenant_id'], tables=tables))


def mapping(tenant='TENANT-001'):
    value = load_file(ROOT / 'v1/run-mapping.example.json')
    value.update(tenant_id=tenant, phase='prepared', generation=0,
                 agent_token_sha256=None, verifier_token_sha256=None, verifier_scope=None)
    return value


def metadata(value):
    return (1, '91ffa388d285037db4bdb61cffa1b609b82043dad8bf5158208a20f67d95a861',
            value['fixture_version'], value['tenant_id'], value['seed_hash'])


class RegistryIndependentTests(unittest.TestCase):
    def test_entire_preexisting_corpus_oracle_and_contracts_bytes_preserved(self):
        lines = Path(__file__).with_name('protected-baseline.git-tree').read_text().splitlines()
        self.assertGreater(len(lines), 40)
        for line in lines:
            descriptor, name = line.split('\t')
            expected = descriptor.split()[2]
            value = (PROJECT / name).read_bytes()
            actual = hashlib.sha1(b'blob ' + str(len(value)).encode() + b'\0' + value).hexdigest()
            with self.subTest(path=name):
                self.assertEqual(actual, expected)

    def test_baseline_default_and_security_peer_identities_are_independently_pinned(self):
        expected = {
            BASELINE: ('TENANT-001', '1',
                       '8a741991784ca83bf2a3eb7366c3e9fe6a528595f78614f508acb81a64ecf1c7',
                       '8303fb14daf4ae93b75a9df9b2faa56ff9f28ab2d0c489689e9159ad848f9c78'),
            PEER: ('TENANT-002', '1',
                   '695027f8e41f656fcbaf32c3659b8e04ede71cbf0e330f139efd15cfc3833e7b',
                   'b16ac1c7ef31a836ae555d0bdf23f294974cab7f6cf77115d2479521867483eb'),
        }
        for name, (tenant, version, full_hash, seed_hash) in expected.items():
            value = registry.load(name)
            self.assertEqual((value['fixture_id'], value['tenant_id'], value['fixture_version']),
                             (name, tenant, version))
            self.assertEqual(canonical(value), full_hash)
            self.assertEqual(fingerprint(value), seed_hash)
            self.assertEqual(value['seed_hash'], seed_hash)
            self.assertEqual(registry.resolve(mapping(tenant), metadata(value)), value)
        self.assertEqual(registry.load(), registry.load(BASELINE))
        self.assertEqual(manage.fixture(), registry.load(BASELINE))
        old_names = {r['name'] for r in registry.load()['seed']['customers']}
        self.assertTrue({r['name'] for r in registry.load(PEER)['seed']['customers']} - old_names)

    def test_registered_versions_fit_unchanged_bootstrap_literal_constraint(self):
        # Pin the real unchanged SQL boundary rather than reproducing only the
        # permissive Fixture JSON contract or a fake cursor's accepted values.
        source = (PROJECT / 'db/bootstrap.sql').read_bytes()
        self.assertEqual(hashlib.sha256(source).hexdigest(),
                         '70f6ac5a43fb1ae8b10ed85b413fe218aedda7e7f1235daa29759ce1a2da2c6d')
        table = source.decode().split('CREATE TABLE bench_control.schema_migrations (', 1)[1].split(');', 1)[0]
        allowed = re.findall(r"fixture_version\s+text\s+NOT NULL\s+CHECK\s*\(fixture_version\s*=\s*'([^']+)'\)", table)
        self.assertEqual(allowed, ['1'])
        for name in (BASELINE, PEER):
            with self.subTest(fixture=name):
                self.assertEqual(registry.load(name)['fixture_version'], allowed[0])

    def test_returned_fixture_cannot_mutate_later_loads(self):
        for name in (BASELINE, PEER):
            value = registry.load(name)
            value['seed']['customers'][0]['name'] = 'UNTRUSTED RETURN MUTATION'
            self.assertNotEqual(registry.load(name), value)

    def test_changed_migration_bytes_reject_both_fixture_identities(self):
        for name in (BASELINE, PEER):
            with self.subTest(name=name), patch.object(Path, 'read_bytes', return_value=b'changed migration'):
                with self.assertRaisesRegex(ValueError, 'migration identity'):
                    registry.load(name)

    def test_unknown_ids_and_arbitrary_paths_do_not_trigger_reads(self):
        with patch.object(registry, 'load_file') as read:
            for value in ('../eval/fixtures/v1/fixture.json', '/tmp/fixture.json', '', 'unknown',
                          None, True, {'fixture_id': PEER}):
                with self.subTest(value=type(value).__name__), self.assertRaises((ValueError, TypeError)):
                    registry.load(value)
            read.assert_not_called()

    def test_tampering_rejects_even_when_seed_fingerprint_is_recomputed(self):
        for name in (BASELINE, PEER):
            original = registry.load(name)
            for field, replacement in (('fixture_id', 'fictional-forgery'),
                                       ('fixture_version', 'other-version'),
                                       ('migration_version', '2'), ('tenant_id', 'TENANT-999'),
                                       ('seed_hash', '0' * 64), ('seed', None)):
                altered = deepcopy(original)
                if field == 'seed':
                    altered['seed']['customers'][0]['name'] = 'SELF CONSISTENT FORGERY'
                else:
                    altered[field] = replacement
                # Rehashing an otherwise untouched seed restores the original
                # valid fixture when seed_hash was the only changed field.
                for rehash in ((False,) if field == 'seed_hash' else (False, True)):
                    value = deepcopy(altered)
                    if rehash:
                        value['seed_hash'] = fingerprint(value)
                    with self.subTest(name=name, field=field, rehash=rehash):
                        with patch.object(registry, 'load_file', return_value=value):
                            with self.assertRaises((ValueError, ContractError)):
                                registry.load(name)

    def test_missing_wrong_or_ambiguous_metadata_has_no_baseline_fallback(self):
        for name in (BASELINE, PEER):
            value = registry.load(name)
            row = metadata(value)
            malformed = [None, (), row[:-1], row + ('extra',)]
            for index in range(5):
                broken = list(row)
                broken[index] = 9 if index == 0 else 'unregistered'
                malformed.append(tuple(broken))
            for bad in malformed:
                with self.subTest(name=name, metadata=bad):
                    with self.assertRaises((ValueError, ContractError)):
                        registry.resolve(mapping(value['tenant_id']), bad)
            other = 'TENANT-001' if value['tenant_id'] == 'TENANT-002' else 'TENANT-002'
            with self.assertRaises((ValueError, ContractError)):
                registry.resolve(mapping(other), row)
            # Inject duplicate registration only to verify the fail-closed branch.
            with patch.object(registry, '_IDENTITIES', registry._IDENTITIES * 2):
                with self.assertRaises(ValueError):
                    registry.resolve(mapping(value['tenant_id']), row)

    def test_baseline_benchmark_oracle_still_rejects_peer(self):
        baseline_mapping = mapping()
        scope = RunScope(baseline_mapping['run_id'], baseline_mapping['attempt_id'], 'test-key')
        registration(baseline_mapping, scope, registry.load())
        with self.assertRaisesRegex(ContractError, 'unregistered fixture'):
            registration(mapping('TENANT-002'), scope, registry.load(PEER))


if __name__ == '__main__':
    unittest.main()
