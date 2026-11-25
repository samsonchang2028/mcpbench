"""Host-side P1/P2 profile table, per-profile endpoint pin and BUG-079 deadline.

Offline only: fictional provider documents, fake fetch and fake clocks.
"""
from copy import deepcopy
from datetime import timedelta
import json
from pathlib import Path
from types import SimpleNamespace
import unittest

from contracts.validate import canonical_hash, load_bytes, load_file
from launcher import hosted_evidence as he
from launcher.hosted import HostedLauncher, PinnedEvidenceStore
from launcher.hosted_ledger import HostedLedger, VerifiedSettlement
from contracts.validate import canonical_bytes
from contracts import hosted_validate as hv
from launcher.test_hosted_evidence import ENDPOINT, NOW, Base, FakeFetch, bundle, documents, endpoint_row
import os

GEMMA, GEMMA_SLUG = 'google/gemma-4-31b-it', 'deepinfra/fp8'
P2_BUDGETS = dict(context_tokens=262144, completion_tokens=4096, reasoning_effort='low', temperature=0, model_requests=8,
                  tool_calls=12, transient_retries=1, model_timeout_ms=300000, task_timeout_ms=300000)
CONTRACTS = Path(__file__).resolve().parents[1] / 'contracts/hosted/v1'


def gemma_documents():
    row = dict(endpoint_row(), name='DeepInfra | google/gemma-4-31b-it', model_id=GEMMA, tag=GEMMA_SLUG, context_length=262144,
               max_completion_tokens=16384, quantization='fp8',
               pricing=dict(prompt='0.00000013', completion='0.00000038', discount=0))
    docs = documents()
    docs['endpoints'] = dict(data=dict(id=GEMMA, endpoints=[row, dict(row, tag='deepinfra/bf16')]))
    docs['zdr'] = dict(data=[dict(row, safety_retention=False)])
    return docs


class GemmaFetch(FakeFetch):
    def __call__(self, path):
        if path == '/api/v1/models/' + GEMMA + '/endpoints':
            self.paths.append(path)
            return 200, json.dumps(self.docs['endpoints']).encode(), 'a' * 64
        return super().__call__(path)


class P2PlanTest(Base):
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

    def p2(self):
        return dict(self.plan, model_id=GEMMA, provider_slug=GEMMA_SLUG, budgets=dict(P2_BUDGETS))

    def test_p2_plan_accepted_and_p1_unchanged(self):
        self.assertEqual(he.load_plan(self.write(self.p2()))['model_id'], GEMMA)
        self.assertEqual(he.plan_profile(self.p2())['input_bound_method'], 'provider_context_limit')
        self.assertEqual(he.load_plan(self.write(self.plan))['provider_slug'], 'amazon-bedrock/eu-west-1')

    def test_profile_field_mix_rejected(self):
        p1_budgets = dict(self.plan['budgets'])
        cases = {
            'p2_model_p1_provider': (dict(self.p2(), provider_slug='amazon-bedrock/eu-west-1'), 'hosted_plan_provider'),
            'p1_model_p2_provider': (dict(self.plan, provider_slug=GEMMA_SLUG), 'hosted_plan_provider'),
            'p2_with_p1_budgets': (dict(self.p2(), budgets=p1_budgets), 'hosted_plan_budgets'),
            'p1_with_p2_budgets': (dict(self.plan, budgets=dict(P2_BUDGETS)), 'hosted_plan_budgets'),
            'p2_with_p1_completion': (dict(self.p2(), budgets=dict(P2_BUDGETS, completion_tokens=1024)), 'hosted_plan_budgets'),
            'p2_reasoning_medium': (dict(self.p2(), budgets=dict(P2_BUDGETS, reasoning_effort='medium')), 'hosted_plan_budgets'),
            'p2_with_p1_model_timeout': (dict(self.p2(), budgets=dict(P2_BUDGETS, model_timeout_ms=120000)), 'hosted_plan_budgets'),
            'p1_with_p2_model_timeout': (dict(self.plan, budgets=dict(p1_budgets, model_timeout_ms=300000)), 'hosted_plan_budgets'),
            'other_model': (dict(self.p2(), model_id='google/gemma-4-27b-it'), 'hosted_plan_model'),
        }
        for name, (value, code) in cases.items():
            with self.subTest(name), self.assertRaisesRegex(ValueError, '^' + code + '$'):
                he.load_plan(self.write(value))


class P2EndToEndTest(Base):
    def setUp(self):
        super().setUp()
        self.plan = dict(self.plan, model_id=GEMMA, provider_slug=GEMMA_SLUG, budgets=dict(P2_BUDGETS))

    def test_p2_receipts_config_and_admission(self):
        receipts, pins, provider = he.collect(self.root, GemmaFetch(gemma_documents()), self.plan, ledger_committed_nano_usd=0, wall=lambda: NOW)
        config = he.hosted_config(self.plan, receipts, provider)
        self.assertEqual((config['model_id'], config['provider_slug'], config['context_tokens'], config['completion_tokens'],
                          config['provider_context_tokens']), (GEMMA, GEMMA_SLUG, 262144, 4096, 262144))
        proofs = PinnedEvidenceStore(self.root, pins, attestation_verifier=he.AttestationVerifier(self.root, self.plan, ledger_committed_nano_usd=0))
        with HostedLedger.create(Path(self.tmp.name) / 'ledger', key_ref='openrouter-key') as ledger:
            mapping = dict(run_id='run-' + 'a' * 24, attempt_id='attempt-' + 'b' * 24)
            now = NOW + timedelta(seconds=30)
            admission = HostedLauncher.admission_from_proofs(SimpleNamespace(proofs=proofs), config, mapping, ledger.snapshot(), now)
            proofs.verify(config, admission, now)
            # The reservation bills the full 262144-token provider context (prompt
            # 0.13 USD/M; completion and reasoning 0.38 USD/M each, 16384 tokens).
            bound = hv.call_bound(config)
            self.assertEqual(bound, 262144 * 130 + 16384 * 760)
            self.assertGreaterEqual(admission['grant_nano_usd'], 8 * bound)

    def test_p2_endpoint_ceiling_below_profile_rejects(self):
        docs = gemma_documents()
        docs['endpoints']['data']['endpoints'][0]['context_length'] = 131072
        with self.assertRaisesRegex(ValueError, '^hosted_endpoint_ceiling$'):
            he.collect(self.root, GemmaFetch(docs), self.plan, ledger_committed_nano_usd=0, wall=lambda: NOW)


class EndpointPinPerProfileTest(Base):
    def test_p1_keeps_original_file_and_p2_gets_its_own(self):
        root = Path(self.tmp.name)
        self.assertEqual(he.endpoint_pin_path(root, 'openai/gpt-oss-20b', 'amazon-bedrock/eu-west-1'), root / 'endpoint-pin.json')
        p2 = he.endpoint_pin_path(root, GEMMA, GEMMA_SLUG)
        self.assertRegex(p2.name, r'^endpoint-pin-[0-9a-f]{16}\.json$')
        self.assertNotEqual(p2, he.endpoint_pin_path(root, GEMMA, 'deepinfra/bf16'))
        self.assertNotEqual(p2, root / 'endpoint-pin.json')

    def records(self, model, endpoint):
        return {'gen-0': dict(id='gen-0', model=model, provider_name='DeepInfra', is_byok=False, total_cost=0.000001234,
                              provider_responses=[dict(endpoint_id=endpoint, provider_name='DeepInfra', is_byok=False, status=200)])}

    def test_p2_settlement_does_not_collide_with_p1_pin(self):
        ledger_root = Path(self.tmp.name)
        p1_pin = he.endpoint_pin_path(ledger_root, 'openai/gpt-oss-20b', 'amazon-bedrock/eu-west-1')
        p1 = he.GenerationSettlement(self.root, FakeFetch(generations=self.records('openai/gpt-oss-20b', ENDPOINT), key_usage=[0.000001234]),
                                     provider_name='DeepInfra', model_id='openai/gpt-oss-20b', endpoint_pin=p1_pin, sleep=lambda _: None)
        self.assertIsInstance(p1(bundle([1234])), VerifiedSettlement)
        before = p1_pin.read_bytes()
        gemma_endpoint = ENDPOINT.replace('a', 'c')
        p2_pin = he.endpoint_pin_path(ledger_root, GEMMA, GEMMA_SLUG)
        value = bundle([1234]); value['result']['usage'][0]['model_id'] = GEMMA

        def p2(endpoint):
            return he.GenerationSettlement(self.root, FakeFetch(generations=self.records(GEMMA, endpoint), key_usage=[0.000001234]),
                                           provider_name='DeepInfra', model_id=GEMMA, endpoint_pin=p2_pin, sleep=lambda _: None)
        # With the old single pin a Gemma settlement would mismatch the P1 endpoint.
        with self.assertRaisesRegex(ValueError, '^hosted_settlement_endpoint_pin$'):
            he.GenerationSettlement(self.root, FakeFetch(generations=self.records(GEMMA, gemma_endpoint), key_usage=[0.000001234]),
                                    provider_name='DeepInfra', model_id=GEMMA, endpoint_pin=p1_pin, sleep=lambda _: None)(deepcopy(value))
        self.assertIsInstance(p2(gemma_endpoint)(deepcopy(value)), VerifiedSettlement)
        self.assertEqual(load_bytes(p2_pin.read_bytes())['endpoint_id'], gemma_endpoint)
        self.assertEqual(load_bytes(p2_pin.read_bytes())['model_id'], GEMMA)
        self.assertEqual(p1_pin.read_bytes(), before)
        # The P2 pin is then enforced for P2 settlements only.
        with self.assertRaisesRegex(ValueError, '^hosted_settlement_endpoint$'):
            p2(ENDPOINT)(deepcopy(value))
        self.assertIsInstance(p1(bundle([1234])), VerifiedSettlement)


    def test_p2_generation_snapshot_name_accepted_only_exactly(self):
        value = bundle([1234]); value['result']['usage'][0]['model_id'] = GEMMA
        pin = he.endpoint_pin_path(Path(self.tmp.name), GEMMA, GEMMA_SLUG)

        def settle(model):
            return he.GenerationSettlement(self.root, FakeFetch(generations=self.records(model, ENDPOINT), key_usage=[0.000001234]),
                                           provider_name='DeepInfra', model_id=GEMMA, endpoint_pin=pin, sleep=lambda _: None)(deepcopy(value))
        self.assertIsInstance(settle(GEMMA + '-20260402'), VerifiedSettlement)
        for other in (GEMMA + '-20990101', GEMMA + '-20260402x', 'openai/gpt-oss-20b'):
            with self.assertRaisesRegex(ValueError, '^hosted_settlement_identity$'):
                settle(other)

    def test_p1_generation_snapshot_suffix_still_rejected(self):
        pin = he.endpoint_pin_path(Path(self.tmp.name), 'openai/gpt-oss-20b', 'amazon-bedrock/eu-west-1')
        with self.assertRaisesRegex(ValueError, '^hosted_settlement_identity$'):
            he.GenerationSettlement(self.root, FakeFetch(generations=self.records('openai/gpt-oss-20b-20250805', ENDPOINT),
                                    key_usage=[0.000001234]), provider_name='DeepInfra', model_id='openai/gpt-oss-20b',
                                    endpoint_pin=pin, sleep=lambda _: None)(bundle([1234]))


class FakeClock:
    def __init__(self, fetch_s=0.0):
        self.now, self.fetch_s = 1000.0, fetch_s

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class ClockedFetch(FakeFetch):
    def __init__(self, clock, **kwargs):
        super().__init__(**kwargs)
        self.clock = clock

    def __call__(self, path):
        self.clock.now += self.clock.fetch_s
        return super().__call__(path)


class SettlementDeadlineTest(Base):
    """BUG-079: a lagging generation record must hold the grant within 10 s."""
    def records(self, n):
        return {'gen-%d' % i: dict(id='gen-%d' % i, model='openai/gpt-oss-20b', provider_name='DeepInfra', is_byok=False,
                                   total_cost=0.000001234, provider_responses=[dict(endpoint_id=ENDPOINT, provider_name='DeepInfra',
                                                                                   is_byok=False, status=200)])
                for i in range(n)}

    def verifier(self, clock, fetch, **kwargs):
        return he.GenerationSettlement(self.root, fetch, provider_name='DeepInfra', model_id='openai/gpt-oss-20b',
                                       sleep=clock.sleep, clock=clock, **kwargs)

    def test_deadline_bounds_all_generation_lookups(self):
        self.assertEqual(he.SETTLEMENT_DEADLINE_S, 10.0)
        clock = FakeClock()
        fetch = ClockedFetch(clock, generations=self.records(1), missing=1000, key_usage=[0.000001234])
        with self.assertRaisesRegex(ValueError, '^hosted_generation_unavailable$'):
            self.verifier(clock, fetch)(bundle([1234]))
        self.assertLessEqual(clock.now - 1000.0, 10.0)
        self.assertEqual(sum(p.startswith('/api/v1/generation') for p in fetch.paths), 4)  # t = 0, 3, 6, 9 s
        # Without the deadline the same record would hold the verifier 27 s (BUG-079).
        clock, fetch = FakeClock(), None
        fetch = ClockedFetch(clock, generations=self.records(1), missing=1000, key_usage=[0.000001234])
        with self.assertRaisesRegex(ValueError, '^hosted_generation_unavailable$'):
            self.verifier(clock, fetch, deadline_s=None)(bundle([1234]))
        self.assertEqual(clock.now - 1000.0, 27.0)

    def test_deadline_is_shared_across_generation_ids(self):
        clock = FakeClock()
        records = self.records(2)
        misses = {'gen-0': 2, 'gen-1': 3}  # each alone fits 10 s; together they do not

        def fetch(path):
            gid = path.split('=', 1)[1] if path.startswith('/api/v1/generation?id=') else None
            fetch.paths.append(path)
            if gid is not None and misses[gid]:
                misses[gid] -= 1
                return 404, b'{"error":"not found"}', 'b' * 64
            if gid is not None:
                return 200, json.dumps(dict(data=records[gid])).encode(), 'b' * 64
            return 200, json.dumps(dict(data=dict(documents()['key']['data'], usage=0.000002468))).encode(), 'c' * 64
        fetch.paths = []
        with self.assertRaisesRegex(ValueError, '^hosted_generation_unavailable$'):
            self.verifier(clock, fetch)(bundle([1234, 1234]))
        self.assertLessEqual(clock.now - 1000.0, 10.0)
        # gen-0 found at 6 s; gen-1 fetched at 6 and 9 s; a third try would end at 12 s.
        self.assertEqual((misses, clock.now - 1000.0), ({'gen-0': 0, 'gen-1': 1}, 9.0))

    def test_fast_records_still_verify_and_each_call_has_its_own_deadline(self):
        clock = FakeClock()
        verifier = self.verifier(clock, ClockedFetch(clock, generations=self.records(1), missing=2, key_usage=[0.000001234]))
        self.assertIsInstance(verifier(bundle([1234])), VerifiedSettlement)
        clock.now += 3600
        verifier.fetch = ClockedFetch(clock, generations=self.records(1), missing=2, key_usage=[0.000001234])
        self.assertIsInstance(verifier(bundle([1234])), VerifiedSettlement)

    def test_slow_record_yields_held_grant_with_post_agent_window_left(self):
        """Regression: a lagging record yields a held grant within the 10 s deadline.

        Holds when every lookup answers within its fetch timeout (here 0.5 s); then
        settle-grade and finalize keep at least 20 s of the 30 s post-agent window.
        A lookup stalling in several socket operations can still run past it.
        """
        clock = FakeClock(fetch_s=0.5)
        b = load_file(CONTRACTS / 'bundle.example.json')
        config, admission = load_file(CONTRACTS / 'config.example.json'), load_file(CONTRACTS / 'admission.example.json')
        usage = b['result']['usage'][0]
        fetch = ClockedFetch(clock, generations={}, missing=10**6)
        verifier = he.GenerationSettlement(self.root, fetch, provider_name=config['provider_display_name'], model_id=usage['model_id'],
                                           sleep=clock.sleep, clock=clock)
        with HostedLedger.create(Path(self.tmp.name) / 'ledger', key_ref=admission['key_ref']) as ledger:
            ledger.reserve(config, admission)
            start = clock.now
            after = ledger.settle(b, verifier=verifier)
            spent = clock.now - start
        grant = after['grants'][-1]
        self.assertEqual(grant['state'], 'unknown')
        self.assertEqual((grant['settled_nano_usd'], grant['outstanding_nano_usd']), (0, grant['granted_nano_usd']))
        self.assertEqual(grant['generation_ids'], b['ledger_after']['grants'][-1]['generation_ids'])
        self.assertTrue(fetch.paths and all(p.startswith('/api/v1/generation') for p in fetch.paths))
        # Settle-grade and finalize each get up to 10 s (BUG-070/074) of the 30 s window.
        self.assertLessEqual(spent, he.SETTLEMENT_DEADLINE_S)
        self.assertGreaterEqual(30.0 - spent, 2 * 10.0)
        self.assertNotEqual(canonical_hash(after), canonical_hash(b['ledger_after']))

    def test_no_lookup_starts_without_its_fetch_timeout_left(self):
        """P2-1: a lookup that may take 5 s never starts with under 5 s left."""
        for fetch_s, fetches, ends in ((0.0, 2, 6.0), (5.0, 1, 8.0), (4.9, 1, 7.9)):
            with self.subTest(fetch_s=fetch_s):
                clock = FakeClock(fetch_s=fetch_s)
                fetch = ClockedFetch(clock, generations=self.records(1), missing=1000, key_usage=[0.000001234])
                with self.assertRaisesRegex(ValueError, '^hosted_generation_unavailable$'):
                    self.verifier(clock, fetch, fetch_timeout_s=he.SETTLEMENT_FETCH_TIMEOUT_S)(bundle([1234]))
                self.assertEqual(sum(p.startswith('/api/v1/generation') for p in fetch.paths), fetches)
                self.assertAlmostEqual(clock.now - 1000.0, ends)
                # Each lookup within its timeout: the whole call stays inside 10 s.
                self.assertLessEqual(clock.now - 1000.0, he.SETTLEMENT_DEADLINE_S)

    def test_live_operator_settlement_uses_fetch_timeout(self):
        import inspect
        source = inspect.getsource(he.live_operator)
        self.assertIn('fetch_timeout_s=fetch_timeout', source)
        self.assertEqual(he.GenerationSettlement.__init__.__kwdefaults__['fetch_timeout_s'], 0.0)


class AgentChildLimitTest(unittest.TestCase):
    """P2-4: the launcher's agent child limit is the request's task timeout."""
    def test_limit_comes_from_request_budgets(self):
        from launcher.run import agent_task_seconds
        native = load_file(CONTRACTS.parent.parent / 'v1/agent-request.example.json')
        hosted = load_file(CONTRACTS / 'invocation.example.json')
        self.assertEqual((agent_task_seconds(native), agent_task_seconds(hosted)), (300, 300))
        hosted['request']['budgets']['task_timeout_ms'] = 120000
        self.assertEqual(agent_task_seconds(hosted), 120)


if __name__ == '__main__':
    unittest.main()
