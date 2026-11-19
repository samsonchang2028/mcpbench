"""Host-only exact lifetime accounting; never mount this directory into a child.

The separately fsynced tip detects database restore/rollback. A crash between DB
commit and tip publication deliberately blocks reopening. An administrator able
to restore *both* trusted files can defeat local rollback detection: the dedicated
provider lifetime key limit is an independent required safeguard.
"""
from copy import deepcopy
import fcntl
import os
from pathlib import Path
import sqlite3
import stat

from contracts.validate import canonical_bytes, canonical_hash, load_bytes, validate
from contracts.hosted_validate import call_bound
from eval.runner.artifacts import Artifacts

LIMIT = 10_000_000_000
TRANCHE = 'mcpbench-hosted-initial-10usd'


class LedgerError(ValueError):
    pass


def _require(ok):
    if not ok:
        raise LedgerError('hosted_ledger_unavailable')


class HostedLedger:
    """Exclusive lifetime session. Explicit create is provisioning, never recovery.

    open(root,key_ref=...) does not initialize missing storage. Hold this context
    through reserve, agent execution and settle. Failed/missing evidence leaves
    the reserved grant intact and blocks all later admissions.
    """
    @classmethod
    def create(cls, root, *, key_ref):
        root = Path(root).absolute()
        instance = cls.__new__(cls)
        instance.root, instance.key_ref = root, key_ref
        instance.db = instance.lock = None
        try:
            root.mkdir(mode=0o700)  # never silently reset a tranche
            Artifacts(root)
            instance._lock(create=True)
            fd = os.open(root/'ledger.sqlite', os.O_RDWR|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW, 0o600)
            os.close(fd)
            instance.db = sqlite3.connect(root/'ledger.sqlite', isolation_level=None)
            instance._pragmas()
            instance.db.execute('CREATE TABLE snapshots (sequence INTEGER PRIMARY KEY, hash TEXT UNIQUE NOT NULL, body BLOB NOT NULL)')
            initial = dict(schema_version=1, tranche_id=TRANCHE, currency='USD', unit='nanoUSD',
                           limit_nano_usd=LIMIT, sequence=0, previous_hash=None, grants=[])
            instance._commit(initial)
            return instance
        except BaseException:
            instance.close()
            raise LedgerError('hosted_ledger_provision_failed') from None

    @classmethod
    def open(cls, root, *, key_ref):
        instance = cls.__new__(cls)
        instance.root, instance.key_ref = Path(root).absolute(), key_ref
        instance.db = instance.lock = None
        try:
            Artifacts(instance.root)
            instance._lock(create=False)
            instance._file('ledger.sqlite')
            instance._file('tip.json')
            instance.db = sqlite3.connect(f'file:{instance.root}/ledger.sqlite?mode=rw', uri=True, isolation_level=None)
            instance._pragmas()
            instance.snapshot()
            return instance
        except BaseException:
            instance.close()
            raise LedgerError('hosted_ledger_unavailable') from None

    def _file(self, name):
        info = (self.root/name).lstat()
        _require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and
                 stat.S_IMODE(info.st_mode) == 0o600 and info.st_nlink == 1)

    def _lock(self, *, create):
        flags = os.O_RDWR|os.O_NOFOLLOW|os.O_NONBLOCK
        if create:
            flags |= os.O_CREAT|os.O_EXCL
        self.lock = os.open(self.root/'lock', flags, 0o600)
        self._file('lock')
        fcntl.flock(self.lock, fcntl.LOCK_EX|fcntl.LOCK_NB)
        os.fsync(self.lock)

    def _pragmas(self):
        self.db.execute('PRAGMA journal_mode=DELETE')
        self.db.execute('PRAGMA synchronous=FULL')
        self.db.execute('PRAGMA busy_timeout=0')
        _require(self.db.execute('PRAGMA integrity_check').fetchone() == ('ok',))

    def snapshot(self):
        _require(self.db is not None)
        tip = load_bytes((self.root/'tip.json').read_bytes())
        _require(set(tip) == {'key_ref','tranche_id','sequence','hash'} and tip['key_ref'] == self.key_ref and tip['tranche_id'] == TRANCHE)
        previous = None
        rows = self.db.execute('SELECT sequence,hash,body FROM snapshots ORDER BY sequence')
        latest = None
        for sequence, digest, raw in rows:
            value = load_bytes(raw)
            validate('HostedLedger', value)
            _require(sequence == value['sequence'] == (0 if previous is None else previous['sequence']+1))
            _require(value['tranche_id'] == TRANCHE and digest == canonical_hash(value))
            _require(value['previous_hash'] == (None if previous is None else canonical_hash(previous)))
            if previous is not None:
                old, new = previous['grants'], value['grants']
                _require(len(new) in {len(old),len(old)+1})
                _require(new[:max(0,len(old)-1)] == old[:max(0,len(old)-1)])
                if len(new) > len(old):
                    _require(new[:-1] == old and all(g['state']=='settled' for g in old) and new[-1]['state']=='reserved')
                else:
                    _require(bool(old) and old[-1]['state']=='reserved' and new[-1]['state'] in {'settled','unknown'})
            previous = latest = value
        _require(latest is not None and tip['sequence'] == latest['sequence'] and tip['hash'] == canonical_hash(latest))
        return deepcopy(latest)

    def _commit(self, value):
        validate('HostedLedger', value)
        digest = canonical_hash(value)
        self.db.execute('BEGIN IMMEDIATE')
        try:
            self.db.execute('INSERT INTO snapshots VALUES(?,?,?)', (value['sequence'],digest,canonical_bytes(value)))
            self.db.execute('COMMIT')
        except BaseException:
            self.db.execute('ROLLBACK')
            raise
        self._file('ledger.sqlite')
        fd = os.open(self.root/'ledger.sqlite', os.O_RDONLY|os.O_NOFOLLOW)
        try: os.fsync(fd)
        finally: os.close(fd)
        raw = canonical_bytes(dict(key_ref=self.key_ref,tranche_id=TRANCHE,sequence=value['sequence'],hash=digest))
        temporary = self.root/'.tip-next'
        fd = os.open(temporary, os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd,'wb') as stream:
            stream.write(raw); stream.flush(); os.fsync(stream.fileno())
        os.replace(temporary,self.root/'tip.json')
        fd = os.open(self.root,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try: os.fsync(fd)
        finally: os.close(fd)

    def reserve(self, config, admission):
        validate('HostedConfig',config); validate('HostedAdmission',admission)
        before = self.snapshot()
        _require(admission['key_ref'] == self.key_ref and admission['ledger_hash'] == canonical_hash(before))
        _require(admission['config_hash'] == canonical_hash(config))
        _require(all(config[k] == admission[k] for k in ('endpoint_evidence_hash','privacy_evidence_hash','compatibility_evidence_hash')))
        _require(all(g['state']=='settled' for g in before['grants']))
        _require(not any(g['grant_id']==admission['grant_id'] or (g['run_id'],g['attempt_id'])==(admission['run_id'],admission['attempt_id']) for g in before['grants']))
        amount = admission['grant_nano_usd']
        spent = sum(g['settled_nano_usd'] for g in before['grants'])
        _require(amount >= config['model_requests']*call_bound(config))
        _require(spent+amount <= min(LIMIT,admission['key_limit_nano_usd']) and amount <= admission['key_effective_remaining_nano_usd'])
        grant = {k: admission[k] for k in ('run_id','attempt_id','config_hash','grant_id')}
        grant.update(admission_hash=canonical_hash(admission),granted_nano_usd=amount,settled_nano_usd=0,
                     outstanding_nano_usd=amount,state='reserved',request_ids=[],generation_ids=[])
        reserved = dict(before,sequence=before['sequence']+1,previous_hash=canonical_hash(before),grants=before['grants']+[grant])
        self._commit(reserved)
        return before, deepcopy(reserved), deepcopy(grant)

    def settle(self, bundle):
        """Only a complete contract-valid bundle may release unused capacity."""
        validate('HostedBundle',bundle)
        current = self.snapshot()
        _require(current == bundle['ledger_reserved'])
        rows = self.db.execute('SELECT body FROM snapshots WHERE sequence=?',(current['sequence']-1,)).fetchone()
        _require(rows is not None and load_bytes(rows[0]) == bundle['ledger_before'])
        after = bundle['ledger_after']
        self._commit(after)
        return deepcopy(after)

    def close(self):
        if self.db is not None:
            self.db.close(); self.db = None
        if self.lock is not None:
            os.close(self.lock); self.lock = None

    def __enter__(self): return self
    def __exit__(self,*_): self.close()
