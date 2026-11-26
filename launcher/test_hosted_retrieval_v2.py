"""T049: protocol-v2 (breadth catalog) operator selection; offline, no Docker or network."""
from pathlib import Path
import unittest

from contracts.validate import load_file
from launcher.hosted_retrieval import (PROTOCOL_V1, PROTOCOL_V2, STRATEGIES, committed_indexes, catalog_sha256,
                                       select_retrieval)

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
                    # Not launchable until the agent argv and request catalog mapping are wired.
                    self.assertEqual(code(lambda: s.argv), 'hosted_retrieval_protocol_unwired')
        full = select_retrieval('full_context', catalog_size=1000, k=None, index_file=None, reported=False, protocol=PROTOCOL_V2)
        self.assertEqual(full.protocol_id, PROTOCOL_V2)
        self.assertEqual(code(lambda: full.argv), 'hosted_retrieval_protocol_unwired')

    def test_v1_default_unchanged_and_families_do_not_cross(self):
        v1 = select_retrieval('hybrid', catalog_size=100, k=5, index_file='catalog/scaled/100.prod-index.json', reported=False)
        self.assertEqual(v1.protocol_id, PROTOCOL_V1)
        self.assertTrue(v1.argv)
        self.assertNotIn('catalog/scaled-v2/100.prod-index.json', committed_indexes(ROOT))
        self.assertNotIn('catalog/scaled/100.prod-index.json', committed_indexes(ROOT, PROTOCOL_V2))
        self.assertNotEqual(catalog_sha256(100, ROOT), catalog_sha256(100, ROOT, PROTOCOL_V2))
        self.assertEqual(catalog_sha256(10, ROOT), catalog_sha256(10, ROOT, PROTOCOL_V2))
        for name, expected, fn in [
            ('v2 index under v1', 'hosted_retrieval_index_unregistered',
             lambda: select_retrieval('hybrid', catalog_size=100, k=5, index_file='catalog/scaled-v2/100.prod-index.json', reported=False)),
            ('v1 index under v2', 'hosted_retrieval_index_unregistered',
             lambda: select_retrieval('hybrid', catalog_size=100, k=5, index_file='catalog/scaled/100.prod-index.json', reported=False, protocol=PROTOCOL_V2)),
            ('v2 index at other size', 'hosted_retrieval_index_stale',
             lambda: select_retrieval('hybrid', catalog_size=1000, k=5, index_file='catalog/scaled-v2/100.prod-index.json', reported=False, protocol=PROTOCOL_V2)),
            ('unknown protocol', 'hosted_retrieval_protocol',
             lambda: select_retrieval('hybrid', catalog_size=100, k=5, index_file=None, reported=False, protocol='mcpbench-retrieval-v9')),
            ('v2 k off grid', 'hosted_retrieval_k',
             lambda: select_retrieval('hybrid', catalog_size=100, k=4, index_file='catalog/scaled-v2/100.prod-index.json', reported=False, protocol=PROTOCOL_V2)),
        ]:
            with self.subTest(name):
                self.assertEqual(code(fn), expected)


if __name__ == '__main__':
    unittest.main()
