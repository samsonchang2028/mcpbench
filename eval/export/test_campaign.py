"""v2 campaign export over synthetic artifacts (reuses the v1 fixtures)."""
import json
import unittest

from contracts.validate import canonical_hash
from eval.export import campaign
from eval.export.plan import frozen_config_hash
from eval.export.test_export import BUNDLE, ExportTests


class CampaignExportTests(ExportTests):
    def manifest(self):
        cells = [('full_context', 10, None), ('semantic_top_k', 100, 5), ('hybrid', 1000, 3),
                 ('hierarchical', 10, 10), ('full_context', 100, None)]
        return dict(kind='mcpbench.campaign-manifest', campaign_id='t034-fictional', model_id='openai/gpt-oss-20b',
                    provider_slug=BUNDLE['config']['provider_slug'], hosted_config_hash=frozen_config_hash(BUNDLE['config']),
                    attempts=[dict(order_index=i + 1, run_id=r, attempt_id=a, strategy=s, catalog_size=n, k=k,
                                   task_id='baseline-invoice', repetition=1 + i // 3)
                              for i, ((r, a), (s, n, k)) in enumerate(zip(self.ids, cells))])

    def test_rows_carry_dimensions_and_reasons(self):
        self.attempt(0)
        self.attempt(1, 'db_failed')
        manifest = self.manifest()
        rows = campaign.build_rows(manifest, canonical_hash(manifest), self.root)
        self.assertEqual(len(rows), 5)
        for row in rows:
            self.assertEqual(set(row), set(campaign.COLUMN_NAMES))
            self.assertEqual(row['export_schema_version'], 2)
        first, second, missing = rows[0], rows[1], rows[2]
        self.assertEqual((first['strategy'], first['catalog_size'], first['k'], first['repetition_index']), ('full_context', 10, None, 1))
        self.assertEqual(first['null_reasons']['k'], 'not_applicable')
        self.assertEqual((second['strategy'], second['k']), ('semantic_top_k', 5))
        self.assertEqual(first['required_tools_total'], 1)
        self.assertIsNone(first['required_tools_exposed'])  # no retrieval.completed in synthetic trace
        self.assertIn(first['null_reasons']['required_tools_exposed'], ('trace_unavailable', 'no_selection'))
        self.assertEqual(missing['record_status'], 'missing')
        self.assertFalse(missing['comparison_valid'])

    def test_write_never_overwrites_and_round_trips(self):
        self.attempt(0)
        manifest = self.manifest()
        rows = campaign.build_rows(manifest, canonical_hash(manifest), self.root)
        out = self.base / 'out'
        campaign.write(out, rows, manifest, canonical_hash(manifest))
        doc = json.loads((out / campaign.JSON_NAME).read_text())
        self.assertEqual((doc['schema_version'], doc['columns']), (2, list(campaign.COLUMN_NAMES)))
        self.assertEqual((out / campaign.CSV_NAME).read_text().splitlines()[0].split(','), list(campaign.COLUMN_NAMES))
        with self.assertRaises(campaign.CampaignExportError):
            campaign.write(out, rows, manifest, canonical_hash(manifest))


del ExportTests  # run the inherited v1 tests only from their own module

if __name__ == '__main__':
    unittest.main()
