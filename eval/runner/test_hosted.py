"""Offline artifact and evidence joins; synthetic files, no child or provider."""
from copy import deepcopy
import os
from pathlib import Path
import tempfile
import unittest

from contracts.validate import canonical_bytes, load_file
from eval.runner.artifacts import Artifacts
from eval.runner.hosted import join_core, read_json, read_jsonl
from eval.runner.test_lifecycle import LifecycleTests, ScriptedBackend

ROOT = Path(__file__).resolve().parents[2]


class HostedArtifactTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.files = Artifacts(self.root)
        self.bundle = load_file(ROOT/'contracts/hosted/v1/bundle.example.json')

    def publish(self, name, raw):
        path = self.root/name
        path.write_bytes(raw)
        path.chmod(0o600)
        return path

    def test_fixed_bare_filenames_are_read_at_output_root(self):
        result = self.bundle['result']['agent_result']
        self.publish('result.json', canonical_bytes(result))
        calls = self.bundle['calls']
        self.publish('hosted-calls.jsonl', b''.join(canonical_bytes(row)+b'\n' for row in calls))
        self.assertEqual(read_json(self.files, 'result.json', 'AgentResult'), result)
        self.assertEqual(read_jsonl(self.files, 'hosted-calls.jsonl', 'HostedCall'), calls)

    def test_bare_filename_allowlist_and_parent_traversal(self):
        raw = canonical_bytes(self.bundle['result']['agent_result'])
        self.publish('other.json', raw)
        for name in ('other.json', '../result.json', '/tmp/result.json'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                read_json(self.files, name, 'AgentResult')

    def test_symlink_hardlink_and_permissive_output_rejected(self):
        raw = canonical_bytes(self.bundle['result']['agent_result'])
        source = self.publish('source.json', raw)
        path = self.root/'result.json'
        path.symlink_to(source)
        with self.assertRaises(OSError):
            read_json(self.files, 'result.json', 'AgentResult')
        path.unlink()
        os.link(source, path)
        with self.assertRaisesRegex(ValueError, 'hosted_artifact_boundary'):
            read_json(self.files, 'result.json', 'AgentResult')
        path.unlink()
        self.publish('result.json', raw).chmod(0o644)
        with self.assertRaisesRegex(ValueError, 'hosted_artifact_boundary'):
            read_json(self.files, 'result.json', 'AgentResult')

    def core_events(self, retry_index):
        backend = ScriptedBackend()
        events = LifecycleTests.invoice_trace(None, backend)
        stream_id = self.bundle['calls'][0]['agent_stream_id']
        for index, event in enumerate(events):
            event.update(schema_version=2, stream_id=stream_id, source='agent',
                         run_id=self.bundle['request']['run_id'], attempt_id=self.bundle['request']['attempt_id'],
                         sequence=index+1, elapsed_ms=index)
        events[0]['data']['retry_index'] = retry_index
        final = deepcopy(events[-1])
        for name in ('call_id', 'parent_call_id'):
            final.pop(name, None)
        final.update(event_id='agent-finished', sequence=len(events)+1, elapsed_ms=len(events),
                     event_type='agent.finished', phase='agent', status='ok',
                     data={'result':deepcopy(self.bundle['result']['agent_result'])})
        return events+[final]

    def test_core_without_tool_retry_joins(self):
        self.assertTrue(join_core(self.bundle, {'agent':self.core_events(0)}))

    def test_tool_retry_without_transient_marker_rejected(self):
        with self.assertRaisesRegex(ValueError, 'hosted_tool_retry_unmarked'):
            join_core(self.bundle, {'agent':self.core_events(1)})


if __name__ == '__main__':
    unittest.main()


class RequestCatalogTest(unittest.TestCase):
    def test_scaled_identities_match_served_manifests(self):
        import json
        from pathlib import Path
        from eval.runner.hosted import SCALED_REQUEST_CATALOGS, request_catalog
        root = Path(__file__).resolve().parents[2]
        for size, (cid, chash) in SCALED_REQUEST_CATALOGS.items():
            served = json.loads((root / f'internal/catalog/served/{size}.manifest.json').read_text())
            self.assertEqual((served['catalog_id'], served['catalog_sha256']), (cid, chash))
            self.assertEqual(request_catalog(size), (cid, chash))
        self.assertEqual(request_catalog(10)[0], 'billing-baseline')
        with self.assertRaises(ValueError):
            request_catalog(50)
        # T049 family 2: every size from the served v2 manifests; family 1 unchanged.
        from eval.runner.hosted import V2_REQUEST_CATALOGS, catalog_family_of
        for size, (cid, chash) in V2_REQUEST_CATALOGS.items():
            served = json.loads((root / f'internal/catalog/served/v2/{size}.manifest.json').read_text())
            self.assertEqual((served['catalog_id'], served['catalog_sha256']), (cid, chash))
            self.assertEqual((request_catalog(size, '2'), catalog_family_of(cid)), ((cid, chash), '2'))
        self.assertEqual(catalog_family_of('billing-scaled-100'), '1')
        for bad in ((50, '2'), (10, '3')):
            with self.assertRaises(ValueError):
                request_catalog(*bad)
