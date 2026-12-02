"""Offline tests for the T051 campaign runner: design counts, seeded order and run control flow."""
import collections
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_t051 as t051  # noqa: E402


class DesignTest(unittest.TestCase):
    def test_counts_and_blocks(self):
        attempts = t051.planned_attempts()
        self.assertEqual(len(t051.cells()), 90)
        self.assertEqual(len(attempts), 270)
        self.assertEqual(len({a['run_id'] for a in attempts}), 270)
        self.assertEqual([a['order_index'] for a in attempts], list(range(1, 271)))
        for block in (1, 2, 3):
            rows = [(a['strategy'], a['catalog_size'], a['task_id'], a['k']) for a in attempts if a['block'] == block]
            self.assertEqual(sorted(rows, key=repr), sorted(t051.cells(), key=repr))
        per_cell = collections.Counter((a['strategy'], a['catalog_size'], a['task_id'], a['k']) for a in attempts)
        self.assertEqual(set(per_cell.values()), {3})

    def test_order_is_seeded_and_stable(self):
        self.assertEqual(t051.planned_attempts(), t051.planned_attempts())
        self.assertEqual(t051.manifest_document('2026-11-26T00:00:00Z'), t051.manifest_document('2026-11-26T00:00:00Z'))
        first = [a for a in t051.planned_attempts() if a['block'] == 1]
        self.assertNotEqual([(a['strategy'], a['catalog_size'], a['task_id'], a['k']) for a in first], t051.cells())

    def test_manifest_pins_p2_config_hash(self):
        doc = t051.manifest_document('2026-11-26T00:00:00Z')
        self.assertEqual(doc['hosted_config_hash'], t051.P2_CONFIG_HASH)
        self.assertEqual((doc['model_id'], doc['provider_slug']), ('google/gemma-4-31b-it', 'deepinfra/fp8'))

    def test_selection_is_protocol_v2(self):
        for a in t051.planned_attempts():
            sel = a['selection']
            self.assertEqual(sel['protocol'], 'mcpbench-retrieval-v2')
            ranked = a['strategy'] != 'full_context'
            self.assertEqual(sel['reported'], ranked)
            self.assertEqual(sel['k'] is None, not ranked)
            self.assertEqual(sel['index_file'], f"catalog/scaled-v2/{a['catalog_size']}.prod-index.json" if ranked else None)

    def test_tasks_are_the_heldout_v2_corpus(self):
        t051.heldout_v2_only(t051.TASKS)
        with self.assertRaises(SystemExit):
            t051.heldout_v2_only(['baseline-invoice'])

    def test_addendum_block_parse(self):
        text = 'x\n<!-- campaign-indexes\n{"catalog/scaled-v2/10.prod-index.json": "ab"}\n-->\n'
        self.assertEqual(t051.registered_index_hashes(text), {'catalog/scaled-v2/10.prod-index.json': 'ab'})
        with self.assertRaises(SystemExit):
            t051.registered_index_hashes('no block')


class IndexCheckTest(unittest.TestCase):
    def manifest(self, **kw):
        queries = t051.heldout_query_hashes()
        doc = dict(index_file='catalog/scaled-v2/100.prod-index.json', protocol_id='mcpbench-retrieval-v2',
                   queries=[dict(query_sha256=d, task_ids=[t]) for t, d in queries.items()])
        doc.update(kw)
        return doc, queries

    def test_complete_v2_index_passes(self):
        doc, queries = self.manifest()
        t051.check_index_manifest(doc, 'catalog/scaled-v2/100.prod-index.json', queries)

    def test_dev_only_index_is_refused(self):
        doc, queries = self.manifest(queries=[])
        with self.assertRaises(SystemExit):
            t051.check_index_manifest(doc, 'catalog/scaled-v2/100.prod-index.json', queries)

    def test_v1_protocol_index_is_refused(self):
        doc, queries = self.manifest(protocol_id='mcpbench-retrieval-v1')
        with self.assertRaises(SystemExit):
            t051.check_index_manifest(doc, 'catalog/scaled-v2/100.prod-index.json', queries)

    def test_committed_campaign_indexes_hold_heldout_vectors(self):
        import json as _json
        queries = t051.heldout_query_hashes()
        for size in t051.SIZES:  # rebuilt for PREREGISTRATION-v2.md Addendum A
            name = t051.index_file(size)
            doc = _json.loads((t051.ROOT / name.replace('.prod-index.json', '.prod-index.manifest.json')).read_text())
            t051.check_index_manifest(doc, name, queries)


class RunFlowTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.saved = (t051.RUNS, t051.MANIFEST)
        t051.RUNS = base / 'attempts'
        t051.RUNS.mkdir()
        rows = t051.planned_attempts()[:5]
        t051.MANIFEST = base / 'manifest.json'
        t051.MANIFEST.write_text(json.dumps(dict(attempts=rows)))
        self.launched, self.logs = [], []

    def tearDown(self):
        t051.RUNS, t051.MANIFEST = self.saved
        self.tmp.cleanup()

    def log(self, msg, **_):
        self.logs.append(msg)

    def runner(self, outage=(), refuse=()):
        refused = set(refuse)

        def go(cfg):
            run_id = cfg.planned_run['run_id']
            self.launched.append(run_id)
            if run_id in refused:
                refused.discard(run_id)  # refused once, then starts
                return 3
            d = t051.RUNS / run_id / 'agent-output/transport'
            d.mkdir(parents=True)
            usage = [dict(status='error', error_kind='transport_unknown')] if run_id in outage else [dict(status='success')]
            (d / 'hosted-result.json').write_text(json.dumps(dict(usage=usage)))
            return 0
        return go

    def test_serial_order_and_skip_existing(self):
        (t051.RUNS / 'run-t051-001').mkdir()
        code = t051.run_all(runner=self.runner(), blocked=lambda: False, settle=lambda r: True, guard=lambda: True, log=self.log)
        self.assertEqual(code, 0)
        self.assertEqual(self.launched, [f'run-t051-{i:03d}' for i in range(2, 6)])

    def test_outage_pauses_then_continues(self):
        calls = []
        code = t051.run_all(runner=self.runner(outage={'run-t051-002'}), blocked=lambda: False, settle=lambda r: True,
                            guard=lambda: calls.append(1) or True, log=self.log)
        self.assertEqual((code, len(calls), len(self.launched)), (0, 1, 5))

    def test_outage_guard_gives_up_stops(self):
        code = t051.run_all(runner=self.runner(outage={'run-t051-002'}), blocked=lambda: False, settle=lambda r: True,
                            guard=lambda: False, log=self.log)
        self.assertEqual(code, 1)
        self.assertEqual(self.launched, ['run-t051-001', 'run-t051-002'])
        self.assertIn('outage_guard_gave_up', self.logs[-1])

    def test_not_started_runs_once_at_end(self):
        code = t051.run_all(runner=self.runner(refuse={'run-t051-002'}), blocked=lambda: False, settle=lambda r: True,
                            guard=lambda: True, log=self.log)
        self.assertEqual(code, 0)
        self.assertEqual(self.launched, ['run-t051-001', 'run-t051-002', 'run-t051-003', 'run-t051-004', 'run-t051-005',
                                         'run-t051-002'])

    def test_refused_twice_is_logged_not_started_final(self):
        refuse_always = self.runner()

        def go(cfg):
            if cfg.planned_run['run_id'] == 'run-t051-003':
                self.launched.append('run-t051-003')
                return 3
            return refuse_always(cfg)
        code = t051.run_all(runner=go, blocked=lambda: False, settle=lambda r: True, guard=lambda: True, log=self.log)
        self.assertEqual(code, 0)
        self.assertEqual(self.launched.count('run-t051-003'), 2)
        self.assertTrue(any('not_started_final' in m for m in self.logs))

    def test_settles_the_attempt_launched_last_not_the_next_existing(self):
        import os
        (t051.RUNS / 'run-t051-001').mkdir()
        (t051.RUNS / 'run-t051-003').mkdir()  # launched in an earlier session, out of order
        os.utime(t051.RUNS / 'run-t051-001', (1, 1))
        os.utime(t051.RUNS / 'run-t051-003', (2, 2))
        settled = []
        code = t051.run_all(runner=self.runner(), blocked=lambda: True, settle=lambda r: settled.append(r) or True,
                            guard=lambda: True, log=self.log)
        self.assertEqual(code, 0)
        self.assertEqual(self.launched, ['run-t051-002', 'run-t051-004', 'run-t051-005'])
        self.assertEqual(settled, ['run-t051-003', 'run-t051-002', 'run-t051-004', 'run-t051-005'])

    def test_unsettled_ledger_stops(self):
        code = t051.run_all(runner=self.runner(), blocked=lambda: True, settle=lambda r: False, guard=lambda: True, log=self.log)
        self.assertEqual((code, self.launched), (1, []))



class LedgerK2Test(unittest.TestCase):
    """BUG-083: paid runs use a per-key ledger; the key-1 ledger is retired."""

    def test_runner_uses_new_key_ledger(self):
        import hosted_runner
        self.assertEqual(hosted_runner.KEY_REF, 'openrouter-key-2')
        self.assertNotIn(hosted_runner.SHARED_LEDGER, hosted_runner.RETIRED_LEDGERS)
        self.assertEqual(hosted_runner.SHARED_LEDGER.name, 'openrouter-ledger-k2')

    def test_provision_creates_empty_ledger_and_carries_pins(self):
        import os
        from unittest import mock
        import provision_ledger_k2 as prov
        from launcher.hosted_ledger import HostedLedger
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            os.chmod(base, 0o700)
            old, new = base / 'old', base / 'new'
            old.mkdir(mode=0o700)
            (old / 'endpoint-pin-abc.json').write_text('{"pin": 1}')
            with mock.patch.object(prov, 'SHARED_LEDGER', new), mock.patch.object(prov, 'RETIRED_LEDGERS', (old,)), \
                    mock.patch.object(prov, 'ROOT', base):
                prov.main()
                with self.assertRaises(SystemExit):
                    prov.main()
            self.assertEqual((new / 'endpoint-pin-abc.json').read_text(), '{"pin": 1}')
            with HostedLedger.open(new, key_ref='openrouter-key-2') as ledger:
                self.assertEqual(ledger.snapshot()['grants'], [])
            self.assertEqual(sorted(p.name for p in old.iterdir()), ['endpoint-pin-abc.json'])

    def test_ledger_blocked_never_creates_a_ledger(self):
        import sqlite3
        from unittest import mock
        import run_probe
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(run_probe, 'SHARED_LEDGER', Path(tmp)):
                with self.assertRaises(sqlite3.OperationalError):
                    run_probe.ledger_blocked()
            self.assertFalse((Path(tmp) / 'ledger.sqlite').exists())

    def test_key_limit_guard(self):
        from decimal import Decimal
        from unittest import mock
        import budget
        import hosted_runner
        self.assertEqual(hosted_runner.KEY_LIMIT_MAX_USD, Decimal('9.66580272'))
        snap = lambda limit, rem: lambda key: dict(key_limit_usd=Decimal(limit), effective_remaining_usd=Decimal(rem))
        with mock.patch.object(budget, 'snapshot', snap('5', '5')):
            self.assertTrue(hosted_runner.credits_ok())
        with mock.patch.object(budget, 'snapshot', snap('5', '0')):
            self.assertFalse(hosted_runner.credits_ok())
        with mock.patch.object(budget, 'snapshot', snap('10', '10')):
            with self.assertRaises(SystemExit):
                hosted_runner.credits_ok()

    def test_plan_carries_new_key_ref(self):
        from unittest import mock
        import hosted_runner
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            __import__("os").chmod(base, 0o700)
            with mock.patch.object(hosted_runner, 'SHARED_LEDGER', base / 'ledger'):
                cfg = t051.dataclasses.replace(t051.BASE, task_id=t051.TASKS[0], retrieval=None,
                                               artifacts_parent=base / 'attempts')
                plan = json.loads(hosted_runner.write_plan(cfg, {}, base / 'run').read_text())
            self.assertEqual((plan['key_ref'], plan['ledger_root']), ('openrouter-key-2', str(base / 'ledger')))

if __name__ == '__main__':
    unittest.main()
