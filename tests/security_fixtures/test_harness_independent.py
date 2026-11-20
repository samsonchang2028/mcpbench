"""Independent private-file and owned-run harness tests with synthetic backend."""
from contextlib import redirect_stdout, redirect_stderr
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import runpy
import stat
import tempfile
import unittest
from unittest.mock import patch

from contracts.validate import ContractError
from db import fixture_registry as registry, manage

PATH = Path(__file__).resolve().parents[2] / 'tests/security/runtime_harness.py'
spec = importlib.util.spec_from_file_location('independent_security_harness', PATH)
harness = importlib.util.module_from_spec(spec)
spec.loader.exec_module(harness)


class Backend:
    def __init__(self):
        self.mappings, self.fixtures, self.tables = {}, {}, {}
        self.actions = []
        self.prepare_ack = True
        self.seal_ack = True
        self.mutate_on_seal = None
        self.fault_settled_run = None
        self.settled_fault = None

    def prepare(self, value, *, fixture_id):
        self.actions.append(('prepare', value['run_id']))
        self.mappings[value['run_id']] = deepcopy(value)
        self.fixtures[value['run_id']] = fixture_id
        self.tables[value['run_id']] = deepcopy(registry.load(fixture_id)['seed'])
        return self.prepare_ack

    def activate(self, scope, mode, digest, request):
        value = self.mappings[scope.run_id]
        value.update(phase='executing', agent_token_sha256=digest)
        self.actions.append(('activate', scope.run_id))
        return True

    def read_mapping(self, scope):
        return deepcopy(self.mappings[scope.run_id])

    def seal(self, scope, fence):
        self.actions.append(('seal', scope.run_id))
        if scope.run_id == self.mutate_on_seal:
            self.tables[scope.run_id]['customers'][0]['name'] = 'LATE WRITE COMMITTED DURING SEAL'
        self.mappings[scope.run_id].update(phase='agent_sealed', generation=1,
                                         agent_token_sha256=None, verifier_token_sha256=None)
        return dict(schema_version=1, run_id=scope.run_id, attempt_id=scope.attempt_id,
                    fence='agent', status='settled', generation=1, phase='agent_sealed',
                    commit_acknowledged=self.seal_ack, committed_at='2026-11-20T12:00:00Z',
                    remaining_inflight=0, elapsed_ms=1)

    def capture(self, scope, stage):
        value = self.mappings[scope.run_id]
        snapshot = dict(schema_version=1, run_id=scope.run_id, attempt_id=scope.attempt_id,
                     stage=stage, captured_at='2026-11-20T12:01:00Z',
                     settlement_generation=None if stage == 'diagnostic' else value['generation'],
                     tables=deepcopy(self.tables[scope.run_id]))
        observed = deepcopy(value)
        if stage == 'agent_only' and scope.run_id == self.fault_settled_run:
            field = self.settled_fault
            if field == 'missing_table':
                del snapshot['tables']['idempotency_records']
            elif field == 'observed_mapping':
                observed['run_id'] = 'run-wrong-owned-mapping'
            elif field == 'settlement_generation':
                snapshot[field] = 0
            elif field == 'stage':
                snapshot[field] = 'diagnostic'
                snapshot['settlement_generation'] = None
            else:
                snapshot[field] = 'wrong-settled-identity'
        return snapshot, observed

    def reset_seed(self, scope, schema, source):
        self.actions.append(('reset', scope.run_id))
        assert schema == self.mappings[scope.run_id]['schema_name']
        assert source == registry.load(self.fixtures[scope.run_id])
        self.tables[scope.run_id] = deepcopy(source['seed'])
        return True

    def mark_cleaned(self, scope):
        self.actions.append(('cleaned', scope.run_id))
        self.mappings[scope.run_id]['phase'] = 'cleaned'
        return True


class HarnessIndependentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='mcpbench-T046-offline-')
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        os.chmod(self.directory, 0o700)
        self.backend = Backend()
        self.now = datetime(2026, 11, 20, 12, tzinfo=timezone.utc)
        self.sleeps = []
        self.subject = harness.SecurityHarness(self.backend, self.directory,
                                               now=lambda: self.now, sleep=self.sleep)

    def sleep(self, duration):
        self.assertLessEqual(duration, 20.01)
        self.sleeps.append(duration)
        self.now += timedelta(seconds=duration)

    def test_full_owned_lifecycle_private_files_and_positive_receipts(self):
        self.assertTrue(self.subject.prepare())
        self.assertEqual(len(self.backend.mappings), 5)
        self.assertEqual(len({m['attempt_id'] for m in self.backend.mappings.values()}), 5)
        self.assertEqual(len({m['schema_name'] for m in self.backend.mappings.values()}), 5)
        self.assertEqual(len(self.sleeps), 1)
        capabilities = []
        for name in harness.LABELS:
            owned = json.loads((self.directory / (name + '.owned.json')).read_text())
            auth = json.loads((self.directory / (name + '.json')).read_text())
            capabilities.append(auth['capability'])
            value = self.backend.mappings[owned['run_id']]
            self.assertEqual(value['tenant_id'], 'TENANT-002' if name == 'peer' else 'TENANT-001')
            self.assertEqual(value['principal_id'], 'billing-reader' if name == 'reader' else 'billing-drafter')
            self.assertEqual(set(value['allowed_tools']), set(harness.READ_TOOLS if name == 'reader' else harness.TOOLS))
            activation = json.loads((self.directory / (name + '.activation.json')).read_text())
            self.assertLess(datetime.fromisoformat(activation['activated_at']),
                            datetime.fromisoformat(value['not_after']))
            if name != 'sealed':
                self.assertEqual(value['agent_token_sha256'], hashlib.sha256(auth['capability'].encode()).hexdigest())
            for path in self.directory.iterdir():
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual(len(set(capabilities)), 5)
        self.assertTrue(self.subject.capture('before'))
        self.assertTrue(self.subject.capture('after'))
        self.assertTrue(self.subject.cleanup())
        expected = set(self.backend.mappings)
        self.assertEqual({run for action, run in self.backend.actions if action == 'reset'}, expected)
        self.assertEqual({run for action, run in self.backend.actions if action == 'cleaned'}, expected)
        self.assertEqual(len([1 for action, _ in self.backend.actions if action == 'seal']), 5)
        for path in self.directory.iterdir():
            if path.name not in {name + '.json' for name in harness.LABELS}:
                data = path.read_text()
                self.assertFalse(any(secret in data for secret in capabilities))

    def test_changed_application_table_prevents_completion_and_all_cleanup(self):
        self.subject.prepare()
        self.subject.capture('before')
        peer = next(run for run, fixture in self.backend.fixtures.items() if fixture == registry.SECURITY_PEER_ID)
        self.backend.tables[peer]['customers'][0]['name'] = 'MUTATED AFTER DENIAL'
        with self.assertRaises(ContractError):
            self.subject.capture('after')
        with self.assertRaises((ContractError, FileNotFoundError)):
            self.subject.cleanup()
        self.assertFalse(any(action in {'reset', 'cleaned'} for action, _ in self.backend.actions))

    def test_unacknowledged_prepare_never_activates_or_cleans_up(self):
        self.backend.prepare_ack = False
        with self.assertRaises(ContractError):
            self.subject.prepare()
        self.assertEqual([action for action, _ in self.backend.actions], ['prepare'])
        self.assertTrue((self.directory / 'drafter.owned.json').exists())
        self.assertFalse((self.directory / 'prepared.json').exists())

    def test_write_committing_during_last_fence_is_retained_and_no_run_reset(self):
        self.subject.prepare()
        self.subject.capture('before')
        self.subject.capture('after')
        owned = self.subject._record('expired')
        self.backend.mutate_on_seal = owned['run_id']
        with self.assertRaises(ContractError):
            self.subject.cleanup()
        self.assertFalse(any(action in {'reset', 'cleaned'} for action, _ in self.backend.actions))
        self.assertEqual(self.backend.tables[owned['run_id']]['customers'][0]['name'],
                         'LATE WRITE COMMITTED DURING SEAL')

    def test_last_settled_snapshot_must_bind_all_identity_and_tables_before_any_reset(self):
        self.subject.prepare()
        self.subject.capture('before')
        self.subject.capture('after')
        # The already sealed mapping is last in the closed run order. Its error
        # must prevent resetting even earlier successfully sealed mappings.
        self.backend.fault_settled_run = self.subject._record('sealed')['run_id']
        for fault in ('run_id', 'attempt_id', 'settlement_generation', 'stage',
                      'missing_table', 'observed_mapping'):
            with self.subTest(fault=fault):
                self.backend.settled_fault = fault
                # Each case needs fresh receipts/files; use a new private child.
                directory = self.directory / fault
                directory.mkdir(mode=0o700)
                backend = Backend()
                subject = harness.SecurityHarness(backend, directory, now=lambda: self.now,
                                                   sleep=self.sleep)
                subject.prepare(); subject.capture('before'); subject.capture('after')
                backend.fault_settled_run = subject._record('sealed')['run_id']
                backend.settled_fault = fault
                with self.assertRaises(ContractError):
                    subject.cleanup()
                self.assertFalse(any(action in {'reset', 'cleaned'} for action, _ in backend.actions))

    def test_unacknowledged_seal_retains_evidence_without_reset(self):
        self.backend.seal_ack = False
        with self.assertRaises(ContractError):
            self.subject.prepare()
        self.assertFalse((self.directory / 'prepared.json').exists())
        self.assertFalse(any(action in {'reset', 'cleaned'} for action, _ in self.backend.actions))

    def test_reused_directory_bad_mode_and_symlink_paths_reject(self):
        (self.directory / 'old').write_text('previous evidence')
        with self.assertRaises(ContractError):
            self.subject.prepare()
        self.assertEqual(self.backend.actions, [])
        os.chmod(self.directory, 0o755)
        with self.assertRaises(ContractError):
            self.subject._directory()
        os.chmod(self.directory, 0o700)
        alias = self.directory / 'alias'
        alias.symlink_to(self.directory, target_is_directory=True)
        subject = harness.SecurityHarness(self.backend, alias)
        with self.assertRaises(OSError):
            subject._directory()

    def test_auth_replacement_symlinks_and_world_readable_files_reject(self):
        self.subject.prepare()
        path = self.directory / 'peer.owned.json'
        os.chmod(path, 0o644)
        with self.assertRaises(ContractError):
            self.subject._record('peer')
        path.unlink()
        path.symlink_to(self.directory / 'drafter.owned.json')
        with self.assertRaises(OSError):
            self.subject._record('peer')

    def test_cli_error_redacts_driver_secret_and_does_not_accept_custom_path(self):
        secret = 'SYNTHETIC-CONTROL-PASSWORD-DO-NOT-PRINT'
        from db.lifecycle import PostgresBackend
        output, errors = io.StringIO(), io.StringIO()
        with patch.object(PostgresBackend, 'from_private_config', side_effect=RuntimeError(secret)), patch(
                'sys.argv', [str(PATH), 'prepare']), redirect_stdout(output), redirect_stderr(errors):
            with self.assertRaises(SystemExit) as result:
                runpy.run_path(str(PATH), run_name='__main__')
        self.assertEqual(result.exception.code, 1)
        self.assertEqual(json.loads(output.getvalue()),
                         {'acknowledged': False, 'error': 'security harness failed'})
        self.assertNotIn(secret, output.getvalue() + errors.getvalue())
        with patch.object(PostgresBackend, 'from_private_config') as factory, patch(
                'sys.argv', [str(PATH), 'prepare', '/tmp/model-selected-path']):
            with self.assertRaises(ContractError):
                harness.main()
            factory.assert_not_called()


if __name__ == '__main__':
    unittest.main()
