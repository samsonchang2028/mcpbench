"""Offline tests for the T052 follow-up runner (rebinding of run_t051)."""
import importlib
import json
import sys
import unittest
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))


def fresh():
    for name in ('run_t052', 'run_t051'):
        sys.modules.pop(name, None)
    return importlib.import_module('run_t052')


class T052DesignTest(unittest.TestCase):
    def test_design_is_18_cells_one_repetition(self):
        m = fresh()
        b = m.bind()
        attempts = b.planned_attempts()
        self.assertEqual(len(attempts), 18)
        self.assertEqual(Counter(a['strategy'] for a in attempts), {'full_context': 6, 'semantic_top_k': 6, 'hierarchical': 6})
        self.assertEqual({a['catalog_size'] for a in attempts}, {1000})
        self.assertEqual({a['k'] for a in attempts if a['strategy'] != 'full_context'}, {10})
        self.assertEqual(Counter(a['task_id'] for a in attempts), {t: 3 for t in m.TASKS})
        self.assertEqual([a['run_id'] for a in attempts], [f'run-t052-{n:03d}' for n in range(1, 19)])
        ranked = [a['selection'] for a in attempts if a['strategy'] != 'full_context']
        self.assertEqual({s['index_file'] for s in ranked}, {'catalog/scaled-v2/1000.t052.prod-index.json'})
        self.assertEqual({s['protocol'] for s in ranked}, {'mcpbench-retrieval-v2'})
        self.assertEqual(attempts, b.planned_attempts())  # seeded, repeatable

    def test_binding_isolates_paths_and_ids(self):
        b = fresh().bind()
        self.assertTrue(str(b.MANIFEST).endswith('docs/benchmark/campaign/t052-v3.json'))
        self.assertTrue(str(b.RUNS).endswith('artifacts/private/t052-runs/attempts'))
        self.assertEqual((b.PRIVATE_PREFIX, b.BASE.image_tag, b.BASE.artifacts_parent), ('t052-campaign', 't052-v3', b.RUNS))
        doc = b.manifest_document('2026-12-04T00:00:00Z')
        self.assertEqual((doc['campaign_id'], doc['attempt_count'], doc['cells_per_repetition']), ('t052-v3', 18, 18))
        self.assertEqual(doc['tasks'], list(b.TASKS))

    def test_t051_module_unchanged_without_bind(self):
        fresh()
        import run_t051
        self.assertEqual(len(run_t051.planned_attempts()), 270)

    def test_corpus_guard_and_index_block(self):
        b = fresh().bind()
        b.heldout_v2_only(list(b.TASKS))  # rebound: v3 corpus check passes
        with self.assertRaises(SystemExit):
            b.heldout_v2_only(['studio-billable-timesheet-ids'])
        text = 'x\n<!-- t052-campaign-indexes\n{"catalog/scaled-v2/1000.t052.prod-index.json": "ab"}\n-->\n'
        self.assertEqual(b.registered_index_hashes(text), {'catalog/scaled-v2/1000.t052.prod-index.json': 'ab'})
        with self.assertRaisesRegex(SystemExit, 'Addendum B'):
            b.registered_index_hashes('<!-- campaign-indexes\n{}\n-->')
        self.assertEqual(set(b.heldout_query_hashes()), set(b.TASKS))


if __name__ == '__main__':
    unittest.main()
