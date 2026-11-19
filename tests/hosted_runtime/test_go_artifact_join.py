"""Consume actual Go fake-transport output unchanged; never provider proof."""
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import os
from pathlib import Path
import tempfile
import unittest

from contracts.validate import canonical_bytes, canonical_hash, load_file, validate
from eval.runner.artifacts import Artifacts
from eval.runner.hosted import collect_hosted_bundle, hosted_metrics, join_evaluation, read_jsonl
from launcher.hosted_ledger import HostedLedger, LedgerError


@unittest.skipUnless(os.environ.get('MCPBENCH_T043_GO_SAMPLE'), 'explicit actual Go sample directory required')
class GoArtifactJoinIndependent(unittest.TestCase):
    sample_env = 'MCPBENCH_T043_GO_SAMPLE'
    expected_calls, expected_cost, expected_eligible = 4, 880, True
    expected_unknown = False

    def setUp(self):
        self.root = Path(os.environ[self.sample_env])
        self.original = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                         for p in self.root.iterdir() if p.is_file()}
        self.files = Artifacts(self.root)
        self.invocation = load_file(self.root/'invocation.json')
        fixture = load_file('contracts/hosted/v1/bundle.example.json')
        self.before = fixture['ledger_before']
        self.reserved = deepcopy(fixture['ledger_reserved'])
        self.reserved['grants'][-1] = deepcopy(self.invocation['reserved_grant'])
        # Reconstruct trusted test-side metadata exactly as the Go sample helper
        # did. Recorded invocation/calls/events/results are never repaired.
        self.assertEqual(canonical_hash(self.reserved), self.invocation['reserved_ledger_hash'])
        self.assertEqual(canonical_hash(self.before), self.invocation['admission']['ledger_hash'])
        self.launch = deepcopy(fixture['launch'])
        self.launch.update({key: self.invocation['request'][key] for key in
                            ('run_id','attempt_id','config_hash','admission_hash','grant_id')})
        self.launch['invocation_hash'] = canonical_hash(self.invocation)
        next(m for m in self.launch['mounts'] if m['target']=='/run/mcpbench/request.json')['size_bytes'] = len(canonical_bytes(self.invocation))
        self.streams = {'agent': read_jsonl(self.files, 'events.jsonl', 'Event')}

    def tearDown(self):
        self.assertEqual({p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                          for p in self.root.iterdir() if p.is_file()}, self.original)

    def collect(self):
        return collect_hosted_bundle(self.files, invocation=self.invocation,
                    launch=self.launch, ledger_before=self.before,
                    ledger_reserved=self.reserved, core_streams=self.streams)

    def test_actual_go_artifacts_collect_and_exact_metrics(self):
        bundle = self.collect()
        self.assertEqual(bundle['result']['agent_result'], load_file(self.root/'result.json'))
        metrics = hosted_metrics(bundle)
        self.assertEqual(metrics['model_calls'], self.expected_calls)
        self.assertEqual(metrics['cost_nano_usd'], self.expected_cost)
        self.assertEqual(metrics['prompt_tokens'], None if self.expected_unknown else self.expected_calls * 100)
        self.assertEqual(metrics['completion_tokens'], None if self.expected_unknown else self.expected_calls * 10)
        self.assertEqual(metrics['total_tokens'], None if self.expected_unknown else self.expected_calls * 110)
        self.assertEqual(metrics['retries'], 0)
        self.assertEqual(bundle['result']['comparison_valid'], self.expected_eligible)
        self.assertEqual(bundle['result']['agent_result']['counts']['model_calls'], self.expected_calls)
        grant = bundle['ledger_after']['grants'][-1]
        self.assertEqual(grant['outstanding_nano_usd'], grant['granted_nano_usd'] if self.expected_unknown else 0)
        self.assertFalse(any(e['event_type'].startswith('model.') for e in self.streams['agent']))

    def test_actual_go_eligibility_is_only_evaluator_conjunct(self):
        bundle = self.collect()
        for db_pass in (True, False):
            with self.subTest(db_pass=db_pass):
                evaluation = load_file('contracts/v1/evaluation-result.example.json')
                evaluation.update(db_oracle_pass=db_pass, answer_pass=db_pass,
                                  task_success=db_pass, overall_status='passed' if db_pass else 'failed')
                original = deepcopy(evaluation)
                result, metrics = join_evaluation(evaluation, bundle, self.streams)
                self.assertEqual(evaluation, original)
                self.assertEqual(result['comparison_valid'], self.expected_eligible)
                self.assertEqual(result['db_oracle_pass'], db_pass)
                self.assertEqual(result['task_success'], db_pass)
                self.assertEqual(metrics['cost_nano_usd'], self.expected_cost)
                evaluation['comparison_valid'] = False
                result, _ = join_evaluation(evaluation, bundle, self.streams)
                self.assertFalse(result['comparison_valid'])

    def test_actual_go_accounting_settles_durably_with_correct_hold(self):
        bundle = self.collect()
        key_ref = self.invocation['admission']['key_ref']
        with tempfile.TemporaryDirectory(prefix='mcpbench-go-join-ledger-') as temporary:
            root = Path(temporary) / 'ledger'
            with HostedLedger.create(root, key_ref=key_ref) as ledger:
                before, reserved, _ = ledger.reserve(self.invocation['config'], self.invocation['admission'])
                self.assertEqual(before, self.before)
                self.assertEqual(reserved, self.reserved)
                after = ledger.settle(bundle)
            with HostedLedger.open(root, key_ref=key_ref) as ledger:
                self.assertEqual(ledger.snapshot(), after)
                grant = after['grants'][-1]
                self.assertEqual(grant['settled_nano_usd'], 0 if self.expected_unknown else self.expected_cost)
                self.assertEqual(grant['state'], 'unknown' if self.expected_unknown else 'settled')
                self.assertEqual(grant['outstanding_nano_usd'], grant['granted_nano_usd'] if self.expected_unknown else 0)
                # A fresh next-attempt fixture binds to the reopened snapshot;
                # stale hashes, duplicate IDs and mismatched proofs cannot be
                # alternative reasons for the unknown-charge rejection.
                admission = deepcopy(self.invocation['admission'])
                admission.update(run_id='run-independent-next',attempt_id='attempt-independent-next',
                                 grant_id='grant-independent-next',ledger_hash=canonical_hash(after))
                now = datetime.now(timezone.utc).isoformat().replace('+00:00','Z')
                for field in ('admitted_at','endpoint_checked_at','privacy_checked_at','compatibility_checked_at','key_checked_at'):
                    admission[field] = now
                config = self.invocation['config']
                validate('HostedConfig', config)
                validate('HostedAdmission', admission)
                self.assertEqual(admission['ledger_hash'],canonical_hash(ledger.snapshot()))
                self.assertEqual(admission['config_hash'],canonical_hash(config))
                self.assertEqual(admission['key_ref'],key_ref)
                for field in ('endpoint_evidence_hash','privacy_evidence_hash','compatibility_evidence_hash'):
                    self.assertEqual(admission[field],config[field])
                self.assertTrue(all(g['grant_id']!=admission['grant_id'] and
                                   (g['run_id'],g['attempt_id'])!=(admission['run_id'],admission['attempt_id'])
                                   for g in after['grants']))
                if self.expected_unknown:
                    with self.assertRaises(LedgerError):
                        ledger.reserve(config,admission)
                    self.assertEqual(ledger.snapshot(),after)
                else:
                    before_next,reserved_next,_ = ledger.reserve(config,admission)
                    self.assertEqual(before_next,after)
                    self.assertEqual(reserved_next['grants'][:-1],after['grants'])
                    self.assertEqual(reserved_next['grants'][-1]['state'],'reserved')


@unittest.skipUnless(os.environ.get('MCPBENCH_T043_GO_PREFLIGHT_INITIAL'), 'explicit initial preflight Go sample required')
class InitialPreflightGoJoinIndependent(GoArtifactJoinIndependent):
    sample_env = 'MCPBENCH_T043_GO_PREFLIGHT_INITIAL'
    expected_calls, expected_cost, expected_eligible = 0, 0, True


@unittest.skipUnless(os.environ.get('MCPBENCH_T043_GO_PREFLIGHT_LATER'), 'explicit later preflight Go sample required')
class LaterPreflightGoJoinIndependent(GoArtifactJoinIndependent):
    sample_env = 'MCPBENCH_T043_GO_PREFLIGHT_LATER'
    expected_calls, expected_cost, expected_eligible = 1, 220, True


@unittest.skipUnless(os.environ.get('MCPBENCH_T043_GO_LOST_REPLY'), 'explicit lost-reply Go sample required')
class LostReplyGoJoinIndependent(GoArtifactJoinIndependent):
    sample_env = 'MCPBENCH_T043_GO_LOST_REPLY'
    expected_calls, expected_cost, expected_eligible = 1, None, False
    expected_unknown = True
