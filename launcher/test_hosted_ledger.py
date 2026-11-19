"""Offline durability checks; temporary synthetic state only, no runtime."""
from copy import deepcopy
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
import unittest

from contracts.validate import canonical_hash, load_file
from launcher.hosted_ledger import HostedLedger, LedgerError

ROOT=Path(__file__).resolve().parents[1]/'contracts/hosted/v1'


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

    def test_complete_bundle_settlement_survives_reopen(self):
        bundle=load_file(ROOT/'bundle.example.json')
        with HostedLedger.create(self.root,key_ref=self.key) as ledger:
            ledger.reserve(self.config,self.admission)
            self.assertEqual(ledger.settle(bundle),bundle['ledger_after'])
            with self.assertRaises(LedgerError):ledger.settle(bundle)
        with HostedLedger.open(self.root,key_ref=self.key) as ledger:
            self.assertEqual(ledger.snapshot()['grants'][0]['settled_nano_usd'],220)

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
