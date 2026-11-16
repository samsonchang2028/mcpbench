"""Synthetic contract checks; no network, credential or runtime admission proof."""
from copy import deepcopy
import hashlib
import unittest

from contracts import validate as c
from contracts import hosted_validate as h


class HostedContracts(unittest.TestCase):
    def setUp(self):
        self.bundle = c.load_file(c.ROOT / 'hosted/v1/bundle.example.json')

    def check(self, b=None):
        c.validate_hosted_bundle(self.bundle if b is None else b)

    def reject(self, b):
        with self.assertRaises(c.ContractError):
            self.check(b)

    def test_manifest_examples_and_hashes(self):
        manifest = c.load_file(c.ROOT / 'manifest.json')['hosted_v1']
        self.assertEqual(manifest['schema_sha256'], hashlib.sha256((c.ROOT / manifest['schema_file']).read_bytes()).hexdigest())
        self.assertEqual(set(manifest['entrypoints']), h.ENTRYPOINTS)
        registered = {e['file'] for e in manifest['examples']}
        self.assertEqual(registered, {str(p.relative_to(c.ROOT)) for p in (c.ROOT / 'hosted/v1').glob('*.example.json')})
        for example in manifest['examples']:
            with self.subTest(example=example['file']):
                c.validate(example['contract'], c.load_file(c.ROOT / example['file']))

    def test_valid_example(self):
        self.check()

    def test_fractional_nano_cost_rounds_up(self):
        usage = deepcopy(self.bundle['result']['usage'][0])
        usage.update(cost_decimal_usd='0.0000000001', cost_nano_usd=1)
        c.validate('HostedUsage', usage)
        usage['cost_nano_usd'] = 0
        with self.assertRaises(c.ContractError): c.validate('HostedUsage', usage)

    def test_negative_mutation_registry(self):
        cases = c.load_file(c.ROOT / 'hosted/v1/negative-cases.json')
        for case in cases:
            with self.subTest(case=case['name']):
                value = deepcopy(self.bundle)
                target = value
                for key in case['path'][:-1]: target = target[key]
                target[case['path'][-1]] = case['value']
                self.reject(value)

    def test_ttl_boundary_and_future(self):
        admission = deepcopy(self.bundle['admission'])
        for key, timestamp in [('key_checked_at','2026-11-16T11:59:00Z'), ('endpoint_checked_at','2026-11-16T11:00:00Z')]:
            admission[key] = timestamp
        c.validate('HostedAdmission', admission)
        for key, timestamp in [('key_checked_at','2026-11-16T11:58:59Z'), ('privacy_checked_at','2026-11-16T10:59:59Z'), ('endpoint_checked_at','2026-11-16T12:00:01Z')]:
            bad = deepcopy(admission); bad[key] = timestamp
            with self.assertRaises(c.ContractError): c.validate('HostedAdmission', bad)

    def test_exact_bound_accounts_all_fee_classes(self):
        config = deepcopy(self.bundle['config'])
        config['token_rates_nano_usd_per_million'] = dict(prompt=1,completion=1,reasoning=1,cache_read=1,cache_write=1)
        config['request_fee_nano_usd'] = 3
        self.assertEqual(h.call_bound(config), 4)
        config['token_rates_nano_usd_per_million']['reasoning'] = 9007199254740991
        with self.assertRaises(c.ContractError): c.validate('HostedConfig', config)

    def test_crash_before_journal_holds_grant(self):
        b = deepcopy(self.bundle)
        b['calls'] = []; b['trace']['records'] = []
        r = b['result']; r.update(usage=[], comparison_valid=False,trace_complete=False)
        r['agent_result']['status']='failed'; r['agent_result']['counts'].update(model_calls=0,tool_calls=0)
        g = b['ledger_after']['grants'][0]
        g.update(state='unknown',settled_nano_usd=0,outstanding_nano_usd=g['granted_nano_usd'],request_ids=[],generation_ids=[])
        self.check(b)
        g.update(state='settled',outstanding_nano_usd=0)
        self.reject(b)

    def test_lost_response_holds_entire_remaining_envelope(self):
        b = deepcopy(self.bundle); u=b['result']['usage'][0]
        u.update(status='unknown',error_kind='transport_unknown',cost_decimal_usd=None,cost_nano_usd=None,cost_missing_reason='response_lost')
        b['trace']['records'][-1]['phase']='unknown'
        b['result'].update(comparison_valid=False)
        b['result']['agent_result']['status']='failed'
        g=b['ledger_after']['grants'][0];g.update(state='unknown',settled_nano_usd=0,outstanding_nano_usd=g['granted_nano_usd'])
        self.check(b)
        g['outstanding_nano_usd'] = b['calls'][0]['reserved_nano_usd']
        self.reject(b)

    def test_capacity_rounds_down(self):
        admission = deepcopy(self.bundle['admission'])
        admission.update(key_effective_remaining_decimal_usd='0.0000827209', key_effective_remaining_nano_usd=82720)
        c.validate('HostedAdmission', admission)
        admission['key_effective_remaining_nano_usd'] = 82721
        with self.assertRaises(c.ContractError): c.validate('HostedAdmission', admission)

    def test_raw_key_capacity_exact_cap_and_ordering(self):
        admission = deepcopy(self.bundle['admission'])
        admission['key_limit_decimal_usd'] = '10.0000000001'
        with self.assertRaises(c.ContractError): c.validate('HostedAdmission', admission)
        admission.update(key_limit_decimal_usd='9.0000000001',key_limit_nano_usd=9000000000,
                         key_effective_remaining_decimal_usd='9.0000000002',key_effective_remaining_nano_usd=9000000000)
        with self.assertRaises(c.ContractError): c.validate('HostedAdmission', admission)
        admission['key_effective_remaining_decimal_usd'] = '9.0000000001'
        c.validate('HostedAdmission', admission)

    def test_missing_prefunding_rejected(self):
        b = deepcopy(self.bundle)
        b['ledger_reserved']['grants'] = []
        self.reject(b)

    def test_strict_numeric_cost_and_units(self):
        usage=deepcopy(self.bundle['result']['usage'][0])
        for invalid in ['1e-9','-0.1','0.0000000000000000001',0.1,'NaN']:
            usage['cost_decimal_usd']=invalid
            with self.assertRaises(c.ContractError): c.validate('HostedUsage',usage)


if __name__ == '__main__':
    unittest.main()
