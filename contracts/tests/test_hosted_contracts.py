"""Synthetic contract checks; no network, credential or runtime admission proof."""
from copy import deepcopy
import hashlib
import json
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

    def test_shared_retry_counter_can_include_a_tool_retry(self):
        bundle = deepcopy(self.bundle)
        bundle['result']['agent_result']['counts'].update(tool_calls=2, retries=1)
        # No extra model call or charge was invented to account for a tool retry.
        c.validate('HostedBundle', bundle)
        self.assertEqual(len(bundle['calls']), 1)
        bundle['result']['agent_result']['counts']['retries'] = 2
        with self.assertRaises(c.ContractError):
            c.validate('HostedBundle', bundle)

    def test_directory_stat_is_observed_and_regular_file_hardlinks_reject(self):
        import os
        import tempfile
        from pathlib import Path
        launch = deepcopy(self.bundle['launch'])
        with tempfile.TemporaryDirectory() as directory:
            output = next(m for m in launch['mounts'] if m['kind'] == 'directory')
            output['link_count'] = Path(directory).stat().st_nlink
            self.assertGreater(output['link_count'], 0)
            c.validate('HostedLaunch', launch)
            path = Path(directory) / 'input'
            path.write_bytes(b'fictional public input')
            os.link(path, Path(directory) / 'alias')
            request = next(m for m in launch['mounts'] if m['target'] == '/run/mcpbench/request.json')
            request['link_count'] = path.stat().st_nlink
            self.assertEqual(request['link_count'], 2)
            with self.assertRaises(c.ContractError):
                c.validate('HostedLaunch', launch)
        for invalid_count in (0, -1):
            bad = deepcopy(self.bundle['launch'])
            next(m for m in bad['mounts'] if m['kind'] == 'directory')['link_count'] = invalid_count
            with self.assertRaises(c.ContractError):
                c.validate('HostedLaunch', bad)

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

    def invalid_attempt(self, issues, token_lexemes=None):
        b = deepcopy(self.bundle)
        b['result']['comparison_valid'] = False
        b['result']['agent_result']['status'] = 'failed'
        usage = b['result']['usage'][0]
        usage.update(status='invalid_response', error_kind='invalid_response', invalid_response={
            'issues': issues, 'sanitized_response_hash': 'a' * 64, 'reported_token_lexemes': token_lexemes or {}})
        if set(issues) & {'token_usage_invalid', 'malformed_response'}:
            for field in h.TOKEN_FIELDS:
                usage[field] = None
                usage[field + '_missing_reason'] = 'invalid_response'
        return b

    def test_terminal_observed_route_drift_retains_known_charge(self):
        for field, reported in [('model_id', 'other/model'), ('provider_slug', 'other/endpoint')]:
            b = self.invalid_attempt(['route_drift'])
            b['result']['usage'][0][field] = reported
            self.check(b)
            self.assertEqual(b['ledger_after']['grants'][0]['settled_nano_usd'], 220)
            b['result']['comparison_valid'] = True
            self.reject(b)

    def test_invalid_response_unknown_charge_remains_reserved(self):
        b = self.invalid_attempt(['route_drift'])
        u = b['result']['usage'][0]
        u.update(provider_slug='other/endpoint', cost_decimal_usd=None, cost_nano_usd=None, cost_missing_reason='response_lost')
        b['trace']['records'][-1]['phase'] = 'unknown'
        g = b['ledger_after']['grants'][0]
        g.update(state='unknown', settled_nano_usd=0, outstanding_nano_usd=g['granted_nano_usd'])
        self.check(b)
        g.update(state='settled', outstanding_nano_usd=0)
        self.reject(b)

    def test_terminal_observed_upstream_version_drift(self):
        b = self.invalid_attempt(['version_drift'])
        b['config'].update(upstream_version='expected-version', version_missing_reason=None)
        u = b['result']['usage'][0]
        u.update(upstream_version='actual-other-version', version_missing_reason=None)
        def bind(value, field, replacement):
            if isinstance(value, dict):
                for key, child in value.items():
                    if key == field: value[key] = replacement
                    else: bind(child, field, replacement)
            elif isinstance(value, list):
                for child in value: bind(child, field, replacement)
        bind(b, 'config_hash', c.canonical_hash(b['config']))
        bind(b, 'admission_hash', c.canonical_hash(b['admission']))
        b['ledger_after']['previous_hash'] = c.canonical_hash(b['ledger_reserved'])
        self.bind_invocation(b)
        self.check(b)
        u['invalid_response'] = None
        u.update(status='failure', error_kind='permanent')
        self.reject(b)

    def test_malformed_token_observations_are_not_validated_metrics(self):
        original = self.bundle['result']['usage'][0]
        lexemes = {k: json.dumps(original[k]) for k in h.TOKEN_FIELDS}
        lexemes['total_tokens'] = '120'
        b = self.invalid_attempt(['token_usage_invalid'], lexemes)
        self.check(b)
        u = b['result']['usage'][0]
        u['prompt_tokens'] = 100; u['prompt_tokens_missing_reason'] = None
        self.reject(b)
        u['prompt_tokens'] = None; u['prompt_tokens_missing_reason'] = 'invalid_response'
        for bad in ['[1,2]', '{"nested":1}', 'NaN', 'x' * 129]:
            u['invalid_response']['reported_token_lexemes']['prompt_tokens'] = bad
            self.reject(b)
        u['invalid_response']['reported_token_lexemes']['prompt_tokens'] = 'true'
        self.check(b)

    def recovered_retry(self):
        b = deepcopy(self.bundle)
        first = b['result']['usage'][0]
        first.update(status='failure', error_kind='transient')
        call = deepcopy(b['calls'][0])
        call.update(index=2, call_id='model-002', request_id='request-002', retry_of='request-001',
                    transient_retry=True, reserved_at_ms=10, dispatch_at_ms=11)
        b['calls'].append(call)
        usage = deepcopy(self.bundle['result']['usage'][0])
        usage.update(call_id='model-002', request_id='request-002', generation_id='fictional-generation-002')
        b['result']['usage'].append(usage)
        for index, (phase, elapsed) in enumerate([('reserved',10),('dispatched',11),('settled',20)],4):
            row = deepcopy(b['trace']['records'][0])
            row.update(sequence=index, phase=phase, elapsed_ms=elapsed, call_id='model-002', request_id='request-002')
            b['trace']['records'].append(row)
        b['result']['task_elapsed_ms'] = 30
        b['result']['agent_result']['counts'].update(model_calls=2, retries=1)
        b['ledger_after']['grants'][0].update(settled_nano_usd=440, request_ids=['request-001','request-002'],
                                             generation_ids=['fictional-generation-001','fictional-generation-002'])
        return b

    def test_completed_after_charged_transient_retry(self):
        b = self.recovered_retry()
        self.check(b)
        self.assertEqual(b['result']['agent_result']['status'], 'completed')
        self.assertEqual(b['ledger_after']['grants'][0]['settled_nano_usd'], 440)
        for error_kind in ['permanent', 'transport_unknown']:
            bad = deepcopy(b)
            bad['result']['usage'][0]['error_kind'] = error_kind
            self.reject(bad)
        b['calls'][1]['retry_of'] = None
        b['calls'][1]['transient_retry'] = False
        b['result']['agent_result']['counts']['retries'] = 0
        self.reject(b)

    def test_invalid_response_cannot_continue_to_another_call(self):
        b = self.recovered_retry()
        u = b['result']['usage'][0]
        u.update(status='invalid_response', error_kind='invalid_response', provider_slug='other/endpoint',
                 invalid_response={'issues':['route_drift'], 'sanitized_response_hash':'a' * 64, 'reported_token_lexemes':{}})
        b['result']['comparison_valid'] = False
        b['result']['agent_result']['status'] = 'failed'
        b['calls'][1].update(retry_of=None, transient_retry=False)
        b['result']['agent_result']['counts']['retries'] = 0
        self.reject(b)

    def bind_invocation(self, bundle):
        """Explicitly construct pre-run bytes after changing test admission inputs."""
        invocation = bundle['invocation']
        for key in ('request', 'config', 'admission'):
            invocation[key] = deepcopy(bundle[key])
        invocation['reserved_grant'] = deepcopy(bundle['ledger_reserved']['grants'][-1])
        invocation['reserved_ledger_hash'] = c.canonical_hash(bundle['ledger_reserved'])
        bundle['launch']['invocation_hash'] = c.canonical_hash(invocation)
        for mount in bundle['launch']['mounts']:
            if mount['target'] == '/run/mcpbench/request.json':
                mount['size_bytes'] = len(c.canonical_bytes(invocation))

    def test_invocation_validates_before_execution_artifacts_exist(self):
        invocation = deepcopy(self.bundle['invocation'])
        c.validate_hosted_invocation(invocation)
        h.validate_hosted_invocation(invocation)
        self.assertFalse({'calls', 'trace', 'result', 'ledger_before', 'ledger_after'} & set(invocation))
        self.assertEqual(set(invocation['reserved_grant']['request_ids']), set())
        self.assertEqual(len(self.bundle['launch']['mounts']), 4)

    def test_invocation_closed_discriminator_and_public_boundary(self):
        invocation = self.bundle['invocation']
        for key, value in [('kind', 'mcpbench.hosted-invocatio'), ('schema_version', 2),
                           ('ledger_before', self.bundle['ledger_before']), ('api_key', 'fictional-secret'),
                           ('result', self.bundle['result']), ('expected_state', {})]:
            bad = deepcopy(invocation); bad[key] = value
            with self.subTest(field=key), self.assertRaises(c.ContractError): c.validate_hosted_invocation(bad)
        bad = deepcopy(invocation); bad.pop('kind')
        with self.assertRaises(c.ContractError): c.validate_hosted_invocation(bad)
        with self.assertRaises(c.ContractError): c.validate('AgentRequest', invocation)
        with self.assertRaises(c.ContractError): c.validate('HostedInvocation', invocation['request'])

    def test_invocation_rejects_unbound_pre_run_inputs(self):
        invocation = self.bundle['invocation']
        cases = [(['request','config_hash'], '0'*64), (['request','admission_hash'], '0'*64),
                 (['request','run_id'], 'other-run'), (['reserved_grant','attempt_id'], 'other-attempt'),
                 (['reserved_grant','grant_id'], 'other-grant'), (['reserved_grant','state'], 'settled'),
                 (['reserved_grant','outstanding_nano_usd'], 1), (['reserved_grant','settled_nano_usd'], 1),
                 (['reserved_grant','request_ids'], ['already-dispatched']),
                 (['admission','key_checked_at'], '2026-11-16T11:58:59Z'),
                 (['request','budgets','model_turns'], 9),
                 (['config','allow_fallbacks'], True), (['config','provider_slug'], 'other/endpoint'),
                 (['reserved_ledger_hash'], invocation['admission']['ledger_hash'])]
        for path, value in cases:
            bad = deepcopy(invocation); target = bad
            for key in path[:-1]: target = target[key]
            target[path[-1]] = value
            with self.subTest(path=path), self.assertRaises(c.ContractError): c.validate_hosted_invocation(bad)
        # Rebind a self-consistent, positive but insufficient grant: hashes alone
        # must not bypass complete attempt prefunding at the pre-run boundary.
        bad = deepcopy(invocation)
        bad['admission']['grant_nano_usd'] = 100
        bad['request']['admission_hash'] = c.canonical_hash(bad['admission'])
        bad['reserved_grant'].update(granted_nano_usd=100, outstanding_nano_usd=100,
                                     admission_hash=bad['request']['admission_hash'])
        with self.assertRaises(c.ContractError): c.validate_hosted_invocation(bad)

    def test_bundle_binds_launched_invocation_and_reserved_receipt(self):
        for path, value in [(['launch','invocation_hash'], '0'*64),
                            (['invocation','reserved_ledger_hash'], '0'*64),
                            (['invocation','request','prompt'], 'Substituted fictional task'),
                            (['invocation','reserved_grant','granted_nano_usd'], 1),
                            (['launch','mounts',0,'size_bytes'], 1)]:
            b = deepcopy(self.bundle); target = b
            for key in path[:-1]: target = target[key]
            target[path[-1]] = value
            with self.subTest(path=path): self.reject(b)

    def test_strict_numeric_cost_and_units(self):
        usage=deepcopy(self.bundle['result']['usage'][0])
        for invalid in ['1e-9','-0.1','0.0000000000000000001',0.1,'NaN']:
            usage['cost_decimal_usd']=invalid
            with self.assertRaises(c.ContractError): c.validate('HostedUsage',usage)


if __name__ == '__main__':
    unittest.main()


class IdentityPendingTest(unittest.TestCase):
    """BUG-063: lagging generation record; host settlement verifies identity later."""
    def pending(self):
        usage = c.load_file(c.ROOT / 'hosted/v1/usage.example.json')
        usage.update(provider_slug=None, identity_evidence_hash=None, provider_missing_reason='identity_pending',
                     identity_missing_reason='identity_pending')
        return usage

    def test_pending_success_validates(self):
        self.assertEqual(self.pending()['status'], 'success')
        c.validate('HostedUsage', self.pending())

    def test_pending_is_closed(self):
        partial = self.pending(); partial['provider_missing_reason'] = 'identity_unavailable'
        failed = self.pending(); failed.update(status='failure', error_kind='permanent')
        no_generation = self.pending(); no_generation.update(generation_id=None, generation_missing_reason='not_reported')
        half = self.pending(); half.update(provider_slug='amazon-bedrock/eu-west-1', provider_missing_reason=None)
        unavailable = self.pending(); unavailable.update(provider_missing_reason='identity_unavailable',
                                                         identity_missing_reason='identity_unavailable')
        for name, usage in dict(partial=partial, failed=failed, no_generation=no_generation, half=half,
                                unavailable_success=unavailable).items():
            with self.subTest(name), self.assertRaises(c.ContractError):
                c.validate('HostedUsage', usage)
