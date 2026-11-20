"""Independent offline lifetime-ledger checks against the candidate on PYTHONPATH.

All credential references are fictional. No external service is contacted; SQLite
is exercised solely through the host ledger's production public API in temp dirs.
"""
from copy import deepcopy
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from contracts.validate import canonical_hash, load_file
from launcher.hosted_ledger import HostedLedger, LedgerError, VerifiedSettlement


def fictional_verifier(bundle):
    """Test-only stand-in for T044's host-authenticated provider proof."""
    grant = bundle['ledger_after']['grants'][-1]
    return VerifiedSettlement(grant_id=grant['grant_id'], settled_nano_usd=grant['settled_nano_usd'],
                              request_ids=grant['request_ids'], generation_ids=grant['generation_ids'],
                              proof_sha256='0'*64)


class LedgerIndependent(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='mcpbench-fictional-ledger-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / 'ledger'
        self.bundle = load_file(Path('contracts/hosted/v1/bundle.example.json'))
        self.config = deepcopy(self.bundle['config'])
        self.admission = deepcopy(self.bundle['admission'])
        self.key_ref = self.admission['key_ref']

    def create(self):
        return HostedLedger.create(self.root, key_ref=self.key_ref)

    def reopen(self):
        return HostedLedger.open(self.root, key_ref=self.key_ref)

    def next_admission(self, snapshot):
        value = deepcopy(self.admission)
        value.update(run_id='run-fictional-next', attempt_id='attempt-fictional-next',
                     grant_id='grant-fictional-next', ledger_hash=canonical_hash(snapshot))
        return value

    def test_unverified_agent_evidence_holds_full_grant_unknown(self):
        with self.create() as ledger:
            _, _, grant = ledger.reserve(self.config, self.admission)
            after = ledger.settle(self.bundle)
            held = after['grants'][-1]
            self.assertEqual(held['state'], 'unknown')
            self.assertEqual(held['settled_nano_usd'], 0)
            self.assertEqual(held['outstanding_nano_usd'], grant['granted_nano_usd'])
        with self.reopen() as ledger:
            with self.assertRaises(LedgerError):
                ledger.reserve(self.config, self.next_admission(ledger.snapshot()))

    def test_initial_state_and_reservation_are_durable(self):
        with self.create() as ledger:
            self.assertEqual(ledger.snapshot(), self.bundle['ledger_before'])
            before, reserved, grant = ledger.reserve(self.config, self.admission)
            self.assertEqual(before, self.bundle['ledger_before'])
            self.assertEqual(reserved, self.bundle['ledger_reserved'])
            self.assertEqual(grant['outstanding_nano_usd'], self.admission['grant_nano_usd'])
            self.assertEqual(grant['settled_nano_usd'], 0)
        with self.reopen() as ledger:
            self.assertEqual(ledger.snapshot(), reserved)
            with self.assertRaises(LedgerError):
                ledger.reserve(self.config, self.next_admission(reserved))

    def test_authenticated_settlement_survives_reopen_without_resetting_spend(self):
        with self.create() as ledger:
            ledger.reserve(self.config, self.admission)
            after = ledger.settle(self.bundle, verifier=fictional_verifier)
            self.assertEqual(after, self.bundle['ledger_after'])
        with self.reopen() as ledger:
            snapshot = ledger.snapshot()
            self.assertEqual(snapshot, after)
            self.assertGreater(snapshot['grants'][0]['settled_nano_usd'], 0)
            admission = self.next_admission(snapshot)
            _, reserved, _ = ledger.reserve(self.config, admission)
            self.assertEqual(reserved['grants'][0], snapshot['grants'][0])
            self.assertEqual(reserved['sequence'], snapshot['sequence']+1)

    def test_replayed_attempt_cannot_reuse_money_or_identity(self):
        with self.create() as ledger:
            ledger.reserve(self.config, self.admission)
            after = ledger.settle(self.bundle)
            replay = deepcopy(self.admission)
            replay['ledger_hash'] = canonical_hash(after)
            with self.assertRaises(LedgerError):
                ledger.reserve(self.config, replay)
            self.assertEqual(ledger.snapshot(), after)

    def test_incomplete_or_forged_settlement_cannot_release_hold(self):
        with self.create() as ledger:
            _, reserved, _ = ledger.reserve(self.config, self.admission)
            for key in ('result', 'calls', 'trace', 'invocation'):
                with self.subTest(missing=key):
                    damaged = deepcopy(self.bundle)
                    damaged.pop(key)
                    with self.assertRaises(ValueError):
                        ledger.settle(damaged)
                    self.assertEqual(ledger.snapshot(), reserved)
            forged = deepcopy(self.bundle)
            forged['ledger_after']['grants'][-1]['settled_nano_usd'] = 0
            with self.assertRaises(ValueError):
                ledger.settle(forged)
            self.assertEqual(ledger.snapshot(), reserved)

    def test_duplicate_provisioning_never_resets_existing_ledger(self):
        with self.create() as ledger:
            initial = ledger.snapshot()
        with self.assertRaises((LedgerError, FileExistsError)):
            self.create()
        with self.reopen() as ledger:
            self.assertEqual(ledger.snapshot(), initial)

    def test_missing_state_is_rejected_without_initializing(self):
        with self.assertRaises(LedgerError):
            self.reopen()
        self.assertFalse(self.root.exists(), 'recovery must not create missing ledger state')

    def test_missing_or_corrupt_tip_never_releases_reservation(self):
        for damage in ('missing', 'corrupt'):
            with self.subTest(damage=damage):
                if self.root.exists():
                    shutil.rmtree(self.root)
                with self.create() as ledger:
                    ledger.reserve(self.config, self.admission)
                tip = self.root / 'tip.json'
                if damage == 'missing':
                    tip.unlink()
                else:
                    tip.write_bytes(b'{broken')
                with self.assertRaises(LedgerError):
                    self.reopen()

    def test_database_rollback_and_tip_rollback_fail_closed(self):
        with self.create() as ledger:
            old_db = (self.root/'ledger.sqlite').read_bytes()
            old_tip = (self.root/'tip.json').read_bytes()
            ledger.reserve(self.config, self.admission)
        new_db = (self.root/'ledger.sqlite').read_bytes()
        new_tip = (self.root/'tip.json').read_bytes()
        for db, tip in ((old_db, new_tip), (new_db, old_tip)):
            with self.subTest(db_rolled_back=db == old_db):
                (self.root/'ledger.sqlite').write_bytes(db)
                (self.root/'tip.json').write_bytes(tip)
                with self.assertRaises(LedgerError):
                    self.reopen()

    def test_wrong_key_reference_cannot_reopen_tranche(self):
        with self.create():
            pass
        with self.assertRaises(LedgerError):
            HostedLedger.open(self.root, key_ref='fictional-other-key-reference')

    def test_separate_process_cannot_admit_during_owned_session(self):
        program = '''import sys
from launcher.hosted_ledger import HostedLedger, LedgerError
try:
    with HostedLedger.open(sys.argv[1], key_ref=sys.argv[2]): pass
except LedgerError:
    sys.exit(37)
sys.exit(0)
'''
        with self.create() as ledger:
            _, reserved, _ = ledger.reserve(self.config, self.admission)
            result = subprocess.run([sys.executable, '-c', program, str(self.root), self.key_ref],
                                    capture_output=True, timeout=10, check=False,
                                    env=dict(os.environ, PYTHONDONTWRITEBYTECODE='1'))
            self.assertEqual(result.returncode, 37, result.stderr.decode())
            self.assertEqual(ledger.snapshot(), reserved)

    def test_capacity_and_raw_decimal_rejection_are_atomic(self):
        mutations = [
            {'key_limit_decimal_usd': '10.000000000000000001'},
            {'key_effective_remaining_decimal_usd': '10.000000000000000001'},
            {'key_effective_remaining_decimal_usd': '0.000000001',
             'key_effective_remaining_nano_usd': 1},
            {'grant_nano_usd': self.admission['grant_nano_usd']-1},
        ]
        with self.create() as ledger:
            before = ledger.snapshot()
            for mutation in mutations:
                with self.subTest(fields=list(mutation)):
                    admission = dict(self.admission, **mutation)
                    with self.assertRaises(ValueError):
                        ledger.reserve(self.config, admission)
                    self.assertEqual(ledger.snapshot(), before)

    def test_lifetime_spend_reduces_capacity_for_next_attempt(self):
        with self.create() as ledger:
            ledger.reserve(self.config,self.admission)
            after=ledger.settle(self.bundle)
            admission=self.next_admission(after)
            admission['grant_nano_usd']=10_000_000_000
            with self.assertRaises(LedgerError):
                ledger.reserve(self.config,admission)
            self.assertEqual(ledger.snapshot(),after)

    def test_concurrent_processes_can_commit_only_one_reservation(self):
        program = """import sys
from pathlib import Path
from contracts.validate import load_file
from launcher.hosted_ledger import HostedLedger, LedgerError
config=load_file(Path('contracts/hosted/v1/config.example.json'))
admission=load_file(Path('contracts/hosted/v1/admission.example.json'))
sys.stdin.readline()
try:
    with HostedLedger.open(sys.argv[1],key_ref=sys.argv[2]) as ledger:
        ledger.reserve(config,admission)
except LedgerError:
    sys.exit(37)
sys.exit(0)
"""
        with self.create(): pass
        children=[subprocess.Popen([sys.executable,'-c',program,str(self.root),self.key_ref],
                    stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                    env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1')) for _ in range(2)]
        try:
            for child in children:
                child.stdin.write(b'go\n');child.stdin.flush()
            outcomes=[child.communicate(timeout=10) for child in children]
            self.assertEqual(sorted(child.returncode for child in children),[0,37],outcomes)
            with self.reopen() as ledger:
                snapshot=ledger.snapshot()
                self.assertEqual(len(snapshot['grants']),1)
                self.assertEqual(snapshot['sequence'],1)
                self.assertEqual(snapshot['grants'][0]['outstanding_nano_usd'],self.admission['grant_nano_usd'])
        finally:
            for child in children:
                if child.poll() is None:
                    child.kill();child.communicate()

    def test_disk_files_are_private_and_single_linked(self):
        with self.create() as ledger:
            ledger.reserve(self.config, self.admission)
        self.assertEqual(self.root.stat().st_mode & 0o777, 0o700)
        for name in ('lock', 'ledger.sqlite', 'tip.json'):
            info = (self.root/name).lstat()
            self.assertEqual(info.st_mode & 0o777, 0o600)
            self.assertEqual(info.st_nlink, 1)


if __name__ == '__main__':
    unittest.main()
