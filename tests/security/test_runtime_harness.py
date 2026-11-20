"""Scripted controller tests only; no PostgreSQL, network or private config."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import importlib.util
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from contracts.validate import ContractError
from db import fixture_registry, manage

_SPEC = importlib.util.spec_from_file_location('security_runtime_harness',
                                              Path(__file__).with_name('runtime_harness.py'))
runtime = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(runtime)


class Backend:
    def __init__(self, clock):
        self.clock = clock
        self.mappings, self.tables, self.sources = {}, {}, {}
        self.calls = []
        self.activation_ack = True

    def prepare(self, mapping, *, fixture_id):
        self.calls.append(('prepare', mapping['run_id'], fixture_id))
        source = fixture_registry.load(fixture_id)
        self.mappings[mapping['run_id']] = deepcopy(mapping)
        self.tables[mapping['run_id']] = deepcopy(source['seed'])
        self.sources[mapping['run_id']] = source
        return True

    def read_mapping(self, scope):
        return deepcopy(self.mappings[scope.run_id])

    def activate(self, scope, mode, digest, verification):
        mapping = self.mappings[scope.run_id]
        assert self.clock() < datetime.fromisoformat(mapping['not_after'])
        mapping.update(phase='executing', agent_token_sha256=digest)
        return self.activation_ack

    def capture(self, scope, stage):
        mapping = self.read_mapping(scope)
        return (dict(schema_version=1, run_id=scope.run_id, attempt_id=scope.attempt_id,
                     stage=stage, captured_at=manage._wire(self.clock()),
                     settlement_generation=None if stage == 'diagnostic' else mapping['generation'],
                     tables=deepcopy(self.tables[scope.run_id])), mapping)

    def seal(self, scope, fence):
        self.calls.append(('seal', scope.run_id))
        mapping = self.mappings[scope.run_id]
        mapping.update(phase='agent_sealed', generation=1, agent_token_sha256=None)
        return dict(schema_version=1, run_id=scope.run_id, attempt_id=scope.attempt_id,
                    fence=fence, status='settled', generation=1, phase='agent_sealed',
                    commit_acknowledged=True, committed_at=manage._wire(self.clock()),
                    remaining_inflight=0, elapsed_ms=1)

    def reset_seed(self, scope, schema, source):
        self.calls.append(('reset', scope.run_id))
        assert self.mappings[scope.run_id]['phase'] == 'agent_sealed'
        assert self.mappings[scope.run_id]['agent_token_sha256'] is None
        assert schema == self.mappings[scope.run_id]['schema_name']
        assert source == self.sources[scope.run_id]
        self.tables[scope.run_id] = deepcopy(source['seed'])
        return True

    def mark_cleaned(self, scope):
        self.calls.append(('cleaned', scope.run_id))
        self.mappings[scope.run_id]['phase'] = 'cleaned'
        return True


class RuntimeHarnessTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)
        self.now = datetime(2026, 11, 20, tzinfo=timezone.utc)
        self.backend = Backend(lambda: self.now)
        self.harness = runtime.SecurityHarness(self.backend, self.directory,
                now=lambda: self.now, sleep=self.sleep)

    def sleep(self, duration):
        self.assertLessEqual(duration, 20.01)
        self.now += timedelta(seconds=duration)

    def test_constructor_inert_then_five_fresh_private_fixtures(self):
        self.assertFalse(list(self.directory.iterdir()))
        self.assertTrue(self.harness.prepare())
        self.assertEqual(len(self.backend.mappings), 5)
        for label in runtime.LABELS:
            auth = self.harness._read(label + '.json')
            mapping = self.backend.mappings[auth['run_id']]
            self.assertEqual(mapping['tenant_id'], 'TENANT-002' if label == 'peer' else 'TENANT-001')
            self.assertEqual(mapping['principal_id'], 'billing-reader' if label == 'reader' else 'billing-drafter')
            if label == 'sealed':
                self.assertIsNone(mapping['agent_token_sha256'])
            if label == 'expired':
                self.assertLess(datetime.fromisoformat(mapping['not_after']), self.now)
                self.assertIsNotNone(mapping['agent_token_sha256'])
            for file in self.directory.iterdir():
                self.assertEqual(file.stat().st_mode & 0o777, 0o600)
        with self.assertRaises(ContractError):
            self.harness.prepare()

    def test_complete_snapshots_then_scoped_acknowledged_cleanup(self):
        self.harness.prepare()
        owned = set(self.backend.mappings)
        self.harness.capture('before')
        self.harness.capture('after')
        self.assertTrue(self.harness.cleanup())
        self.assertEqual({run for call, run, *rest in self.backend.calls if call == 'reset'}, owned)
        self.assertTrue(all(m['phase'] == 'cleaned' for m in self.backend.mappings.values()))
        self.assertEqual(len([c for c in self.backend.calls if c[0] == 'seal']), 5)
        for label in runtime.LABELS:
            self.assertEqual(set(self.harness._read(label + '.before.json')['tables']), set(manage.TABLES))
            self.assertEqual(self.harness._read(label + '.settled.json')['stage'], 'agent_only')

    def test_write_committed_during_seal_preserves_entire_cohort(self):
        self.harness.prepare()
        self.harness.capture('before')
        self.harness.capture('after')
        peer = self.harness._record('peer')['run_id']
        seal = self.backend.seal
        def late_write(scope, fence):
            if scope.run_id == peer:
                self.backend.tables[peer]['customers'][0]['name'] = 'Late committed mutation'
            return seal(scope, fence)
        with patch.object(self.backend, 'seal', side_effect=late_write):
            with self.assertRaisesRegex(ContractError, 'settled application state changed'):
                self.harness.cleanup()
        self.assertFalse(any(c[0] in {'reset', 'cleaned'} for c in self.backend.calls))
        self.assertTrue(all(m['phase'] == 'agent_sealed' for m in self.backend.mappings.values()))
        for label in runtime.LABELS:
            self.assertTrue((self.directory / (label + '.settled.json')).exists())
        self.assertEqual(self.harness._read('peer.settled.json')['tables']['customers'][0]['name'],
                         'Late committed mutation')

    def test_last_new_seal_uncertainty_causes_zero_resets(self):
        self.harness.prepare()
        self.harness.capture('before')
        self.harness.capture('after')
        expired = self.harness._record('expired')['run_id']
        seal = self.backend.seal
        def uncertain(scope, fence):
            if scope.run_id == expired:
                raise TimeoutError('unknown acknowledgment')
            return seal(scope, fence)
        with patch.object(self.backend, 'seal', side_effect=uncertain):
            with self.assertRaises(TimeoutError):
                self.harness.cleanup()
        self.assertFalse(any(c[0] in {'reset', 'cleaned'} for c in self.backend.calls))
        self.assertTrue(all((self.directory / (label + '.owned.json')).exists() for label in runtime.LABELS))

    def test_last_settled_capture_uncertainty_causes_zero_resets(self):
        self.harness.prepare()
        self.harness.capture('before')
        self.harness.capture('after')
        sealed = self.harness._record('sealed')['run_id']
        capture = self.backend.capture
        def uncertain(scope, stage):
            if scope.run_id == sealed and stage == 'agent_only':
                raise TimeoutError('unknown capture')
            return capture(scope, stage)
        with patch.object(self.backend, 'capture', side_effect=uncertain):
            with self.assertRaises(TimeoutError):
                self.harness.cleanup()
        self.assertFalse(any(c[0] in {'reset', 'cleaned'} for c in self.backend.calls))
        self.assertTrue(all(m['phase'] == 'agent_sealed' for m in self.backend.mappings.values()))
        self.assertTrue((self.directory / 'expired.settled.json').exists())

    def test_misbound_final_settled_capture_causes_zero_resets(self):
        self.harness.prepare()
        self.harness.capture('before')
        self.harness.capture('after')
        sealed = self.harness._record('sealed')['run_id']
        capture = self.backend.capture
        def misbound(scope, stage):
            snapshot, mapping = capture(scope, stage)
            if scope.run_id == sealed and stage == 'agent_only':
                snapshot['attempt_id'] = 'attempt-wrong'
            return snapshot, mapping
        with patch.object(self.backend, 'capture', side_effect=misbound):
            with self.assertRaises(ContractError):
                self.harness.cleanup()
        self.assertFalse(any(c[0] in {'reset', 'cleaned'} for c in self.backend.calls))

    def test_any_application_mutation_blocks_cleanup(self):
        self.harness.prepare()
        self.harness.capture('before')
        run = self.harness._record('peer')['run_id']
        self.backend.tables[run]['customers'][0]['name'] = 'Mutation'
        with self.assertRaisesRegex(ContractError, 'state changed'):
            self.harness.capture('after')
        with self.assertRaises( OSError):
            self.harness.cleanup()
        self.assertFalse(any(c[0] == 'reset' for c in self.backend.calls))

    def test_unknown_activation_ack_preserves_evidence_without_cleanup(self):
        self.backend.activation_ack = False
        with self.assertRaisesRegex(ContractError, 'activation acknowledgment'):
            self.harness.prepare()
        self.assertTrue((self.directory / 'drafter.owned.json').exists())
        self.assertFalse((self.directory / 'prepared.json').exists())
        with self.assertRaises(OSError):
            self.harness.cleanup()
        self.assertFalse(any(c[0] == 'reset' for c in self.backend.calls))

    def test_private_directory_and_symlink_checks_precede_backend(self):
        os.chmod(self.directory, 0o755)
        with self.assertRaises(ContractError):
            self.harness.prepare()
        os.chmod(self.directory, 0o700)
        link = self.directory / 'link'
        link.symlink_to(self.directory, target_is_directory=True)
        harness = runtime.SecurityHarness(self.backend, link)
        with self.assertRaises(OSError):
            harness.prepare()
        self.assertFalse(self.backend.calls)

    def test_capture_actions_are_closed(self):
        for action in ('../after', 'reset', 'diagnostic', ''):
            with self.assertRaises(ContractError):
                self.harness.capture(action)
        self.assertFalse(self.backend.calls)


if __name__ == '__main__':
    unittest.main()
