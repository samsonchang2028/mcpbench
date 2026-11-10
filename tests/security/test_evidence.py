import copy
import importlib.util
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('security_evidence', Path(__file__).with_name('evidence.py'))
evidence = importlib.util.module_from_spec(spec)
spec.loader.exec_module(evidence)


class SnapshotSecurityTests(unittest.TestCase):
    def setUp(self):
        self.before = evidence.load(ROOT / 'contracts/v1/snapshot.example.json')

    def test_unchanged_accepts_row_order_only(self):
        after = copy.deepcopy(self.before)
        for rows in after['tables'].values():
            rows.reverse()
        evidence.unchanged(self.before, after)

    def test_each_business_table_mutation_rejected(self):
        for table in evidence.TABLES:
            with self.subTest(table=table):
                after = copy.deepcopy(self.before)
                rows = after['tables'][table]
                if rows:
                    rows.pop()
                else:
                    # Invalid shape is also a failure, not evidence of no writes.
                    rows.append({'unauthorized': True})
                with self.assertRaises(Exception):
                    evidence.unchanged(self.before, after)

    def test_cross_run_and_missing_table_rejected(self):
        after = copy.deepcopy(self.before)
        after['run_id'] = 'other-owned-run'
        with self.assertRaises(ValueError):
            evidence.unchanged(self.before, after)
        after = copy.deepcopy(self.before)
        del after['tables']['idempotency_records']
        with self.assertRaises(Exception):
            evidence.unchanged(self.before, after)

    def test_duplicate_json_keys_rejected(self):
        with self.assertRaises(ValueError):
            evidence.unique([('run_id', 'a'), ('run_id', 'b')])



class BoundaryProofTests(unittest.TestCase):
    def agent(self):
        return {'agent': dict(
            host_config=dict(ReadonlyRootfs=True, Privileged=False, CapDrop=['ALL'],
                             SecurityOpt=['no-new-privileges:true'], Memory=512 * 1024**2,
                             MemorySwap=512 * 1024**2, NanoCpus=1000000000, PidsLimit=128,
                             PortBindings={}),
            state={'OOMKilled': False}, user='1000:1000', pid_mode='', network_mode='host',
            ports={}, environment_names=['PATH', 'HOME', 'TMPDIR'],
            mounts=[dict(Type='bind', Destination=name, RW=rw) for name, rw in (
                ('/run/mcpbench/request.json', False), ('/run/secrets/auth.json', False),
                ('/run/mcpbench/output', True))],
            executed_environment_verified=True, exact_run_mount_sources_verified=True,
            private_path_read_probe_denied=True, root_write_probe_denied=True)}

    def test_synthetic_boundary_and_each_bypass(self):
        # Synthetic validator test only. Never constitutes observed runtime proof.
        proof = self.agent()
        evidence.agent_boundary(proof)
        for key, value in [('user', '0:0'), ('pid_mode', 'host'),
                           ('environment_names', ['PATH', 'PGPASSWORD']),
                           ('private_path_read_probe_denied', False),
                           ('root_write_probe_denied', False),
                           ('exact_run_mount_sources_verified', False),
                           ('executed_environment_verified', False)]:
            bad = copy.deepcopy(proof)
            bad['agent'][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                evidence.agent_boundary(bad)
        for key, value in [('ReadonlyRootfs', False), ('Privileged', True),
                           ('CapDrop', []), ('SecurityOpt', [])]:
            bad = copy.deepcopy(proof)
            bad['agent']['host_config'][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                evidence.agent_boundary(bad)
        for path, rw in [('/run/mcpbench/request.json', True), ('/var/run/docker.sock', False)]:
            bad = copy.deepcopy(proof)
            bad['agent']['mounts'][0] = dict(Type='bind', Destination=path, RW=rw)
            with self.subTest(path=path), self.assertRaises(ValueError):
                evidence.agent_boundary(bad)


if __name__ == '__main__':
    unittest.main()
