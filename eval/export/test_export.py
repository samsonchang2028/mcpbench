"""Deterministic T045 export tests over synthetic, fictional artifacts in temp dirs.

No network, Docker, database or model call. Artifacts are built from the frozen
contract examples, rebound to new fictional identities and re-hashed.
"""
from contextlib import redirect_stdout
from copy import deepcopy
import csv
import io
import json
import os
from pathlib import Path
import tempfile
import unittest

from contracts.validate import canonical_bytes, canonical_hash, load_file, validate
from eval.export import export as ex
from eval.export.__main__ import main as cli_main
from eval.export.plan import PlanError, check_plan_against_ledger, validate_plan, frozen_config_hash
from eval.runner.artifacts import Artifacts

ROOT = Path(__file__).resolve().parents[2]
BUNDLE = load_file(ROOT / 'contracts/hosted/v1/bundle.example.json')
EVALUATION = load_file(ROOT / 'contracts/v1/evaluation-result.example.json')
FAKE_KEY = 'sk-or-v1-' + 'f' * 48  # fictional key-shaped marker, never real
PROMPT_MARKER = 'Create a draft invoice for customer CUST-001'
ANSWER_MARKER = 'Created draft INV-EXAMPLE-001.'


def _replace(value, mapping):
    if isinstance(value, dict):
        return {k: _replace(v, mapping) for k, v in value.items()}
    if isinstance(value, list):
        return [_replace(v, mapping) for v in value]
    return mapping.get(value, value) if isinstance(value, str) else value


def rebind(run_id, attempt_id):
    """Fictional bundle for a new identity, with every binding hash recomputed."""
    b = _replace(deepcopy(BUNDLE), {'run-example-001': run_id, 'attempt-example-001': attempt_id,
                                    'grant-offline-001': 'grant-' + attempt_id,
                                    'request-001': 'request-' + attempt_id,
                                    'fictional-generation-001': 'generation-' + attempt_id})
    admission_hash = canonical_hash(b['admission'])
    for value in ([b['launch'], b['request'], b['result']] + b['calls'] + b['trace']['records']
                  + b['ledger_reserved']['grants'][-1:] + b['ledger_after']['grants'][-1:]):
        value['admission_hash'] = admission_hash
    b['ledger_after']['previous_hash'] = canonical_hash(b['ledger_reserved'])
    for key in ('config', 'request', 'admission'):
        b['invocation'][key] = deepcopy(b[key])
    b['invocation']['reserved_grant'] = deepcopy(b['ledger_reserved']['grants'][-1])
    b['invocation']['reserved_ledger_hash'] = canonical_hash(b['ledger_reserved'])
    b['launch']['invocation_hash'] = canonical_hash(b['invocation'])
    mount = next(m for m in b['launch']['mounts'] if m['target'] == '/run/mcpbench/request.json')
    mount['size_bytes'] = len(canonical_bytes(b['invocation']))
    validate('HostedBundle', b)
    return b


def evaluation(run_id, attempt_id, kind='success'):
    e = deepcopy(EVALUATION)
    e.update(run_id=run_id, attempt_id=attempt_id)
    e['metrics'].update(prompt_tokens=100, output_tokens=10, known_prompt_tokens=100, known_output_tokens=10,
                        missing_token_components=0, cost_usd=2.2e-07,
                        cost_basis='host-verified provider nanoUSD (presentation projection)')
    if kind == 'db_failed':
        e.update(db_oracle_pass=False, task_success=False, overall_status='failed',
                 verifier_settlement_pass=None, replay_pass=None,
                 null_reasons={'verifier_settlement_pass': 'original_failed', 'replay_pass': 'original_failed'},
                 failures=[dict(stage='grading', code='state_incorrect', call_id=None, reason='Synthetic wrong total.',
                                attribution='observed', disposition='terminal')],
                 verification_assertions=[dict(name='unchanged-state', **{'pass': True}, reason='Synthetic.')])
        e['original_assertions'][0]['pass'] = False
        e['metrics']['verifier_calls'] = 0
    elif kind == 'unverified':  # what join_evaluation yields without host proof
        e.update(comparison_valid=False, overall_status='failed')
        e['metrics']['cost_basis'] = 'agent-reported unverified nanoUSD (presentation projection)'
    elif kind == 'incomplete':
        e.update(artifact_complete=False, comparison_valid=False, overall_status='failed',
                 failures=[dict(stage='operations', code='artifact_incomplete', call_id=None,
                                reason='Synthetic missing hosted trace; ' + FAKE_KEY,
                                attribution='observed', disposition='terminal')])
        e['metrics'].update(prompt_tokens=None, output_tokens=None, known_prompt_tokens=0, known_output_tokens=0,
                            missing_token_components=2, cost_usd=None, cost_basis=None)
    validate('EvaluationResult', e)
    return e


DETAILS = {'schema_version': 1, 'selections': [], 'failures': [],
           'execution': {'model_calls': 0, 'tool_calls': 1, 'retries': 0, 'inference_ms': None,
                         'tool_client_ms': 18, 'mcp_ms': 12, 'db_ms': None, 'retrieval_ms': None,
                         'availability': {'inference_ms': 'not_instrumented', 'tool_client_ms': 'measured',
                                          'mcp_ms': 'measured', 'db_ms': 'not_instrumented',
                                          'retrieval_ms': 'not_instrumented'}}}


def main(argv):
    with redirect_stdout(io.StringIO()):
        return cli_main(argv)


class ExportTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(self.temporary.name)
        self.root = self.base / 'runs'
        self.root.mkdir(mode=0o700)
        self.ids = [(f'run-t045-{i:03d}', f'attempt-t045-{i:03d}') for i in range(1, 6)]
        self.plan = dict(
            kind='mcpbench.run-plan', schema_version=1, plan_id='t045-dev-fictional', frozen_at='2026-11-16T00:00:00Z',
            purpose='development', held_out=False, strategy='full_context', task_id='draft-invoice-001',
            model_id='openai/gpt-oss-20b', provider_slug=BUNDLE['config']['provider_slug'],
            hosted_config_hash=frozen_config_hash(BUNDLE['config']), tranche_id='mcpbench-hosted-initial-10usd',
            remaining_tranche_nano_usd=9_000_000_000, spend_upper_bound_nano_usd=1_000_000_000,
            per_attempt_grant_upper_bound_nano_usd=100_000_000, attempt_count=5,
            attempts=[dict(order_index=i + 1, run_id=r, attempt_id=a) for i, (r, a) in enumerate(self.ids)])
        self.plan_hash = validate_plan(self.plan)

    def attempt(self, index, kind='success', settled=True, bundle=True, complete=True, private=False):
        run_id, attempt_id = self.ids[index]
        (self.root / run_id).mkdir(mode=0o700)
        (self.root / run_id / 'evaluator').mkdir(mode=0o700)
        host, files = Artifacts(self.root / run_id), Artifacts(self.root / run_id / 'evaluator')
        files.write('evidence/evaluation.json', evaluation(run_id, attempt_id, kind),
                    contract='EvaluationResult', private=private)
        if bundle:
            b = rebind(run_id, attempt_id)
            files.write('evidence/hosted-bundle.json', b, contract='HostedBundle')
            proposed = canonical_hash(b['ledger_after'])
            files.write('evidence/hosted-settled.json', dict(
                schema_version=1, ledger_hash=proposed if settled else 'a' * 64,
                proposed_ledger_hash=proposed, settlement_verified=settled))
        files.write('evidence/metrics-details.json', DETAILS)
        host.write('evidence/host-metrics.json', {'schema_version': 1, 'lifecycle_latency_ms': 1500.25})
        if complete:
            host.write('journal/complete.json', {'schema_version': 1}, private=True)
        else:
            host.write('journal/hosted-incomplete.json', {'schema_version': 1, 'reason': 'hosted_evidence_incomplete'},
                       private=True)

    def rows(self):
        return {r['attempt_id']: r for r in ex.build_rows(self.plan, self.plan_hash, self.root)}

    def build_cohort(self):
        self.attempt(0)
        self.attempt(1, 'db_failed')
        self.attempt(2, 'unverified', settled=False)
        # index 3 is planned but never produced artifacts
        self.attempt(4, 'incomplete', bundle=False, complete=False, private=True)
        return self.rows()

    def test_success_row(self):
        self.attempt(0)
        row = self.rows()['attempt-t045-001']
        self.assertEqual(row['record_status'], 'complete')
        self.assertIs(row['task_success'], True)
        self.assertIs(row['db_oracle_pass'], True)
        self.assertIs(row['comparison_valid'], True)
        self.assertIsNone(row['comparison_invalid_reason'])
        self.assertIs(row['settlement_verified'], True)
        self.assertIs(row['routing_verified'], True)
        self.assertIs(row['plan_config_match'], True)
        self.assertEqual((row['cost_nano_usd'], row['cost_usd'], row['cost_basis']),
                         (220, '0.000000220', 'host_verified'))
        self.assertEqual((row['prompt_tokens'], row['completion_tokens'], row['tokens_complete']), (100, 10, True))
        self.assertEqual((row['task_wall_ms'], row['lifecycle_wall_ms'], row['tool_client_ms']), (1250, 1500.25, 18))
        self.assertEqual((row['model_calls'], row['retries'], row['tool_calls']), (1, 0, 1))
        self.assertEqual(row['null_reasons']['db_ms'], 'not_instrumented')
        self.assertEqual(row['null_reasons']['failure_code'], 'no_failure_recorded')
        self.assertEqual(row['planned_order_index'], 1)

    def test_late_settlement_proof_verifies_held_attempt(self):
        # BUG-063: evaluation no longer bakes settlement; the export enforces it.
        self.attempt(0, settled=False)
        row = self.rows()['attempt-t045-001']
        self.assertEqual((row['settlement_verified'], row['comparison_valid'], row['comparison_invalid_reason']),
                         (False, False, 'settlement_unverified'))
        run_id, _ = self.ids[0]
        files = Artifacts(self.root / run_id / 'evaluator')
        grant = files.load('evidence/hosted-bundle.json', 'HostedBundle')['ledger_after']['grants'][-1]
        late = dict(schema_version=1, kind='mcpbench.hosted-late-settlement', grant_id=grant['grant_id'],
                    ledger_hash='b' * 64, proposed_grant_hash=canonical_hash(grant), proof_sha256='c' * 64,
                    settlement_verified=True)
        files.write('evidence/hosted-settled-late.json', dict(late, proposed_grant_hash='d' * 64))
        self.assertIs(self.rows()['attempt-t045-001']['settlement_verified'], False)
        (self.root / run_id / 'evaluator/evidence/hosted-settled-late.json').unlink()
        files.write('evidence/hosted-settled-late.json', late)
        row = self.rows()['attempt-t045-001']
        self.assertEqual((row['settlement_verified'], row['comparison_valid'], row['cost_basis']),
                         (True, True, 'host_verified'))

    def test_failed_db_outcome_is_retained(self):
        self.attempt(1, 'db_failed')
        row = self.rows()['attempt-t045-002']
        self.assertIs(row['db_oracle_pass'], False)
        self.assertIs(row['task_success'], False)
        self.assertEqual((row['overall_status'], row['failure_stage'], row['failure_code']),
                         ('failed', 'grading', 'state_incorrect'))
        self.assertIs(row['comparison_valid'], True)  # a valid failed attempt still counts

    def test_unverified_settlement_invalidates_comparison(self):
        self.attempt(2, 'unverified', settled=False)
        row = self.rows()['attempt-t045-003']
        self.assertIs(row['task_success'], True)
        self.assertIs(row['settlement_verified'], False)
        self.assertIs(row['comparison_valid'], False)
        self.assertEqual(row['comparison_invalid_reason'], 'settlement_unverified')
        self.assertEqual(row['cost_basis'], 'agent_reported_unverified')

    def test_missing_settlement_ack_is_null_not_false(self):
        self.attempt(0)
        os.unlink(self.root / self.ids[0][0] / 'evaluator/evidence/hosted-settled.json')
        row = self.rows()['attempt-t045-001']
        self.assertIsNone(row['settlement_verified'])
        self.assertEqual(row['null_reasons']['settlement_verified'], 'settlement_ack_missing')
        self.assertEqual(row['comparison_invalid_reason'], 'settlement_ack_missing')

    def test_missing_attempt_becomes_row(self):
        rows = self.rows()
        self.assertEqual(len(rows), 5)
        row = rows['attempt-t045-004']
        self.assertEqual((row['record_status'], row['failure_code'], row['failure_stage']),
                         ('missing', 'attempt_missing', 'export'))
        self.assertIs(row['comparison_valid'], False)
        self.assertIsNone(row['task_success'])
        self.assertIsNone(row['cost_nano_usd'])
        self.assertEqual(row['null_reasons']['task_success'], 'attempt_missing')
        self.assertEqual(set(row['null_reasons']), {k for k, v in row.items() if v is None})

    def test_incomplete_trace(self):
        self.attempt(4, 'incomplete', bundle=False, complete=False)
        row = self.rows()['attempt-t045-005']
        self.assertEqual(row['record_status'], 'incomplete')
        self.assertIs(row['artifact_complete'], False)
        self.assertEqual(row['comparison_invalid_reason'], 'hosted_bundle_missing')
        self.assertEqual(row['failure_code'], 'artifact_incomplete')
        self.assertIsNone(row['prompt_tokens'])
        self.assertIs(row['tokens_complete'], False)
        self.assertEqual(row['null_reasons']['prompt_tokens'], 'hosted_bundle_missing')
        self.assertEqual(row['null_reasons']['trace_complete'], 'hosted_bundle_missing')

    def test_identity_mismatch_and_unreadable_are_rows(self):
        self.attempt(0)
        run_id = self.ids[1][0]
        (self.root / run_id).mkdir(mode=0o755)  # permissive: not a trusted artifact root
        swapped = deepcopy(self.plan)
        swapped['attempts'][0]['attempt_id'] = 'attempt-other'
        rows = ex.build_rows(swapped, validate_plan(swapped), self.root)
        self.assertEqual((rows[0]['record_status'], rows[0]['failure_code']), ('unreadable', 'identity_mismatch'))
        self.assertEqual((rows[1]['record_status'], rows[1]['failure_code']), ('unreadable', 'artifact_unreadable'))

    def test_allowlist_and_no_secret_leakage(self):
        self.build_cohort()
        out = self.base / 'out'
        self.assertEqual(main(['export', '--plan', self.write_plan(), '--artifacts', str(self.root),
                               '--out', str(out)]), 0)
        texts = [(out / name).read_text() for name in (ex.CSV_NAME, ex.JSON_NAME)]
        for text in texts:
            for marker in (FAKE_KEY, 'sk-or-', PROMPT_MARKER, ANSWER_MARKER, 'Synthetic', '"reason"',
                           'fictional-generation', 'request-attempt', 'key_ref', 'fictional-key-reference'):
                self.assertNotIn(marker, text)
        header = next(csv.reader(io.StringIO(texts[0])))
        self.assertEqual(tuple(header), ex.COLUMN_NAMES)
        document = json.loads(texts[1])
        self.assertTrue(all(tuple(r) == ex.COLUMN_NAMES or set(r) == set(ex.COLUMN_NAMES) for r in document['rows']))
        # Allowlist enforcement on the row itself.
        row = document['rows'][0]
        for bad in ({**row, 'prompt': 'x'}, {**row, 'failure_code': 'free text reason'},
                    {**row, 'cost_nano_usd': 2.2}, {**row, 'run_id': FAKE_KEY}):
            with self.assertRaises(ex.ExportError):
                ex.sanitize(bad)
        # Exports are immutable: a second run refuses to overwrite.
        self.assertEqual(main(['export', '--plan', self.write_plan(), '--artifacts', str(self.root),
                               '--out', str(out)]), 2)

    def write_plan(self):
        path = self.base / 'plan.json'
        if not path.exists():
            path.write_text(json.dumps(self.plan))
        return str(path)

    def test_aggregates_reconcile_to_rows(self):
        self.build_cohort()
        out = self.base / 'out'
        self.assertEqual(main(['export', '--plan', self.write_plan(), '--artifacts', str(self.root),
                               '--out', str(out)]), 0)
        document = json.loads((out / ex.JSON_NAME).read_text())
        summary = document['summary']
        csv_rows = list(csv.DictReader(io.StringIO((out / ex.CSV_NAME).read_text())))
        self.assertEqual(len(csv_rows), len(document['rows']), summary['planned_attempts'])
        self.assertEqual(summary['rows'], 5)
        self.assertEqual(summary['record_status'],
                         {'complete': 3, 'incomplete': 1, 'quarantined': 0, 'missing': 1, 'unreadable': 0})
        for status, n in summary['record_status'].items():
            self.assertEqual(sum(r['record_status'] == status for r in csv_rows), n)
        attempted = [r for r in csv_rows if r['agent_status'] not in ('', 'not_started')]
        self.assertEqual(summary['attempted'], len(attempted), 4)
        self.assertEqual(summary['task_successes'], sum(r['task_success'] == 'true' for r in attempted))
        self.assertEqual(summary['task_successes'], 3)
        self.assertEqual(summary['comparison_valid'], sum(r['comparison_valid'] == 'true' for r in csv_rows))
        self.assertEqual(summary['comparison_valid'], 2)
        self.assertEqual(summary['comparison_valid_successes'], 1)
        known = sum(int(r['known_cost_nano_usd']) for r in csv_rows if r['known_cost_nano_usd'])
        self.assertEqual(summary['known_cost_nano_usd'], known, 660)
        self.assertEqual(summary['known_cost_usd'], '0.000000660')
        self.assertIsNone(summary['cost_nano_usd'])  # missing attempts are never assumed free
        self.assertTrue(summary['known_cost_within_bound'])
        self.assertEqual(summary['retries'], sum(int(r['retries'] or 0) for r in csv_rows))
        self.assertEqual(document['plan_hash'], self.plan_hash)
        self.assertEqual([int(r['planned_order_index']) for r in csv_rows], [1, 2, 3, 4, 5])
        # Recomputing from the JSON rows gives the same summary.
        self.assertEqual(ex.aggregate(document['rows'], self.plan), summary)

    def test_schema_file_matches_columns(self):
        schema = json.loads((Path(ex.__file__).parent / 'export-schema.v1.json').read_text())
        self.assertEqual(schema, json.loads(json.dumps(ex.export_schema())))
        readme = (Path(ex.__file__).parent / 'README.md').read_text()
        for name in ex.COLUMN_NAMES:
            self.assertIn('`' + name + '`', readme)


class PlanTests(unittest.TestCase):
    def setUp(self):
        self.plan = json.loads((Path(ex.__file__).parent / 'run-plan.example.json').read_text())

    def test_example_plan_is_valid(self):
        self.assertRegex(validate_plan(self.plan), r'^[0-9a-f]{64}$')

    def rejected(self, code, **changes):
        plan = deepcopy(self.plan)
        plan.update(changes)
        with self.assertRaisesRegex(PlanError, code):
            validate_plan(plan)

    def test_spend_bound_within_remaining_tranche(self):
        self.rejected('plan_spend_bound_exceeds_remaining', spend_upper_bound_nano_usd=self.plan['remaining_tranche_nano_usd'] + 1)
        self.rejected('plan_remaining_tranche', remaining_tranche_nano_usd=10_000_000_001)
        self.rejected('plan_money_integer', spend_upper_bound_nano_usd=1.5)
        self.rejected('plan_per_attempt_bound', per_attempt_grant_upper_bound_nano_usd=self.plan['spend_upper_bound_nano_usd'])

    def test_closed_frozen_shape(self):
        self.rejected('plan_fields', extra=True)
        self.rejected('plan_purpose', held_out=True)
        self.rejected('plan_strategy', strategy='semantic_top_k')
        self.rejected('plan_attempt_list', attempt_count=self.plan['attempt_count'] + 1)
        swapped = deepcopy(self.plan['attempts'])
        swapped[0]['order_index'], swapped[1]['order_index'] = 2, 1
        self.rejected('plan_attempt_order', attempts=swapped)
        dup = deepcopy(self.plan['attempts'])
        dup[1]['run_id'] = dup[0]['run_id']
        self.rejected('plan_attempt_duplicate', attempts=dup)

    def test_ledger_remaining_counts_outstanding(self):
        ledger = deepcopy(BUNDLE['ledger_reserved'])  # one reserved grant outstanding
        held = ledger['grants'][-1]['outstanding_nano_usd']
        plan = deepcopy(self.plan)
        plan['remaining_tranche_nano_usd'] = plan['spend_upper_bound_nano_usd'] = 10_000_000_000 - held
        plan['per_attempt_grant_upper_bound_nano_usd'] = plan['spend_upper_bound_nano_usd'] // plan['attempt_count']
        validate_plan(plan)
        self.assertEqual(check_plan_against_ledger(plan, ledger), 10_000_000_000 - held)
        plan['spend_upper_bound_nano_usd'] = plan['remaining_tranche_nano_usd'] = 10_000_000_000 - held + 1
        with self.assertRaisesRegex(PlanError, 'exceeds_ledger_remaining'):
            check_plan_against_ledger(plan, ledger)


class MoneyTests(unittest.TestCase):
    def test_nano_to_usd_is_exact_integer_formatting(self):
        self.assertEqual(ex.nano_to_usd(0), '0.000000000')
        self.assertEqual(ex.nano_to_usd(10_000_000_000), '10.000000000')
        self.assertEqual(ex.nano_to_usd(1_234_567_891), '1.234567891')
        for bad in (1.0, -1, True):
            with self.assertRaises(ex.ExportError):
                ex.nano_to_usd(bad)


if __name__ == '__main__':
    unittest.main()


class FrozenConfigHashTest(unittest.TestCase):
    def test_evidence_hashes_do_not_change_frozen_hash(self):
        config = deepcopy(BUNDLE['config'])
        base = frozen_config_hash(config)
        for field in ('endpoint_evidence_hash', 'privacy_evidence_hash', 'compatibility_evidence_hash'):
            config[field] = 'f' * 64
        self.assertEqual(frozen_config_hash(config), base)
        config['temperature'] = 1
        with self.assertRaises(Exception):
            frozen_config_hash(config)
        config = deepcopy(BUNDLE['config']); config['provider_slug'] = 'other-provider/x'
        self.assertNotEqual(frozen_config_hash(config), base)
