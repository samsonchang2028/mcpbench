"""Offline durability checks; temporary synthetic state only, no runtime."""
from copy import deepcopy
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
import unittest

from contracts.validate import canonical_hash, load_file
from launcher.hosted_ledger import HostedLedger, LedgerError, VerifiedSettlement

ROOT=Path(__file__).resolve().parents[1]/'contracts/hosted/v1'


def fictional_verifier(bundle):
    """Test-only stand-in for T044 host-verified provider proof."""
    grant=bundle['ledger_after']['grants'][-1]
    return VerifiedSettlement(grant_id=grant['grant_id'],settled_nano_usd=grant['settled_nano_usd'],
                              request_ids=grant['request_ids'],generation_ids=grant['generation_ids'],proof_sha256='0'*64)


class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)/'ledger'
        self.config=load_file(ROOT/'config.example.json')
        self.admission=load_file(ROOT/'admission.example.json')
        self.key=self.admission['key_ref']

    def test_explicit_create_reserve_crash_reopen_holds(self):
        with HostedLedger.create(self.root,key_ref=self.key) as ledger:
            before,reserved,grant=ledger.reserve(self.config,self.admission)
            self.assertEqual(grant['outstanding_nano_usd'],82720)
            with self.assertRaises(LedgerError):HostedLedger.open(self.root,key_ref=self.key)
        with HostedLedger.open(self.root,key_ref=self.key) as ledger:
            self.assertEqual(ledger.snapshot(),reserved)
            admission=deepcopy(self.admission);admission.update(ledger_hash=canonical_hash(reserved),grant_id='next-grant',attempt_id='next-attempt')
            with self.assertRaises(LedgerError):ledger.reserve(self.config,admission)
        with self.assertRaises(LedgerError):HostedLedger.create(self.root,key_ref=self.key)

    def test_verified_bundle_settlement_survives_reopen(self):
        bundle=load_file(ROOT/'bundle.example.json')
        with HostedLedger.create(self.root,key_ref=self.key) as ledger:
            ledger.reserve(self.config,self.admission)
            self.assertEqual(ledger.settle(bundle,verifier=fictional_verifier),bundle['ledger_after'])
            with self.assertRaises(LedgerError):ledger.settle(bundle,verifier=fictional_verifier)
        with HostedLedger.open(self.root,key_ref=self.key) as ledger:
            self.assertEqual(ledger.snapshot()['grants'][0]['settled_nano_usd'],220)

    def test_agent_only_evidence_holds_full_grant_unknown(self):
        bundle=load_file(ROOT/'bundle.example.json')
        def mismatched(value):
            grant=value['ledger_after']['grants'][-1]
            return VerifiedSettlement(grant_id=grant['grant_id'],settled_nano_usd=grant['settled_nano_usd']+1,
                                      request_ids=grant['request_ids'],generation_ids=grant['generation_ids'],proof_sha256='0'*64)
        def raising(_):raise RuntimeError('synthetic verifier failure')
        for verifier in (None,mismatched,raising,lambda _:True):
            with self.subTest(verifier=verifier):
                root=Path(self.temp.name)/('ledger-'+str(id(verifier)))
                with HostedLedger.create(root,key_ref=self.key) as ledger:
                    _,reserved,_=ledger.reserve(self.config,self.admission)
                    after=ledger.settle(bundle) if verifier is None else ledger.settle(bundle,verifier=verifier)
                    grant=after['grants'][-1]
                    self.assertEqual(grant['state'],'unknown')
                    self.assertEqual((grant['settled_nano_usd'],grant['outstanding_nano_usd']),(0,grant['granted_nano_usd']))
                    self.assertEqual(grant['request_ids'],bundle['ledger_after']['grants'][-1]['request_ids'])
                    admission=deepcopy(self.admission);admission.update(ledger_hash=canonical_hash(after),grant_id='next-grant',attempt_id='next-attempt')
                    with self.assertRaises(LedgerError):ledger.reserve(self.config,admission)

    def test_held_grant_reconciles_only_with_matching_proof(self):
        bundle=load_file(ROOT/'bundle.example.json')
        with HostedLedger.create(self.root,key_ref=self.key) as ledger:
            ledger.reserve(self.config,self.admission)
            held=ledger.settle(bundle)  # no host proof inside the window
            self.assertEqual(held['grants'][-1]['state'],'unknown')
            grant=bundle['ledger_after']['grants'][-1]
            wrong=VerifiedSettlement(grant_id=grant['grant_id'],settled_nano_usd=grant['settled_nano_usd']+1,
                                     request_ids=grant['request_ids'],generation_ids=grant['generation_ids'],proof_sha256='0'*64)
            for proof in (None,True,wrong):
                with self.subTest(proof=proof),self.assertRaises(LedgerError):ledger.reconcile_held(bundle,proof)
            self.assertEqual(ledger.snapshot(),held)
            after=ledger.reconcile_held(bundle,fictional_verifier(bundle))
            self.assertEqual(after['grants'][-1],grant)
            self.assertEqual(after['sequence'],held['sequence']+1)
            with self.assertRaises(LedgerError):ledger.reconcile_held(bundle,fictional_verifier(bundle))
        with HostedLedger.open(self.root,key_ref=self.key) as ledger:
            self.assertEqual(ledger.snapshot()['grants'][-1]['state'],'settled')

    def test_lost_response_reconciles_within_grant_only(self):
        from launcher.hosted_ledger import held_snapshot
        with HostedLedger.create(self.root,key_ref=self.key) as ledger:
            _,reserved,_=ledger.reserve(self.config,self.admission)
            proposed=deepcopy(reserved);proposed['grants'][-1].update(request_ids=['request-lost'],generation_ids=[])
            held=held_snapshot(reserved,proposed);ledger._commit(held)  # a lost response: no generation id
            grant=held['grants'][-1]
            for args in ((grant['grant_id'],-1,'a'*64),(grant['grant_id'],grant['granted_nano_usd']+1,'a'*64),
                         ('other-grant',0,'a'*64),(grant['grant_id'],0,'short')):
                with self.subTest(args=args),self.assertRaises(LedgerError):ledger.reconcile_lost(*args)
            after=ledger.reconcile_lost(grant['grant_id'],0,'a'*64)
            self.assertEqual((after['grants'][-1]['state'],after['grants'][-1]['settled_nano_usd'],after['grants'][-1]['outstanding_nano_usd']),('settled',0,0))
            with self.assertRaises(LedgerError):ledger.reconcile_lost(grant['grant_id'],0,'a'*64)
        with HostedLedger.open(self.root,key_ref=self.key) as ledger:
            self.assertEqual(ledger.snapshot()['grants'][-1]['state'],'settled')

    def test_interrupted_lost_response_settles_reserved_grant_within_grant_only(self):
        # BUG-085: launcher killed after dispatch, before settlement; grant still 'reserved'.
        with HostedLedger.create(self.root,key_ref=self.key) as ledger:
            _,reserved,_=ledger.reserve(self.config,self.admission)
            grant=reserved['grants'][-1]
            with self.assertRaises(LedgerError):ledger.reconcile_lost(grant['grant_id'],5,'a'*64)  # needs the flag
            for args,kw in (((grant['grant_id'],grant['granted_nano_usd']+1,'a'*64),{}),
                            (('other-grant',5,'a'*64),{})):
                with self.subTest(args=args,kw=kw),self.assertRaises(LedgerError):
                    ledger.reconcile_lost(*args,interrupted=True,**kw)
            # Deadline-killed mixed attempt: caller-verified generations are allowed.
            after=ledger.reconcile_lost(grant['grant_id'],5,'a'*64,interrupted=True,verified_generations=True)
            self.assertEqual((after['grants'][-1]['state'],after['grants'][-1]['settled_nano_usd'],after['grants'][-1]['outstanding_nano_usd']),('settled',5,0))
            with self.assertRaises(LedgerError):ledger.reconcile_lost(grant['grant_id'],5,'a'*64,interrupted=True)

    def test_interrupted_flag_refuses_reserved_grant_with_request_ids(self):
        # Unreachable through the chain validator today; the method guard is defence in depth.
        with HostedLedger.create(self.root,key_ref=self.key) as ledger:
            _,reserved,_=ledger.reserve(self.config,self.admission)
            tampered=deepcopy(reserved);tampered['grants'][-1]['request_ids']=['request-1']
            ledger.snapshot=lambda:deepcopy(tampered)
            with self.assertRaises(LedgerError):
                ledger.reconcile_lost(tampered['grants'][-1]['grant_id'],0,'a'*64,interrupted=True)

    def test_interrupted_flag_refuses_held_unknown_grant(self):
        from launcher.hosted_ledger import held_snapshot
        with HostedLedger.create(self.root,key_ref=self.key) as ledger:
            _,reserved,_=ledger.reserve(self.config,self.admission)
            proposed=deepcopy(reserved);proposed['grants'][-1].update(request_ids=['request-lost'],generation_ids=[])
            held=held_snapshot(reserved,proposed);ledger._commit(held)
            with self.assertRaises(LedgerError):
                ledger.reconcile_lost(held['grants'][-1]['grant_id'],0,'a'*64,interrupted=True)

    def test_mixed_lost_response_requires_verified_generations(self):
        from launcher.hosted_ledger import held_snapshot
        with HostedLedger.create(self.root,key_ref=self.key) as ledger:
            _,reserved,_=ledger.reserve(self.config,self.admission)
            proposed=deepcopy(reserved);proposed['grants'][-1].update(request_ids=['request-1','request-lost'],generation_ids=['gen-1'])
            held=held_snapshot(reserved,proposed);ledger._commit(held)
            grant=held['grants'][-1]
            with self.assertRaises(LedgerError):ledger.reconcile_lost(grant['grant_id'],10,'a'*64)
            after=ledger.reconcile_lost(grant['grant_id'],10,'a'*64,verified_generations=True)
            self.assertEqual((after['grants'][-1]['state'],after['grants'][-1]['settled_nano_usd'],after['grants'][-1]['generation_ids']),('settled',10,['gen-1']))

    def test_verified_prefix_cache_skips_only_byte_identical_rows(self):
        # BUG-076: reopening re-validated every historical snapshot (quadratic).
        import launcher.hosted_ledger as module
        bundle=load_file(ROOT/'bundle.example.json')
        with HostedLedger.create(self.root,key_ref=self.key) as ledger:
            ledger.reserve(self.config,self.admission)
            after=ledger.settle(bundle,verifier=fictional_verifier)
        self.assertEqual((self.root/'verified.json').stat().st_mode&0o777,0o600)
        calls=[]
        original=module.validate
        module.validate=lambda name,value:(calls.append(name),original(name,value))[1]
        try:
            with HostedLedger.open(self.root,key_ref=self.key) as ledger:
                self.assertEqual(ledger.snapshot(),after)
        finally:
            module.validate=original
        self.assertEqual(calls,['HostedLedger'])  # only the row committed after the last snapshot
        db=sqlite3.connect(self.root/'ledger.sqlite')
        raw=db.execute('SELECT body FROM snapshots WHERE sequence=1').fetchone()[0]
        db.execute('UPDATE snapshots SET body=? WHERE sequence=1',(raw.replace(b'"sequence":1',b'"sequence": 1'),));db.commit();db.close()
        with self.assertRaises(LedgerError):HostedLedger.open(self.root,key_ref=self.key)

    def test_cache_removal_reverifies_and_corrupt_cache_fails_closed(self):
        with HostedLedger.create(self.root,key_ref=self.key) as ledger:
            _,reserved,_=ledger.reserve(self.config,self.admission)
        (self.root/'verified.json').unlink()
        with HostedLedger.open(self.root,key_ref=self.key) as ledger:
            self.assertEqual(ledger.snapshot(),reserved)
        self.assertTrue((self.root/'verified.json').exists())
        (self.root/'verified.json').write_bytes(b'{broken')
        with self.assertRaises(LedgerError):HostedLedger.open(self.root,key_ref=self.key)

    def test_unstarted_reservation_settles_at_zero_only_when_reserved(self):
        bundle=load_file(ROOT/'bundle.example.json')
        with HostedLedger.create(self.root,key_ref=self.key) as ledger:
            _,reserved,grant=ledger.reserve(self.config,self.admission)
            with self.assertRaises(LedgerError):ledger.reconcile_unstarted('other-grant','0'*64)
            after=ledger.reconcile_unstarted(grant['grant_id'],'0'*64)
            self.assertEqual((after['grants'][-1]['state'],after['grants'][-1]['settled_nano_usd']),('settled',0))
            with self.assertRaises(LedgerError):ledger.reconcile_unstarted(grant['grant_id'],'0'*64)
        root=Path(self.temp.name)/'settled-first'
        with HostedLedger.create(root,key_ref=self.key) as ledger:
            ledger.reserve(self.config,self.admission)
            ledger.settle(bundle)  # held unknown: unstarted path must refuse
            with self.assertRaises(LedgerError):ledger.reconcile_unstarted(grant['grant_id'],'0'*64)

    def test_plan_reservation_commits_nothing_until_commit(self):
        with HostedLedger.create(self.root,key_ref=self.key) as ledger:
            before,reserved,grant=ledger.plan_reservation(self.config,self.admission)
            self.assertEqual(ledger.snapshot(),before)
            altered=deepcopy(reserved);altered['grants'][-1]['granted_nano_usd']+=1
            with self.assertRaises(ValueError):ledger.commit_reservation(self.config,self.admission,altered)
            self.assertEqual(ledger.snapshot(),before)
            self.assertEqual(ledger.commit_reservation(self.config,self.admission,reserved),grant)
            self.assertEqual(ledger.snapshot(),reserved)

    def test_restore_database_or_delete_tip_blocks(self):
        with HostedLedger.create(self.root,key_ref=self.key) as ledger:
            saved=(self.root/'ledger.sqlite').read_bytes()
            ledger.reserve(self.config,self.admission)
        (self.root/'ledger.sqlite').write_bytes(saved)
        with self.assertRaises(LedgerError):HostedLedger.open(self.root,key_ref=self.key)
        (self.root/'tip.json').unlink()
        with self.assertRaises(LedgerError):HostedLedger.open(self.root,key_ref=self.key)

    def test_raw_fractional_excess_never_rounds_under_cap(self):
        with HostedLedger.create(self.root,key_ref=self.key) as ledger:
            self.admission['key_limit_decimal_usd']='10.0000000001'
            with self.assertRaises(ValueError):ledger.reserve(self.config,self.admission)
            self.assertEqual(ledger.snapshot()['sequence'],0)

    def test_key_identity_pinned(self):
        with HostedLedger.create(self.root,key_ref=self.key):pass
        with self.assertRaises(LedgerError):HostedLedger.open(self.root,key_ref='other-key')
