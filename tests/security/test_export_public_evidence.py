import json
import unittest
from pathlib import Path

from tests.security.export_public_evidence import build, validate_closed

BASE = Path(__file__).resolve().parents[2] / 'artifacts/admission/t020-runtime-20261121'
ATTEMPT = BASE / 'attempt-02'
PRIVATE = Path(__file__).resolve().parents[2] / 'artifacts/private/t020-runtime-20261121-02'


@unittest.skipUnless(ATTEMPT.is_dir() and PRIVATE.is_dir(), 'T020 attempt-02 evidence absent')
class TestT020PublicExport(unittest.TestCase):
    def test_build_attempt_02(self):
        doc = build(ATTEMPT, PRIVATE)
        validate_closed(doc)
        self.assertTrue(doc['service_boundary_proven'])
        case_total = sum(len(b['cases']) for b in doc['go_live_cases'])
        self.assertGreater(case_total, 50)
        self.assertEqual(len(doc['reader_denial_events']), 1)
        self.assertEqual(doc['reader_denial_events'][0]['failure']['code'], 'authorization_denied')
        for block in doc['mapping_receipts']:
            self.assertIn('identity', block)
            blob = json.dumps(block)
            self.assertNotIn('capability', blob.lower())


if __name__ == '__main__':
    unittest.main()