"""The two allowed hosted inference profiles (P1 gpt-oss 8K, P2 Gemma 262K).

Synthetic contract checks; no network, credential or provider call. P2 values
are fictional fixtures built from the frozen P1 examples.
"""
from copy import deepcopy
import unittest

from contracts import validate as c
from contracts import hosted_validate as h
from contracts import hosted_runtime_validate as r

P2 = h.PROFILES['p2-gemma-4-31b-262k']
P1 = h.PROFILES['p1-gpt-oss-20b-8k']


def bind(value, field, replacement):
    if isinstance(value, dict):
        for key, child in value.items():
            if key == field:
                value[key] = replacement
            else:
                bind(child, field, replacement)
    elif isinstance(value, list):
        for child in value:
            bind(child, field, replacement)


def set_profile(config, budgets, *, model, provider, context, completion, provider_context=262144, provider_completion=16384,
                model_timeout=None):
    # Default model timeout follows the context size's profile (P1 120 s, P2 300 s).
    model_timeout = model_timeout or (300000 if context == 262144 else 120000)
    config.update(model_id=model, provider_slug=provider, context_tokens=context, completion_tokens=completion,
                  provider_context_tokens=provider_context, provider_completion_tokens=provider_completion,
                  model_timeout_ms=model_timeout)
    budgets.update(context_tokens=context, output_tokens=completion, model_timeout_ms=model_timeout)


def p2_fields(config, budgets):
    set_profile(config, budgets, model=P2['model_id'], provider=P2['provider_slug'], context=P2['context_tokens'],
                completion=P2['completion_tokens'])


def rebind_invocation(inv, ledger_reserved):
    """Re-derive hashes and full prefunding of an edited fictional invocation."""
    grant = 8 * h.call_bound(inv['config'])
    inv['admission']['grant_nano_usd'] = grant
    inv['reserved_grant'].update(granted_nano_usd=grant, outstanding_nano_usd=grant)
    bind(inv, 'config_hash', c.canonical_hash(inv['config']))
    bind(inv, 'admission_hash', c.canonical_hash(inv['admission']))
    ledger_reserved = deepcopy(ledger_reserved)
    ledger_reserved['grants'][-1] = deepcopy(inv['reserved_grant'])
    inv['reserved_ledger_hash'] = c.canonical_hash(ledger_reserved)
    return inv


def p2_bundle():
    """The frozen bundle example, rebuilt as a fictional P2 attempt."""
    b = c.load_file(c.ROOT / 'hosted/v1/bundle.example.json')
    p2_fields(b['config'], b['request']['budgets'])
    bound = h.call_bound(b['config'])
    b['admission']['grant_nano_usd'] = 8 * bound
    for ledger in ('ledger_reserved', 'ledger_after'):
        b[ledger]['grants'][-1]['granted_nano_usd'] = 8 * bound
    b['ledger_reserved']['grants'][-1]['outstanding_nano_usd'] = 8 * bound
    for call in b['calls']:
        call.update(reserved_nano_usd=bound, requested_model_id=P2['model_id'], requested_provider_slug=P2['provider_slug'],
                    requested_context_tokens=P2['context_tokens'], requested_completion_tokens=P2['completion_tokens'],
                    input_tokens_upper_bound=P2['input_tokens_upper_bound'], input_bound_method='provider_context_limit')
    for usage in b['result']['usage']:
        usage.update(model_id=P2['model_id'], provider_slug=P2['provider_slug'])
    bind(b, 'config_hash', c.canonical_hash(b['config']))
    bind(b, 'admission_hash', c.canonical_hash(b['admission']))
    b['ledger_after']['previous_hash'] = c.canonical_hash(b['ledger_reserved'])
    inv = b['invocation']
    for key in ('request', 'config', 'admission'):
        inv[key] = deepcopy(b[key])
    inv['reserved_grant'] = deepcopy(b['ledger_reserved']['grants'][-1])
    inv['reserved_ledger_hash'] = c.canonical_hash(b['ledger_reserved'])
    b['launch']['invocation_hash'] = c.canonical_hash(inv)
    for mount in b['launch']['mounts']:
        if mount['target'] == '/run/mcpbench/request.json':
            mount['size_bytes'] = len(c.canonical_bytes(inv))
    return b


class ProfileTableTest(unittest.TestCase):
    def test_profile_table_is_exact(self):
        self.assertEqual(set(h.PROFILES), {'p1-gpt-oss-20b-8k', 'p2-gemma-4-31b-262k'})
        self.assertEqual((P1['model_id'], P1['provider_slug'], P1['context_tokens'], P1['completion_tokens'], P1['input_tokens_upper_bound'],
                          P1['input_bound_method']), ('openai/gpt-oss-20b', 'amazon-bedrock/eu-west-1', 8192, 1024, 7168, 'conservative_byte_bound'))
        self.assertEqual((P2['model_id'], P2['provider_slug'], P2['context_tokens'], P2['completion_tokens'], P2['input_tokens_upper_bound'],
                          P2['input_bound_method'], P2['max_request_bytes'], P2['transforms']),
                         ('google/gemma-4-31b-it', 'deepinfra/fp8', 262144, 4096, 258048, 'provider_context_limit', 1_000_000, []))
        for p in (P1, P2):
            self.assertEqual((p['reasoning_effort'], p['temperature'], p['task_timeout_ms']), ('low', 0, 300000))
        self.assertEqual((P1['model_timeout_ms'], P2['model_timeout_ms']), (120000, 300000))


class P2AcceptedTest(unittest.TestCase):
    def test_p2_config_invocation_and_bundle_validate(self):
        b = p2_bundle()
        c.validate('HostedConfig', b['config'])
        c.validate('HostedRequest', b['request'])
        c.validate('HostedCall', b['calls'][0])
        c.validate_hosted_invocation(b['invocation'])
        c.validate_hosted_bundle(b)
        self.assertEqual(h.config_profile(b['config']), 'p2-gemma-4-31b-262k')
        # Billing safety: the reservation covers the full provider context.
        self.assertGreaterEqual(b['calls'][0]['reserved_nano_usd'], h.call_bound(b['config']))

    def test_p2_model_deadline_is_300_s(self):
        """A comparison-valid P2 call may take up to 300 s, P1 at most 120 s."""
        def slow(b, ms):
            trace = b['trace']['records']
            calls = {r['request_id'] for r in b['calls']}
            delta = ms - (trace[2]['elapsed_ms'] - trace[1]['elapsed_ms'])
            for row in trace[2:]:
                row['elapsed_ms'] += delta
            b['result']['task_elapsed_ms'] += delta
            self.assertTrue(calls)
            return b
        c.validate_hosted_bundle(slow(p2_bundle(), 250000))
        with self.assertRaises(c.ContractError):
            c.validate_hosted_bundle(slow(p2_bundle(), 300001))
        p1 = c.load_file(c.ROOT / 'hosted/v1/bundle.example.json')
        with self.assertRaisesRegex(c.ContractError, 'model deadline'):
            c.validate_hosted_bundle(slow(p1, 120001))
        c.validate_hosted_bundle(slow(c.load_file(c.ROOT / 'hosted/v1/bundle.example.json'), 120000))

    def test_p2_completion_above_p1_cap_validates_but_not_above_p2_cap(self):
        b = p2_bundle()
        u = b['result']['usage'][0]
        u.update(completion_tokens=3000, total_tokens=u['prompt_tokens'] + 3000)
        c.validate_hosted_bundle(b)
        u.update(completion_tokens=4097, total_tokens=u['prompt_tokens'] + 4097)
        with self.assertRaises(c.ContractError):
            c.validate_hosted_bundle(b)

    def test_p2_v2_invocation_validates(self):
        inv = c.load_file(c.ROOT / 'hosted/v2/invocation.example.json')
        ledger = c.load_file(c.ROOT / 'hosted/v1/bundle.example.json')['ledger_reserved']
        h.validate_hosted_invocation(inv)
        p2_fields(inv['config'], inv['request']['budgets'])
        h.validate_hosted_invocation(rebind_invocation(inv, ledger))

    def test_p2_runtime_task_and_budgets(self):
        config = p2_bundle()['config']
        task = c.load_file(c.ROOT.parent / 'eval/fixtures/v1/tasks/baseline-invoice.json')
        value = r.runtime_task(task, config)
        self.assertEqual((value['budgets']['context_tokens'], value['budgets']['output_tokens']), (262144, 4096))
        bad = deepcopy(value); bad['budgets']['output_tokens'] = 1024
        with self.assertRaises(c.ContractError):
            r.validate('HostedRuntimeTask', bad)

    def test_p1_examples_still_validate(self):
        b = c.load_file(c.ROOT / 'hosted/v1/bundle.example.json')
        c.validate_hosted_bundle(b)
        self.assertEqual(h.config_profile(b['config']), 'p1-gpt-oss-20b-8k')


class ProfileMixRejectedTest(unittest.TestCase):
    def mixes(self):
        gemma, gpt = P2['model_id'], P1['model_id']
        return {
            'p2_model_p1_budgets': dict(model=gemma, provider='deepinfra/fp8', context=8192, completion=1024),
            'p1_model_p2_budgets': dict(model=gpt, provider='deepinfra/fp8', context=262144, completion=4096),
            'p1_model_p2_provider': dict(model=gpt, provider='deepinfra/fp8', context=8192, completion=1024),
            'p2_with_p1_provider': dict(model=gemma, provider='amazon-bedrock/eu-west-1', context=262144, completion=4096),
            'p2_context_p1_completion': dict(model=gemma, provider='deepinfra/fp8', context=262144, completion=1024),
            'p1_context_p2_completion': dict(model=gpt, provider='fictional-provider/offline-only', context=8192, completion=4096),
            'p2_small_provider_context': dict(model=gemma, provider='deepinfra/fp8', context=262144, completion=4096, provider_context=131072),
            'p2_small_provider_completion': dict(model=gemma, provider='deepinfra/fp8', context=262144, completion=4096, provider_completion=2048),
            'p2_with_p1_model_timeout': dict(model=gemma, provider='deepinfra/fp8', context=262144, completion=4096, model_timeout=120000),
            'p1_with_p2_model_timeout': dict(model=gpt, provider='fictional-provider/offline-only', context=8192, completion=1024, model_timeout=300000),
        }

    def test_config_and_invocation_mixes_reject(self):
        ledger = c.load_file(c.ROOT / 'hosted/v1/bundle.example.json')['ledger_reserved']
        for name, fields in self.mixes().items():
            with self.subTest(name):
                inv = c.load_file(c.ROOT / 'hosted/v1/invocation.example.json')
                set_profile(inv['config'], inv['request']['budgets'], **fields)
                with self.assertRaises(c.ContractError):
                    c.validate('HostedConfig', inv['config'])
                with self.assertRaises(c.ContractError):
                    c.validate_hosted_invocation(rebind_invocation(inv, ledger))

    def test_call_row_mixes_reject(self):
        good = p2_bundle()['calls'][0]
        c.validate('HostedCall', good)
        for name, change in {
            'p1_tokens': dict(requested_context_tokens=8192, requested_completion_tokens=1024),
            'byte_bound_method': dict(input_bound_method='conservative_byte_bound'),
            'tokenizer_method': dict(input_bound_method='tokenizer_proof'),
            'lower_bound': dict(input_tokens_upper_bound=7168),
            'p1_model': dict(requested_model_id=P1['model_id']),
            'other_provider': dict(requested_provider_slug='amazon-bedrock/eu-west-1'),
        }.items():
            with self.subTest(name), self.assertRaises(c.ContractError):
                c.validate('HostedCall', dict(good, **change))
        p1 = c.load_file(c.ROOT / 'hosted/v1/call.example.json')
        for name, change in {'context_limit_method': dict(input_bound_method='provider_context_limit'),
                             'bound_over_7168': dict(input_tokens_upper_bound=7169),
                             'p2_provider': dict(requested_provider_slug='deepinfra/fp8')}.items():
            with self.subTest(name), self.assertRaises(c.ContractError):
                c.validate('HostedCall', dict(p1, **change))

    def test_bundle_call_must_match_config_profile(self):
        b = p2_bundle()
        b['request']['budgets'].update(context_tokens=8192, output_tokens=1024)
        with self.assertRaises(c.ContractError):
            c.validate_hosted_bundle(b)
        for field, value in (('context_tokens', 8192), ('output_tokens', 1024)):
            bad = c.load_file(c.ROOT / 'hosted/v1/request.example.json')
            bad['budgets'][field] = {'context_tokens': 262144, 'output_tokens': 4096}[field]
            with self.subTest(field), self.assertRaises(c.ContractError):
                c.validate('HostedRequest', bad)


if __name__ == '__main__':
    unittest.main()
