"""Offline tests for outage_guard (no network: fetch, sleep and clock are injected)."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import outage_guard as og  # noqa: E402

M, P = 'google/gemma-4-31b-it', 'deepinfra/fp8'


def write(root, usage):
    d = Path(root) / 'agent-output/transport'
    d.mkdir(parents=True)
    (d / 'hosted-result.json').write_text(json.dumps(dict(usage=usage)))
    return root


def listing(**row):
    base = dict(tag=P, status=0, uptime_last_5m=100)
    base.update(row)
    return lambda url: dict(data=dict(endpoints=[base, dict(tag='other', status=0)]))


class Clock:
    def __init__(self):
        self.t = 0.0

    def sleep(self, s):
        self.t += s

    def now(self):
        return self.t


class OutageGuardTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_outage_attempt_detected(self):
        self.assertTrue(og.attempt_hit_outage(write(self.tmp.name, [dict(status='unknown', error_kind='transport_unknown')])))

    def test_attempt_with_any_success_is_not_outage(self):
        usage = [dict(status='success', error_kind='none'), dict(status='unknown', error_kind='transport_unknown')]
        self.assertFalse(og.attempt_hit_outage(write(self.tmp.name, usage)))

    def test_model_mistakes_are_not_outage(self):
        self.assertFalse(og.attempt_hit_outage(write(self.tmp.name, [dict(status='failed', error_kind='invalid_response')])))

    def test_missing_result_is_not_outage(self):
        self.assertFalse(og.attempt_hit_outage(self.tmp.name))

    def test_endpoint_health_rules(self):
        self.assertTrue(og.endpoint_healthy(M, P, fetch=listing()))
        self.assertTrue(og.endpoint_healthy(M, P, fetch=listing(uptime_last_5m=None)))
        self.assertFalse(og.endpoint_healthy(M, P, fetch=listing(status=-2)))
        self.assertFalse(og.endpoint_healthy(M, P, fetch=listing(uptime_last_5m=80)))
        self.assertFalse(og.endpoint_healthy(M, P, fetch=listing(tag='deepinfra/turbo')))

        def boom(url):
            raise OSError('dns')
        self.assertFalse(og.endpoint_healthy(M, P, fetch=boom))

    def test_wait_requires_min_wait_and_consecutive_healthy(self):
        c, seq = Clock(), iter([True, False, True, True, True])
        ok = og.wait_until_healthy(M, P, min_wait_s=600, poll_s=60, consecutive=3, sleep=c.sleep, clock=c.now,
                                   check=lambda: next(seq), log=lambda s: None)
        self.assertTrue(ok)
        self.assertEqual(c.t, 600 + 4 * 60)

    def test_wait_gives_up(self):
        c = Clock()
        ok = og.wait_until_healthy(M, P, min_wait_s=600, poll_s=60, max_wait_s=1200, sleep=c.sleep, clock=c.now,
                                   check=lambda: False, log=lambda s: None)
        self.assertFalse(ok)
        self.assertGreaterEqual(c.t, 1200)

    def test_real_t048_outage_rows_classified(self):
        root = Path(__file__).resolve().parents[2] / 'artifacts/private/t048-runs/attempts'
        if not root.exists():
            self.skipTest('T048 artifacts not present')
        hit = sorted(int(p.name[-3:]) for p in root.iterdir() if og.attempt_hit_outage(p))
        self.assertEqual(hit, [9, 10, 11, 12])


if __name__ == '__main__':
    unittest.main()
