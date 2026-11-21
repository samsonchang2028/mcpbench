"""T037 analysis tests over synthetic, fictional exports built in temp dirs.

No network, Docker, database or model call. Multi-strategy cases register a
test-only export schema version (99) with the dimension columns that export v1
lacks; real v1 inputs are single-strategy full_context.
"""
from contextlib import redirect_stderr, redirect_stdout
from fractions import Fraction
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from analysis import load, stats
from analysis.__main__ import main
from analysis.output import analyze, render

ROOT = Path(__file__).resolve().parents[1]
PROTOCOL = ROOT / 'contracts/retrieval/v1/protocol.json'
EXT_COLUMNS = load.V1_COLUMNS + ('catalog_size', 'k', 'repetition_index',
                                 'required_tools_total', 'required_tools_exposed')
EXT = {99: dict(columns=EXT_COLUMNS, strategies=('full_context', 'semantic_top_k', 'hybrid', 'hierarchical'))}


def row(plan, order, kind='success', strategy='full_context', task='draft-invoice', cost=1000, wall=100.0,
        ext=None):
    r = dict.fromkeys(load.V1_COLUMNS)
    r.update(export_schema_version=1, plan_id=plan, plan_hash=_hash(plan), planned_order_index=order,
             run_id=f'run-{plan}-{order}', attempt_id=f'att-{plan}-{order}', task_id=task, strategy=strategy,
             record_status='complete', agent_status='completed', model_id='fictional/model',
             provider_slug='fictional', task_success=True, comparison_valid=True, artifact_complete=True,
             tokens_complete=True, cost_complete=True, currency='USD', failure_count=0, null_reasons={},
             task_wall_ms=wall, lifecycle_wall_ms=wall + 50, post_agent_ms=5, model_request_wall_ms=wall / 2,
             tool_client_ms=3, mcp_server_ms=2, db_ms=1, model_calls=2, failed_model_calls=0, tool_calls=3,
             retries=0, model_retries=0, prompt_tokens=100, completion_tokens=10, reasoning_tokens=0,
             cached_tokens=0, cache_write_tokens=0, total_tokens=110, known_prompt_tokens=100,
             known_completion_tokens=10, cost_nano_usd=cost, known_cost_nano_usd=cost,
             cost_usd=None, cost_basis='host_verified')
    if kind == 'failed':
        r.update(task_success=False, agent_status='failed', failure_stage='grading', failure_code='state_incorrect',
                 failure_count=1)
    elif kind == 'timeout':
        r.update(task_success=False, agent_status='timeout', failure_stage='agent', failure_code='model_timeout',
                 failure_count=1)
    elif kind == 'overflow':
        r.update(task_success=False, agent_status='failed', failure_stage='retrieval',
                 failure_code='context_overflow', failure_count=1)
    elif kind == 'invalid':
        r.update(comparison_valid=False, comparison_invalid_reason='settlement_unverified')
    elif kind == 'missing':
        for c in load.V1_COLUMNS:
            if c not in load.NOT_NULL and c not in ('artifact_complete',):
                r[c] = None
        r.update(record_status='missing', comparison_valid=False, comparison_invalid_reason='attempt_missing',
                 failure_stage='export', failure_code='attempt_missing', failure_count=1, tokens_complete=False,
                 cost_complete=False, artifact_complete=False)
        r['null_reasons'] = {c: 'attempt_missing' for c in load.V1_COLUMNS if r[c] is None}
        r['null_reasons'].pop('failure_stage', None)
    if ext is not None:
        r.update(ext)
        r['export_schema_version'] = 99
    return r


def _hash(plan):
    return load.hashlib.sha256(plan.encode()).hexdigest()


def write_export(directory, name, rows, version=1, columns=None, plan=None):
    plan = plan or rows[0]['plan_id']
    doc = dict(schema_version=version, kind='mcpbench.attempt-export', plan_id=plan, plan_hash=_hash(plan),
               columns=list(columns or (EXT_COLUMNS if version == 99 else load.V1_COLUMNS)), rows=rows,
               summary={'task_success_rate': 'ignored-not-used'}, unplanned_run_ids=[])
    path = Path(directory) / name
    path.write_text(json.dumps(doc, indent=2, sort_keys=True))
    return str(path)


def ctx_for(directory, files):
    return load.load_inputs(files, PROTOCOL)


def run_cli(*argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(list(argv))
    return code, out.getvalue(), err.getvalue()


def table(results, name):
    return results[name][0]


class StatsTests(unittest.TestCase):
    def test_wilson_known_values(self):
        lo, hi = stats.wilson(8, 10)
        self.assertEqual((round(lo, 4), round(hi, 4)), (0.4902, 0.9433))
        lo, hi = stats.wilson(0, 10)
        self.assertEqual((lo, round(hi, 4)), (0.0, 0.2775))
        lo, hi = stats.wilson(5, 10)
        self.assertEqual((round(lo, 4), round(hi, 4)), (0.2366, 0.7634))
        lo, hi = stats.wilson(10, 10)
        self.assertEqual((round(lo, 4), hi), (0.7225, 1.0))
        self.assertEqual(stats.wilson(0, 0), (None, None))

    def test_mcnemar_exact_known_values(self):
        self.assertEqual(stats.mcnemar_exact(1, 5), Fraction(7, 32))     # 0.21875
        self.assertEqual(stats.mcnemar_exact(0, 6), Fraction(1, 32))     # 0.03125
        self.assertEqual(stats.mcnemar_exact(2, 8), Fraction(7, 64))     # 0.109375
        self.assertEqual(stats.mcnemar_exact(8, 2), Fraction(7, 64))
        self.assertEqual(stats.mcnemar_exact(3, 3), 1)
        self.assertEqual(stats.mcnemar_exact(0, 0), 1)

    def test_exact_money_and_percentiles(self):
        self.assertEqual(stats.nano_to_usd(1_234_567_890), '1.234567890')
        self.assertEqual(stats.nano_to_usd(-5), '-0.000000005')
        self.assertEqual(stats.nano_to_usd(Fraction(1, 2)), '0.0000000005')
        self.assertEqual(stats.nearest_rank([1, 2, 3, 4], 50), 2)
        self.assertEqual(stats.nearest_rank(list(range(1, 21)), 95), 19)
        self.assertEqual(stats.median([1, 2, 3, 4]), Fraction(5, 2))

    def test_bootstrap_seeded(self):
        diffs = [3, -1, 4, 1, -5, 9, 2, 6]
        first = stats.bootstrap_ci(diffs, 'median', 7, 500)
        self.assertEqual(first, stats.bootstrap_ci(diffs, 'median', 7, 500))
        self.assertLessEqual(first[1], first[0])
        self.assertLessEqual(first[0], first[2])


class LoadTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_v1_columns_match_export_dictionary(self):
        from eval.export.export import COLUMN_NAMES
        self.assertEqual(load.V1_COLUMNS, COLUMN_NAMES)

    def test_refuses_mixed_and_unknown_versions(self):
        a = write_export(self.dir, 'a.json', [row('plan-a', 1)])
        with mock.patch.dict(load.SCHEMAS, {2: dict(columns=load.V1_COLUMNS, strategies=('full_context',))}):
            r = row('plan-b', 1)
            r['export_schema_version'] = 2
            b = write_export(self.dir, 'b.json', [r], version=2)
            with self.assertRaisesRegex(load.AnalysisError, 'export_mixed_versions'):
                load.load_inputs([a, b], PROTOCOL)
        c = write_export(self.dir, 'c.json', [row('plan-c', 1)], version=7)
        with self.assertRaisesRegex(load.AnalysisError, 'export_schema_version'):
            load.load_inputs([c], PROTOCOL)
        d = write_export(self.dir, 'd.json', [row('plan-d', 1)], columns=load.V1_COLUMNS[:-1])
        with self.assertRaisesRegex(load.AnalysisError, 'export_columns'):
            load.load_inputs([d], PROTOCOL)
        code, _, err = run_cli('run', '--export', a, '--export', c, '--protocol', str(PROTOCOL),
                               '--out', str(Path(self.dir) / 'out'))
        self.assertEqual((code, json.loads(err)['error']), (2, 'export_schema_version'))
        self.assertFalse((Path(self.dir) / 'out').exists())

    def test_refuses_plan_hash_and_identity_problems(self):
        r = row('plan-a', 1)
        r['plan_hash'] = _hash('other')
        with self.assertRaisesRegex(load.AnalysisError, 'export_plan_hash'):
            load.load_inputs([write_export(self.dir, 'a.json', [r], plan='plan-a')], PROTOCOL)
        gap = write_export(self.dir, 'g.json', [row('plan-g', 1), row('plan-g', 3)])
        with self.assertRaisesRegex(load.AnalysisError, 'export_planned_order'):
            load.load_inputs([gap], PROTOCOL)
        ok = write_export(self.dir, 'ok.json', [row('plan-ok', 1)])
        with self.assertRaisesRegex(load.AnalysisError, 'export_duplicate_file'):
            load.load_inputs([ok, ok], PROTOCOL)
        other = row('plan-x', 1, strategy='hybrid')
        with self.assertRaisesRegex(load.AnalysisError, 'row_strategy'):
            load.load_inputs([write_export(self.dir, 'x.json', [other])], PROTOCOL)
        plan = Path(self.dir) / 'plan.json'
        plan.write_text(json.dumps({'plan_id': 'plan-ok', 'attempt_count': 1}))
        with self.assertRaisesRegex(load.AnalysisError, 'plan_hash_mismatch'):
            load.load_inputs([ok], PROTOCOL, [str(plan)])

    def test_plan_hash_reverified_from_plan_file(self):
        plan = {'plan_id': 'plan-p', 'attempt_count': 1, 'kind': 'mcpbench.run-plan'}
        digest = load.canonical_hash(plan)
        from contracts.validate import canonical_hash
        self.assertEqual(digest, canonical_hash(plan))
        r = row('plan-p', 1)
        r['plan_hash'] = digest
        path = Path(self.dir) / 'p.json'
        doc = dict(schema_version=1, kind='mcpbench.attempt-export', plan_id='plan-p', plan_hash=digest,
                   columns=list(load.V1_COLUMNS), rows=[r], summary={}, unplanned_run_ids=[])
        path.write_text(json.dumps(doc))
        plan_path = Path(self.dir) / 'plan.json'
        plan_path.write_text(json.dumps(plan))
        ctx = load.load_inputs([str(path)], PROTOCOL, [str(plan_path)])
        self.assertTrue(ctx['files'][0]['plan_verified'])

    def test_refuses_tampered_protocol_and_float_cost(self):
        bad = Path(self.dir) / 'protocol.json'
        bad.write_bytes(PROTOCOL.read_bytes().replace(b'"primary": 5', b'"primary": 3'))
        ok = write_export(self.dir, 'a.json', [row('plan-a', 1)])
        with self.assertRaisesRegex(load.AnalysisError, 'protocol_hash'):
            load.load_inputs([ok], bad)
        r = row('plan-f', 1)
        r['cost_nano_usd'] = 1.5
        with self.assertRaisesRegex(load.AnalysisError, 'row_integer'):
            load.load_inputs([write_export(self.dir, 'f.json', [r])], PROTOCOL)


class TableTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def mixed(self):
        kinds = ['success'] * 5 + ['failed', 'timeout', 'overflow', 'missing', 'invalid']
        return [row('plan-m', i + 1, kind=k) for i, k in enumerate(kinds)]

    def test_denominators_with_missing_failed_and_overflow(self):
        ctx = load.load_inputs([write_export(self.dir, 'm.json', self.mixed())], PROTOCOL)
        results = analyze(ctx, resamples=200)
        (s,) = table(results, 'success')
        self.assertEqual((s['strategy'], s['catalog_size'], s['k']), ('full_context', 'unavailable', 'not_applicable'))
        self.assertEqual((s['planned'], s['missing'], s['comparison_invalid'], s['comparison_valid']), (10, 1, 2, 8))
        self.assertEqual((s['successes'], s['valid_failures'], s['valid_context_overflow'], s['valid_timeouts']),
                         (5, 3, 1, 1))
        self.assertEqual((s['denominator_planned'], s['success_rate_planned']), (10, '0.500000'))
        self.assertEqual((s['denominator_comparison_valid'], s['success_rate_comparison_valid']), (8, '0.625000'))
        self.assertEqual(s['wilson95_low_planned'], stats.fmt_float(stats.wilson(5, 10)[0]))
        (m,) = table(results, 'missing')
        self.assertEqual((m['record_status'], m['reason'], m['attempts'], m['planned']),
                         ('missing', 'attempt_missing', 1, 10))
        reliability = {(r['failure_code']): r['attempts'] for r in table(results, 'reliability')}
        self.assertEqual(reliability['context_overflow'], 1)
        self.assertEqual(reliability['attempt_missing'], 1)
        self.assertEqual(reliability['no_failure_recorded'], 6)

    def test_comparison_valid_exclusion(self):
        ctx = load.load_inputs([write_export(self.dir, 'm.json', self.mixed())], PROTOCOL)
        results = analyze(ctx, resamples=200)
        validity = {r['reason']: r['attempts'] for r in table(results, 'validity')}
        self.assertEqual(validity, {None: 8, 'attempt_missing': 1, 'settlement_unverified': 1})
        task = next(r for r in table(results, 'latency') if r['component'] == 'task_wall_ms')
        self.assertEqual((task['rows'], task['n'], task['unit']), (8, 8, 'ms'))
        tokens = next(r for r in table(results, 'tokens') if r['metric'] == 'prompt_tokens')
        self.assertEqual((tokens['rows'], tokens['total'], tokens['completeness']), (8, 800, '1.000000'))
        cost = {r['scope']: r for r in table(results, 'cost')}
        self.assertIsNone(cost['all_planned']['cost_total_nano_usd'])  # missing attempt is never free
        self.assertEqual(cost['all_planned']['known_cost_nano_usd'], 9000)
        self.assertEqual(cost['comparison_valid']['cost_total_nano_usd'], 8000)

    def test_integer_cost_summing(self):
        big = 2 ** 53 + 1  # not representable as a float
        rows = [row('plan-c', 1, cost=big), row('plan-c', 2, cost=1), row('plan-c', 3, cost=333_333_333)]
        ctx = load.load_inputs([write_export(self.dir, 'c.json', rows)], PROTOCOL)
        cost = {r['scope']: r for r in table(analyze(ctx, resamples=200), 'cost')}['all_planned']
        self.assertEqual(cost['cost_total_nano_usd'], big + 1 + 333_333_333)
        self.assertNotEqual(float(big) + 1.0 + 333_333_333.0, big + 1 + 333_333_333)
        self.assertEqual(cost['cost_total_usd'], '9007199.588074327')
        self.assertEqual(cost['energy_cost'], 'unavailable')
        unavailable = {r['metric']: r['status'] for r in table(analyze(ctx, resamples=200), 'unavailable')}
        self.assertEqual(unavailable['energy'], 'unavailable')
        self.assertEqual(unavailable['required_tool_recall'], 'unavailable')

    def test_paired_comparisons_and_no_winner(self):
        rows_by = {}

        def add(strategy, k, task, rep, success, wall, cost, valid=True):
            plan = f'plan-{strategy.replace("_", "-")}-{k or 0}'
            lst = rows_by.setdefault(plan, [])
            r = row(plan, len(lst) + 1, kind='success' if success else 'failed', strategy=strategy, task=task,
                    cost=cost, wall=wall, ext=dict(catalog_size=100, k=k, repetition_index=rep,
                                                   required_tools_total=3, required_tools_exposed=3 if k else 3))
            if not valid:
                r.update(comparison_valid=False, comparison_invalid_reason='settlement_unverified')
            lst.append(r)

        # 6 pairs: A=full_context succeeds on all 6, B=hybrid(k=5) succeeds on 1 -> b=5, c=0.
        for rep in range(1, 7):
            add('full_context', None, 'draft-invoice', rep, True, 100.0 + rep, 1000)
            add('hybrid', 5, 'draft-invoice', rep, rep == 1, 90.0 + rep, 400)
        add('full_context', None, 'draft-invoice', 7, True, 100.0, 1000)
        add('hybrid', 5, 'draft-invoice', 7, True, 90.0, 400, valid=False)  # excluded from pairing
        add('hybrid', 3, 'draft-invoice', 1, True, 90.0, 401)
        with mock.patch.dict(load.SCHEMAS, EXT):
            files = [write_export(self.dir, f'{p}.json', rs, version=99) for p, rs in sorted(rows_by.items())]
            ctx = load.load_inputs(files, PROTOCOL)
        self.assertEqual(ctx['pairing_basis'], 'export_repetition_index')
        results = analyze(ctx, resamples=500)
        cells = {(r['strategy_a'], r['strategy_b'], r['k_b']): r for r in table(results, 'paired_success')}
        self.assertEqual(set(cells), {('full_context', 'hybrid', 5), ('full_context', 'hybrid', 3)})
        s = cells[('full_context', 'hybrid', 5)]
        self.assertEqual((s['n_pairs'], s['only_a_success'], s['only_b_success'], s['unpaired_or_invalid_b']),
                         (6, 5, 0, 1))
        self.assertEqual(s['mcnemar_exact_p'], '0.062500')
        self.assertEqual(s['success_diff_a_minus_b'], '0.833333')
        cost = next(r for r in table(results, 'paired_cost') if r['k_b'] == 5)
        self.assertEqual((cost['median_diff_nano_usd'], cost['median_diff_usd']), ('600', '0.000000600'))
        self.assertEqual(cost['label'], 'ci_excludes_0_not_a_winner_claim')
        lat = next(r for r in table(results, 'paired_latency') if r['k_b'] == 3 and r['metric'] == 'task_wall_ms')
        self.assertEqual(lat['n_pairs_metric'], 1)
        coverage = table(results, 'coverage')
        self.assertTrue(all(r['status'] == 'available' and r['recall'] == '1.000000' for r in coverage))
        files_out = render(ctx, results, resamples=500)
        for name, text in files_out.items():
            if name.endswith('.json'):
                self.assertIn('No winner claim', text)
            self.assertNotIn('winner":', text.replace('no_winner_claim', ''))

    def test_inconclusive_label_when_ci_includes_zero(self):
        rows_by = {'a': [], 'b': []}
        for rep in range(1, 5):
            for strategy, key in (('semantic_top_k', 'a'), ('hybrid', 'b')):
                lst = rows_by[key]
                lst.append(row(f'plan-{key}', len(lst) + 1, strategy=strategy, wall=100.0 + (rep % 2) * 10,
                               ext=dict(catalog_size=10, k=5, repetition_index=rep, required_tools_total=None,
                                        required_tools_exposed=None)))
        with mock.patch.dict(load.SCHEMAS, EXT):
            files = [write_export(self.dir, f'{k}.json', v, version=99) for k, v in rows_by.items()]
            results = analyze(load.load_inputs(files, PROTOCOL), resamples=300)
        (s,) = table(results, 'paired_success')
        self.assertEqual((s['label'], s['mcnemar_exact_p']), ('inconclusive_ci_includes_0', '1.000000'))


class DeterminismTests(unittest.TestCase):
    def test_rerun_is_byte_identical_and_never_overwrites(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = write_export(tmp, 'a.json', [row('plan-a', 1), row('plan-a', 2, kind='failed')])
            b = write_export(tmp, 'b.json', [row('plan-b', 1, task='read-project', kind='timeout'),
                                             row('plan-b', 2, task='read-project')])
            out1, out2 = Path(tmp) / 'o1', Path(tmp) / 'o2'
            common = ('--protocol', str(PROTOCOL), '--seed', '11', '--resamples', '300')
            self.assertEqual(run_cli('run', '--export', a, '--export', b, '--out', str(out1), *common)[0], 0)
            self.assertEqual(run_cli('run', '--export', b, '--export', a, '--out', str(out2), *common)[0], 0)
            names = sorted(p.name for p in out1.iterdir())
            self.assertEqual(names, sorted(p.name for p in out2.iterdir()))
            for name in names:
                self.assertEqual((out1 / name).read_bytes(), (out2 / name).read_bytes(), name)
            manifest = json.loads((out1 / 'manifest.json').read_text())
            self.assertEqual((manifest['seed'], manifest['bootstrap_resamples']), (11, 300))
            self.assertEqual(manifest['row_counts']['input_rows'], 4)
            self.assertEqual(sorted(f['sha256'] for f in manifest['inputs']),
                             sorted(load.sha256_file(p) for p in (a, b)))
            self.assertEqual(manifest['protocol']['sha256'], load.PROTOCOL_SHA256['mcpbench-retrieval-v1'])
            before = (out1 / 'manifest.json').read_bytes()
            code, _, err = run_cli('run', '--export', a, '--out', str(out1), *common)
            self.assertEqual((code, json.loads(err)['error']), (2, 'output_exists'))
            self.assertEqual((out1 / 'manifest.json').read_bytes(), before)


if __name__ == '__main__':
    unittest.main()
