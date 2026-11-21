from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

from contracts.validate import canonical_bytes, canonical_hash, load_bytes
from launcher import hosted_evidence as he
from launcher.hosted import HostedLauncher, PinnedEvidenceStore
from launcher.hosted_ledger import HostedLedger, VerifiedSettlement, verified_matches

NOW = datetime(2026, 11, 21, 12, 0, 0, tzinfo=timezone.utc)
SLUG = 'deepinfra/bf16'
MODEL = 'openai/gpt-oss-20b'


def endpoint_row(**overrides):
    row = dict(name='DeepInfra | openai/gpt-oss-20b', model_id=MODEL, context_length=131072,
               pricing=dict(prompt='0.00000003', completion='0.00000014', input_cache_read='0.000000015', discount=0),
               provider_name='DeepInfra', tag=SLUG, quantization='bf16', max_completion_tokens=117964,
               supported_parameters=['reasoning', 'include_reasoning', 'max_tokens', 'temperature', 'tools', 'tool_choice', 'reasoning_effort'],
               supports_tool_choice=dict(auto=True), status=0, native_tools={})
    row.update(overrides)
    return row


def documents():
    return dict(
        endpoints=dict(data=dict(id=MODEL, endpoints=[endpoint_row(), endpoint_row(tag='deepinfra/bf16/flex')])),
        zdr=dict(data=[dict(endpoint_row(), safety_retention=False), dict(endpoint_row(model_id='other/model'), safety_retention=True)]),
        key=dict(data=dict(label='sk-or-v1-redacted', is_management_key=False, is_provisioning_key=False, limit=5, limit_reset=None,
                           limit_remaining=5, include_byok_in_limit=False, usage=0, byok_usage=0, expires_at='2026-11-28T17:03:21.054Z')),
        credits=dict(data=dict(total_credits=10, total_usage=0.1990765)))


class FakeFetch:
    def __init__(self, docs=None, generations=None, missing=0):
        self.docs, self.generations, self.missing, self.paths = docs or documents(), generations or {}, missing, []

    def __call__(self, path):
        self.paths.append(path)
        if path.startswith('/api/v1/generation?id='):
            if self.missing:
                self.missing -= 1
                return 404, b'{"error":"not found"}', 'b' * 64
            body = self.generations[path.split('=', 1)[1]]
            return 200, json.dumps(dict(data=body)).encode(), 'b' * 64
        name = {template.format(model=MODEL): name for name, template in he.PATHS.items()}[path]
        return 200, json.dumps(self.docs[name]).encode(), 'a' * 64


def plan(root):
    return dict(schema_version=1, kind='mcpbench.hosted-live-plan', images={}, service_passfile='/x', control_source='/x',
                artifacts_parent='/x', ledger_root='/x', key_ref='openrouter-key', key_source_root='/x', key_file='k',
                evidence_root=str(root), task_id='baseline-project', model_id=MODEL, provider_slug=SLUG,
                budgets=dict(context_tokens=8192, completion_tokens=1024, reasoning_effort='low', temperature=0, model_requests=8,
                             tool_calls=12, transient_retries=1, model_timeout_ms=120000, task_timeout_ms=300000),
                declarations=dict(he.DECLARATIONS))


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / 'evidence'
        self.root.mkdir(mode=0o700)
        self.plan = plan(self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def collect(self, fetch=None, committed=0):
        return he.collect(self.root, fetch or FakeFetch(), self.plan, ledger_committed_nano_usd=committed, wall=lambda: NOW)


class CollectTest(Base):
    def test_claims_derive_exact_rates_and_capacity(self):
        receipts, pins, provider = self.collect()
        endpoint = receipts['endpoint']['claims']
        self.assertEqual(endpoint['token_rates_nano_usd_per_million'],
                         dict(prompt=30_000_000, completion=140_000_000, reasoning=140_000_000, cache_read=15_000_000, cache_write=0))
        self.assertEqual((endpoint['provider_context_tokens'], endpoint['provider_completion_tokens'], endpoint['request_fee_nano_usd']), (131072, 117964, 0))
        key = receipts['key']['claims']
        self.assertEqual((key['key_limit_decimal_usd'], key['key_effective_remaining_decimal_usd']), ('5', '5'))
        self.assertEqual(provider, 'DeepInfra')
        self.assertEqual({k: v['file'] for k, v in pins.items()}, {k: k + '.json' for k in he.RESPONSES})
        for kind, receipt in receipts.items():
            self.assertEqual(canonical_hash(load_bytes((self.root / (kind + '.json')).read_bytes())), pins[kind]['sha256'])

    def test_account_credit_bounds_remaining(self):
        docs = documents(); docs['credits']['data'] = dict(total_credits=0, total_usage=0.1990765)
        self.assertEqual(self.collect(FakeFetch(docs))[0]['key']['claims']['key_effective_remaining_decimal_usd'], '0')
        docs['credits']['data'] = dict(total_credits=3, total_usage=0.1990765)
        self.assertEqual(self.collect(FakeFetch(docs))[0]['key']['claims']['key_effective_remaining_decimal_usd'], '2.8009235')

    def test_fail_closed_provider_facts(self):
        cases = {
            'not_zdr': lambda d: d['zdr'].__setitem__('data', [r for r in d['zdr']['data'] if r['tag'] != SLUG]),
            'safety_retention': lambda d: d['zdr']['data'][0].__setitem__('safety_retention', True),
            'unknown_fee': lambda d: d['endpoints']['data']['endpoints'][0]['pricing'].__setitem__('web_search', '0.01'),
            'discount': lambda d: d['endpoints']['data']['endpoints'][0]['pricing'].__setitem__('discount', 0.25),
            'no_tools': lambda d: d['endpoints']['data']['endpoints'][0].__setitem__('supported_parameters', ['max_tokens', 'temperature', 'reasoning']),
            'native_tools': lambda d: d['endpoints']['data']['endpoints'][0].__setitem__('native_tools', {'web': {}}),
            'pin_missing': lambda d: d['endpoints']['data'].__setitem__('endpoints', [endpoint_row(tag='groq')]),
            'management': lambda d: d['key']['data'].__setitem__('is_management_key', True),
            'reset': lambda d: d['key']['data'].__setitem__('limit_reset', 'monthly'),
            'no_limit': lambda d: d['key']['data'].__setitem__('limit', None),
            'over_cap': lambda d: d['key']['data'].__setitem__('limit', 11),
            'byok': lambda d: d['key']['data'].__setitem__('byok_usage', 0.01),
            'other_consumer': lambda d: d['key']['data'].__setitem__('usage', 0.000000001),
            'expiring': lambda d: d['key']['data'].__setitem__('expires_at', '2026-11-21T12:30:00Z'),
        }
        codes = {'not_zdr': 'hosted_zdr_ineligible', 'safety_retention': 'hosted_zdr_ineligible', 'unknown_fee': 'hosted_fee_classes', 'discount': 'hosted_fee_classes', 'no_tools': 'hosted_parameters_unsupported', 'native_tools': 'hosted_endpoint_unavailable', 'pin_missing': 'hosted_endpoint_pin', 'management': 'hosted_management_key', 'reset': 'hosted_key_limit', 'no_limit': 'hosted_key_limit', 'over_cap': 'hosted_key_limit', 'byok': 'hosted_key_byok', 'other_consumer': 'hosted_key_other_consumer', 'expiring': 'hosted_key_expiring'}
        self.assertEqual(set(cases), set(codes))
        for name, mutate in cases.items():
            with self.subTest(name):
                docs = documents(); mutate(docs)
                with self.assertRaisesRegex(ValueError, '^' + codes[name] + '$'):
                    self.collect(FakeFetch(docs))

    def test_prior_ledger_spend_explains_key_usage(self):
        docs = documents(); docs['key']['data']['usage'] = 0.0000123
        self.collect(FakeFetch(docs), committed=12_300)
        with self.assertRaisesRegex(ValueError, '^hosted_key_other_consumer$'):
            self.collect(FakeFetch(docs), committed=12_299)

    def test_non_200_blocks(self):
        with self.assertRaisesRegex(ValueError, '^hosted_provider_status$'):
            he.collect(self.root, lambda path: (302, b'{}', 'a' * 64), self.plan, ledger_committed_nano_usd=0, wall=lambda: NOW)


class AttestationTest(Base):
    def verifier(self, committed=0):
        return he.AttestationVerifier(self.root, self.plan, ledger_committed_nano_usd=committed)

    def test_accepts_rederived_receipts(self):
        receipts, _, _ = self.collect()
        for kind, receipt in receipts.items():
            self.assertIs(self.verifier()(kind, deepcopy(receipt)), True)

    def test_rejects_tampering(self):
        receipts, _, _ = self.collect()
        run = receipts['key']['collection_run_id']
        claims = deepcopy(receipts['endpoint']); claims['claims']['request_fee_nano_usd'] = 1
        self.assertIs(self.verifier()('endpoint', claims), False)
        self.assertIs(self.verifier()('privacy', deepcopy(receipts['endpoint'])), False)
        self.assertIs(self.verifier(committed=1)('key', deepcopy(receipts['key'])), False)
        other = deepcopy(self.plan); other['provider_slug'] = 'groq'
        self.assertIs(he.AttestationVerifier(self.root, other, ledger_committed_nano_usd=0)('key', deepcopy(receipts['key'])), False)
        body = self.root / 'collections' / run / 'zdr.body'
        raw = body.read_bytes(); os.chmod(body, 0o600); body.write_bytes(raw.replace(b'false', b'true', 1))
        self.assertIs(self.verifier()('privacy', deepcopy(receipts['privacy'])), False)
        traversal = deepcopy(receipts['key']); traversal['collection_run_id'] = '../x'
        self.assertIs(self.verifier()('key', traversal), False)

    def test_pinned_store_admission_end_to_end(self):
        receipts, pins, provider = self.collect()
        config = he.hosted_config(self.plan, receipts, provider)
        proofs = PinnedEvidenceStore(self.root, pins, attestation_verifier=self.verifier())
        ledger_root = Path(self.tmp.name) / 'ledger'
        with HostedLedger.create(ledger_root, key_ref='openrouter-key') as ledger:
            before = ledger.snapshot()
            mapping = dict(run_id='run-' + 'a' * 24, attempt_id='attempt-' + 'b' * 24)
            now = NOW + timedelta(seconds=30)
            admission = HostedLauncher.admission_from_proofs(SimpleNamespace(proofs=proofs), config, mapping, before, now)
            proofs.verify(config, admission, now)
            self.assertEqual(admission['key_effective_remaining_nano_usd'], 5_000_000_000)
            with self.assertRaises(ValueError):
                proofs.verify(config, admission, NOW + timedelta(seconds=61))
            rejecting = PinnedEvidenceStore(self.root, pins)
            with self.assertRaises(ValueError):
                rejecting.verify(config, admission, now)


def bundle(costs, *, generations=None, state='settled'):
    generations = generations or ['gen-%d' % i for i in range(len(costs))]
    usage = [dict(request_id='req-%d' % i, generation_id=g, model_id=MODEL, cost_nano_usd=c) for i, (g, c) in enumerate(zip(generations, costs))]
    total = sum(c for c in costs if c is not None)
    grant = dict(grant_id='grant-x', granted_nano_usd=10**8, settled_nano_usd=total, outstanding_nano_usd=0 if state == 'settled' else 10**8 - total,
                 state=state, request_ids=['req-%d' % i for i in range(len(costs))], generation_ids=[g for g in generations if g is not None])
    return dict(ledger_after=dict(grants=[grant]), result=dict(usage=usage))


class SettlementTest(Base):
    def settlement(self, fetch, **kwargs):
        return he.GenerationSettlement(self.root, fetch, provider_name='DeepInfra', model_id=MODEL, sleep=lambda _: None, **kwargs)

    def records(self, costs):
        return {'gen-%d' % i: dict(id='gen-%d' % i, model=MODEL, provider_name='DeepInfra', is_byok=False, total_cost=c) for i, c in enumerate(costs)}

    def test_exact_provider_charges_verify(self):
        value = bundle([1234, 57])
        fetch = FakeFetch(generations=self.records([0.000001234, 0.0000000565]), missing=2)
        proof = self.settlement(fetch)(deepcopy(value))
        self.assertIsInstance(proof, VerifiedSettlement)
        self.assertEqual((proof.settled_nano_usd, proof.generation_ids), (1291, ('gen-0', 'gen-1')))
        self.assertTrue(verified_matches(proof, value['ledger_after']))
        self.assertEqual(sum(p.startswith('/api/v1/generation') for p in fetch.paths), 4)

    def test_mismatch_or_unverifiable_rejects(self):
        cases = {
            'charge_differs': (bundle([1234]), self.records([0.000001235]), {}, 'hosted_settlement_charge'),
            'provider': (bundle([1234]), {'gen-0': dict(self.records([0.000001234])['gen-0'], provider_name='Groq')}, {}, 'hosted_settlement_identity'),
            'byok': (bundle([1234]), {'gen-0': dict(self.records([0.000001234])['gen-0'], is_byok=True)}, {}, 'hosted_settlement_identity'),
            'model': (bundle([1234]), {'gen-0': dict(self.records([0.000001234])['gen-0'], model='openai/gpt-oss-120b')}, {}, 'hosted_settlement_identity'),
            'uncertain': (bundle([1234], state='unknown'), self.records([0.000001234]), {}, 'hosted_settlement_uncertain'),
            'charged_without_generation': (bundle([1234, 5], generations=['gen-0', None]), self.records([0.000001234]), {}, 'hosted_settlement_generation'),
            'never_found': (bundle([1234]), self.records([0.000001234]), dict(attempts=2), 'hosted_generation_unavailable'),
        }
        for name, (value, records, options, code) in cases.items():
            with self.subTest(name):
                fetch = FakeFetch(generations=records, missing=5 if name == 'never_found' else 0)
                with self.assertRaisesRegex(ValueError, '^' + code + '$'):
                    self.settlement(fetch, **options)(value)


class PlanTest(Base):
    def write(self, value):
        path = Path(self.tmp.name) / 'private'
        path.mkdir(mode=0o700, exist_ok=True)
        target = path / 'plan.json'
        if target.exists():
            target.unlink()
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'wb') as stream:
            stream.write(canonical_bytes(value))
        return target

    def test_plan_requires_strict_declarations_and_model(self):
        self.assertEqual(he.load_plan(self.write(self.plan))['provider_slug'], SLUG)
        for field, value in [('model_id', 'openai/gpt-oss-120b'), ('declarations', dict(he.DECLARATIONS, data_collection='allow')),
                             ('declarations', dict(he.DECLARATIONS, account_zdr_enforced=False))]:
            with self.subTest(field):
                changed = dict(self.plan, **{field: value})
                with self.assertRaises(ValueError):
                    he.load_plan(self.write(changed))

    def test_unreconciled_ledger_blocks(self):
        self.assertEqual(he.ledger_committed(dict(grants=[dict(state='settled', settled_nano_usd=5, outstanding_nano_usd=0)])), 5)
        for state in ('unknown', 'reserved'):
            with self.assertRaises(ValueError):
                he.ledger_committed(dict(grants=[dict(state=state, settled_nano_usd=0, outstanding_nano_usd=5)]))


if __name__ == '__main__':
    unittest.main()
