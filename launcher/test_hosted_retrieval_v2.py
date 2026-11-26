"""T049: protocol-v2 (breadth catalog) operator selection; offline, no Docker or network."""
from pathlib import Path
import unittest

from contracts.hosted_validate import pinned_argv
from contracts.validate import load_file
from eval.runner.hosted import catalog_family_of, request_catalog
from launcher.hosted_retrieval import (PROTOCOL_V1, PROTOCOL_V2, STRATEGIES, committed_indexes, catalog_sha256,
                                       select_retrieval)
from launcher.transport import mcp_catalog_args

ROOT = Path(__file__).resolve().parents[1]


def code(fn):
    try:
        fn()
    except ValueError as e:
        return str(e)
    return None


class HostedRetrievalV2(unittest.TestCase):
    def test_v2_selections_bind_breadth_catalog_indexes(self):
        for size in (10, 100, 1000):
            index = f'catalog/scaled-v2/{size}.prod-index.json'
            manifest = load_file(ROOT/f'catalog/scaled-v2/{size}.prod-index.manifest.json')
            for strategy in STRATEGIES[1:]:
                with self.subTest(size=size, strategy=strategy):
                    s = select_retrieval(strategy, catalog_size=size, k=5, index_file=index, reported=False, protocol=PROTOCOL_V2)
                    self.assertEqual((s.protocol_id, s.index_sha256, s.catalog_size), (PROTOCOL_V2, manifest['index_sha256'], size))
                    self.assertEqual(s.pin()['catalog_size'], size)
                    self.assertEqual(s.argv, pinned_argv(strategy) + ' --protocol mcpbench-retrieval-v2')
                    self.assertEqual(s.catalog_family, '2')
                    # The request catalog identity is the served family-2 catalog.
                    cid, chash = request_catalog(size, s.catalog_family)
                    self.assertEqual((cid, chash, catalog_family_of(cid)), (manifest['catalog_id'], manifest['catalog_sha256'], '2'))
                    self.assertEqual(mcp_catalog_args(size, s.catalog_family), ['--catalog-family', '2', '--catalog-size', str(size)])
        for size in (10, 100, 1000):
            full = select_retrieval('full_context', catalog_size=size, k=None, index_file=None, reported=False, protocol=PROTOCOL_V2)
            self.assertEqual((full.protocol_id, full.argv), (PROTOCOL_V2, pinned_argv('full_context') + ' --protocol mcpbench-retrieval-v2'))

    def test_v1_default_unchanged_and_families_do_not_cross(self):
        v1 = select_retrieval('hybrid', catalog_size=100, k=5, index_file='catalog/scaled/100.prod-index.json', reported=False)
        self.assertEqual(v1.protocol_id, PROTOCOL_V1)
        self.assertEqual((v1.argv, v1.catalog_family), (pinned_argv('hybrid'), '1'))
        self.assertEqual((mcp_catalog_args(10), mcp_catalog_args(100)), ([], ['--catalog-size', '100']))
        self.assertEqual(request_catalog(100), request_catalog(100, '1'))
        self.assertEqual(catalog_family_of(request_catalog(10)[0]), '1')
        for bad in ((10, '3'), (50, '2'), (10, '0')):
            with self.assertRaises(ValueError):
                mcp_catalog_args(*bad)
        self.assertNotIn('catalog/scaled-v2/100.prod-index.json', committed_indexes(ROOT))
        self.assertNotIn('catalog/scaled/100.prod-index.json', committed_indexes(ROOT, PROTOCOL_V2))
        self.assertNotEqual(catalog_sha256(100, ROOT), catalog_sha256(100, ROOT, PROTOCOL_V2))
        # v2 size 10 carries the description overlay: its own catalog identity.
        self.assertNotEqual(catalog_sha256(10, ROOT), catalog_sha256(10, ROOT, PROTOCOL_V2))
        for name, expected, fn in [
            ('v2 index under v1', 'hosted_retrieval_index_unregistered',
             lambda: select_retrieval('hybrid', catalog_size=100, k=5, index_file='catalog/scaled-v2/100.prod-index.json', reported=False)),
            ('v1 index under v2', 'hosted_retrieval_index_unregistered',
             lambda: select_retrieval('hybrid', catalog_size=100, k=5, index_file='catalog/scaled/100.prod-index.json', reported=False, protocol=PROTOCOL_V2)),
            ('ten-tool index under v2', 'hosted_retrieval_index_unregistered',
             lambda: select_retrieval('hybrid', catalog_size=10, k=5, index_file='catalog/v1/ten-tool.prod-index.json', reported=False, protocol=PROTOCOL_V2)),
            ('v2 index at other size', 'hosted_retrieval_index_stale',
             lambda: select_retrieval('hybrid', catalog_size=1000, k=5, index_file='catalog/scaled-v2/100.prod-index.json', reported=False, protocol=PROTOCOL_V2)),
            ('unknown protocol', 'hosted_retrieval_protocol',
             lambda: select_retrieval('hybrid', catalog_size=100, k=5, index_file=None, reported=False, protocol='mcpbench-retrieval-v9')),
            ('v2 k off grid', 'hosted_retrieval_k',
             lambda: select_retrieval('hybrid', catalog_size=100, k=4, index_file='catalog/scaled-v2/100.prod-index.json', reported=False, protocol=PROTOCOL_V2)),
        ]:
            with self.subTest(name):
                self.assertEqual(code(fn), expected)



class HostedLifecycleV2(unittest.TestCase):
    def test_v2_selection_completes_synthetic_hosted_lifecycle(self):
        # T051 attempt 1 was refused before launch: HostedRuntimeManifestV2 allowed only
        # catalog/(v1|scaled) index paths. Drive the real launcher lifecycle with v2 selections.
        import tempfile
        import launcher.test_hosted_pinned as pinned
        cases = (('full_context', 10, None), ('semantic_top_k', 10, 10), ('hybrid', 1000, 3), ('hierarchical', 100, 5))
        for strategy, size, k in cases:
            with self.subTest(strategy=strategy, size=size):
                sel = select_retrieval(strategy, catalog_size=size, k=k, reported=k is not None, protocol=PROTOCOL_V2,
                                       index_file=None if k is None else f'catalog/scaled-v2/{size}.prod-index.json')
                with tempfile.TemporaryDirectory() as root:
                    _, transport, _, ledger, final = pinned.lifecycle(root, sel, transport_class=pinned.CapturingTransport)
                    ledger.close()
                self.assertEqual((final['action'], final['original_pass'], final['failure']), ('complete', True, None))
                self.assertEqual(transport.agent_command[-2:], ['--protocol', PROTOCOL_V2])


if __name__ == '__main__':
    unittest.main()
