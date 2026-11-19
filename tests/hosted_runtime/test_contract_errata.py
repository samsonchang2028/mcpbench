"""Independent BUG046/BUG048 checks, importing the frozen candidate from CWD."""
from copy import deepcopy
import os
from pathlib import Path
import tempfile
import unittest

from contracts import validate as c


class ContractErrataIndependent(unittest.TestCase):
    def setUp(self):
        self.bundle = c.load_file(c.ROOT / 'hosted/v1/bundle.example.json')

    def reject(self, name, value):
        with self.assertRaises(c.ContractError):
            c.validate(name, value)

    def output(self, launch):
        return next(m for m in launch['mounts'] if m['kind'] == 'directory')

    def model_retry(self):
        b = deepcopy(self.bundle)
        b['result']['usage'][0].update(status='failure', error_kind='transient')
        second = deepcopy(b['calls'][0])
        second.update(index=2, call_id='independent-model-2', request_id='independent-request-2',
                      retry_of=b['calls'][0]['request_id'], transient_retry=True,
                      reserved_at_ms=12, dispatch_at_ms=13)
        b['calls'].append(second)
        usage = deepcopy(self.bundle['result']['usage'][0])
        usage.update(call_id=second['call_id'], request_id=second['request_id'],
                     generation_id='independent-generation-2')
        b['result']['usage'].append(usage)
        for sequence, (phase, elapsed) in enumerate(
                [('reserved', 12), ('dispatched', 13), ('settled', 24)], 4):
            row = deepcopy(b['trace']['records'][0])
            row.update(sequence=sequence, phase=phase, elapsed_ms=elapsed,
                       call_id=second['call_id'], request_id=second['request_id'])
            b['trace']['records'].append(row)
        b['result']['task_elapsed_ms'] = 30
        b['result']['agent_result']['counts'].update(model_calls=2, retries=1)
        grant = b['ledger_after']['grants'][0]
        grant.update(settled_nano_usd=sum(u['cost_nano_usd'] for u in b['result']['usage']),
                     request_ids=[x['request_id'] for x in b['calls']],
                     generation_ids=[x['generation_id'] for x in b['result']['usage']])
        return b

    def test_import_origin_is_candidate(self):
        self.assertEqual(c.ROOT.resolve(), (Path.cwd() / 'contracts').resolve())

    def test_real_directory_stat_with_child_accepts_without_rewriting(self):
        with tempfile.TemporaryDirectory(prefix='mcpbench-errata-') as directory:
            child = Path(directory) / 'child'
            child.mkdir()
            observed = Path(directory).stat().st_nlink
            self.assertGreater(observed, 0)
            self.output(self.bundle['launch'])['link_count'] = observed
            c.validate('HostedLaunch', self.bundle['launch'])
            c.validate('HostedBundle', self.bundle)
            self.assertEqual(self.output(self.bundle['launch'])['link_count'], observed)

    def test_directory_positive_boundary_and_strict_invalid_counts(self):
        for count in (1, 2, 3, 9007199254740991):
            with self.subTest(accepted=count):
                launch = deepcopy(self.bundle['launch'])
                self.output(launch)['link_count'] = count
                c.validate('HostedLaunch', launch)
        for count in (0, -1, True, False, 2.0, '2', None, 9007199254740992):
            with self.subTest(rejected=count):
                launch = deepcopy(self.bundle['launch'])
                self.output(launch)['link_count'] = count
                self.reject('HostedLaunch', launch)

    def test_every_regular_mount_rejects_real_hardlink_count(self):
        with tempfile.TemporaryDirectory(prefix='mcpbench-errata-') as directory:
            first = Path(directory) / 'fictional-input'
            first.write_bytes(b'fictional fixture only')
            os.link(first, Path(directory) / 'alias')
            observed = first.stat().st_nlink
            self.assertEqual(observed, 2)
            files = [m for m in self.bundle['launch']['mounts'] if m['kind'] == 'file']
            self.assertEqual(len(files), 3)
            for mount in files:
                with self.subTest(target=mount['target']):
                    launch = deepcopy(self.bundle['launch'])
                    next(m for m in launch['mounts'] if m['target'] == mount['target'])['link_count'] = observed
                    self.reject('HostedLaunch', launch)
                    changed = deepcopy(self.bundle)
                    changed['launch'] = launch
                    self.reject('HostedBundle', changed)

    def test_directory_mount_restrictions_remain_enforced(self):
        for field, value in [('symlink', True), ('mode', 0o755), ('parent_mode', 0o755),
                             ('uid', 0), ('gid', 0), ('read_only', True), ('kind', 'file'),
                             ('source_ref', self.bundle['launch']['mounts'][0]['source_ref'])]:
            with self.subTest(field=field):
                launch = deepcopy(self.bundle['launch'])
                self.output(launch)[field] = value
                self.reject('HostedLaunch', launch)

    def test_global_tool_retry_changes_no_model_evidence_or_charge(self):
        evidence = deepcopy({k: self.bundle[k] for k in ('calls', 'trace', 'ledger_after')})
        usage = deepcopy(self.bundle['result']['usage'])
        self.bundle['result']['agent_result']['counts'].update(tool_calls=2, retries=1)
        c.validate('HostedBundle', self.bundle)
        self.assertEqual({k: self.bundle[k] for k in evidence}, evidence)
        self.assertEqual(self.bundle['result']['usage'], usage)

    def test_global_retry_invalid_types_and_over_cap_reject(self):
        for retries in (-1, 2, True, 1.0, '1'):
            with self.subTest(retries=retries):
                b = deepcopy(self.bundle)
                b['result']['agent_result']['counts']['retries'] = retries
                self.reject('HostedBundle', b)

    def test_model_retry_requires_global_one_and_combined_cap(self):
        b = self.model_retry()
        c.validate('HostedBundle', b)
        for retries in (0, 2):
            with self.subTest(retries=retries):
                bad = deepcopy(b)
                bad['result']['agent_result']['counts'].update(retries=retries, tool_calls=2)
                self.reject('HostedBundle', bad)

    def test_model_retry_payload_and_known_transient_policy_remain(self):
        b = self.model_retry()
        for field, value in [('payload_hash', 'f' * 64), ('retry_of', 'wrong-request')]:
            bad = deepcopy(b)
            bad['calls'][1][field] = value
            self.reject('HostedBundle', bad)
        bad = deepcopy(b)
        bad['result']['usage'][0]['error_kind'] = 'permanent'
        self.reject('HostedBundle', bad)
