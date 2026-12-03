"""Host-only exact lifetime accounting; never mount this directory into a child.

The separately fsynced tip detects database restore/rollback. A crash between DB
commit and tip publication deliberately blocks reopening. An administrator able
to restore *both* trusted files can defeat local rollback detection: the dedicated
provider lifetime key limit is an independent required safeguard.
"""
from copy import deepcopy
import fcntl
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import stat

from contracts.validate import canonical_bytes, canonical_hash, load_bytes, validate
from contracts.hosted_validate import call_bound
from eval.runner.artifacts import Artifacts

LIMIT = 10_000_000_000
TRANCHE = 'mcpbench-hosted-initial-10usd'
# Verified-prefix cache (BUG-076): per-row (sequence, hash, sha256(raw body)) of
# rows this verifier already fully checked. Unchanged bytes skip re-validation;
# any difference in, or removal of, a cached row fails closed.
CACHE, CACHE_NEXT = 'verified.json', '.verified-next'


class LedgerError(ValueError):
    pass


def _require(ok):
    if not ok:
        raise LedgerError('hosted_ledger_unavailable')


class VerifiedSettlement:
    """Host-verified provider-side charge proof for exactly one grant.

    Only a trusted host verifier (T044: authenticated provider usage/generation
    lookup with the management credential, never the agent) may construct one.
    """
    __slots__ = ('grant_id','settled_nano_usd','request_ids','generation_ids','proof_sha256')

    def __init__(self, *, grant_id, settled_nano_usd, request_ids, generation_ids, proof_sha256):
        _require(type(grant_id) is str and bool(grant_id)); validate('SHA256', proof_sha256)
        _require(type(settled_nano_usd) is int and settled_nano_usd >= 0)
        self.grant_id, self.settled_nano_usd = grant_id, settled_nano_usd
        self.request_ids, self.generation_ids = tuple(request_ids), tuple(generation_ids)
        self.proof_sha256 = proof_sha256


def reject_unverified_settlement(bundle):
    """Default settlement verifier: no host-verified proof exists, so reject."""
    return None


def verified_matches(proof, proposed):
    if not isinstance(proof, VerifiedSettlement):
        return False
    grant = proposed['grants'][-1]
    return (grant['state'] == 'settled' and grant['outstanding_nano_usd'] == 0
            and proof.grant_id == grant['grant_id'] and proof.settled_nano_usd == grant['settled_nano_usd']
            and list(proof.request_ids) == grant['request_ids'] and list(proof.generation_ids) == grant['generation_ids'])


def held_snapshot(current, proposed):
    """Commit 'unknown' holding the full grant; agent ids are correlation keys only."""
    after = deepcopy(current)
    after.update(sequence=current['sequence']+1, previous_hash=canonical_hash(current))
    grant, observed = after['grants'][-1], proposed['grants'][-1]
    _require(grant['state'] == 'reserved' and observed['grant_id'] == grant['grant_id'])
    grant.update(state='unknown', settled_nano_usd=0, outstanding_nano_usd=grant['granted_nano_usd'],
                 request_ids=list(observed['request_ids']), generation_ids=list(observed['generation_ids']))
    validate('HostedLedger', after)
    return after


class HostedLedger:
    """Exclusive lifetime session. Explicit create is provisioning, never recovery.

    open(root,key_ref=...) does not initialize missing storage. Hold this context
    through plan_reservation, commit_reservation (just before agent launch),
    agent execution and settle. Failed/missing evidence leaves the reserved
    grant intact and blocks all later admissions until reviewed operator
    reconciliation; unverified evidence commits it 'unknown' (full hold).
    """
    @classmethod
    def create(cls, root, *, key_ref):
        root = Path(root).absolute()
        instance = cls.__new__(cls)
        instance.root, instance.key_ref = root, key_ref
        instance.db = instance.lock = None
        try:
            root.mkdir(mode=0o700, exist_ok=True)  # never silently reset a tranche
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

    def _load_cache(self):
        path = self.root/CACHE
        try:
            info = path.lstat()
        except FileNotFoundError:
            return []
        _require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and
                 stat.S_IMODE(info.st_mode) == 0o600 and info.st_nlink == 1)
        try:
            doc = json.loads(path.read_bytes())
        except ValueError:
            raise LedgerError('hosted_ledger_unavailable') from None
        _require(isinstance(doc, dict) and set(doc) == {'schema_version','key_ref','tranche_id','rows'}
                 and doc['schema_version'] == 1 and doc['key_ref'] == self.key_ref and doc['tranche_id'] == TRANCHE
                 and isinstance(doc['rows'], list))
        return doc['rows']

    def _store_cache(self, rows):
        raw = json.dumps(dict(schema_version=1, key_ref=self.key_ref, tranche_id=TRANCHE, rows=rows),
                         separators=(',', ':')).encode()
        temporary = self.root/CACHE_NEXT
        try:
            temporary.unlink()  # stale from a crash; the exclusive ledger lock is held
        except FileNotFoundError:
            pass
        fd = os.open(temporary, os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, 'wb') as stream:
            stream.write(raw); stream.flush(); os.fsync(stream.fileno())
        os.replace(temporary, self.root/CACHE)

    def snapshot(self):
        _require(self.db is not None and self.lock is not None)
        tip = load_bytes((self.root/'tip.json').read_bytes())
        _require(set(tip) == {'key_ref','tranche_id','sequence','hash'} and tip['key_ref'] == self.key_ref and tip['tranche_id'] == TRANCHE)
        cached = self._load_cache()
        previous = previous_raw = None
        seen = []
        rows = self.db.execute('SELECT sequence,hash,body FROM snapshots ORDER BY sequence')
        for index, (sequence, digest, raw) in enumerate(rows):
            raw = bytes(raw)
            entry = [sequence, digest, hashlib.sha256(raw).hexdigest()]
            if index < len(cached):
                # Byte-identical to a row this verifier fully checked before.
                _require(cached[index] == entry and sequence == index)
                previous, previous_raw = None, raw
                seen.append(entry)
                continue
            if previous is None and previous_raw is not None:
                previous = load_bytes(previous_raw)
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
                    # reserved -> settled|unknown at settlement; unknown -> settled only by
                    # reviewed reconciliation with host provider proof (BUG-063).
                    _require(bool(old) and ((old[-1]['state']=='reserved' and new[-1]['state'] in {'settled','unknown'})
                             or (old[-1]['state']=='unknown' and new[-1]['state']=='settled'
                                 and new[-1]['grant_id']==old[-1]['grant_id'])))
            previous, previous_raw = value, raw
            seen.append(entry)
        _require(seen and len(seen) >= len(cached))
        latest = previous if previous is not None else load_bytes(previous_raw)
        _require(tip['sequence'] == latest['sequence'] and tip['hash'] == canonical_hash(latest))
        if len(seen) > len(cached):
            self._store_cache(seen)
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

    def plan_reservation(self, config, admission):
        """Compute, without committing, the exact reserved snapshot for admission.

        The invocation must bind this snapshot before evaluator prepare, but the
        durable commit is deferred to commit_reservation immediately before the
        agent launch so that a failed prepare or freshness recheck leaves no
        stranded grant.
        """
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
        validate('HostedLedger', reserved)
        return before, deepcopy(reserved), deepcopy(grant)

    def commit_reservation(self, config, admission, reserved):
        """Durably commit exactly the previously planned reservation.

        A reservation committed here whose agent never produced settleable
        evidence stays 'reserved' and blocks admission; clearing it requires a
        reviewed operator reconciliation against provider-side usage (T044),
        never an automatic release, deletion or new tranche.
        """
        _, planned, grant = self.plan_reservation(config, admission)
        _require(planned == reserved)
        self._commit(planned)
        return deepcopy(grant)

    def reserve(self, config, admission):
        before, reserved, grant = self.plan_reservation(config, admission)
        self.commit_reservation(config, admission, reserved)
        return before, reserved, grant

    def settle(self, bundle, *, verifier=None):
        """Release unused capacity only with host-verified provider-side proof.

        bundle['ledger_after'] is derived from agent-written hosted-result.json
        and hosted-calls.jsonl. The agent holds the provider key, so those costs
        are recorded unverified observations, never settlement authority. The
        verifier (default reject_unverified_settlement) must return a
        VerifiedSettlement exactly matching the proposed grant; otherwise the
        grant is committed 'unknown' holding its full granted amount, which
        blocks further admissions. T044 must supply the authenticated provider
        proof verifier; the provider key-level lifetime cap is the independent
        backstop regardless of local settlement.
        """
        validate('HostedBundle',bundle)
        current = self.snapshot()
        _require(current == bundle['ledger_reserved'])
        rows = self.db.execute('SELECT body FROM snapshots WHERE sequence=?',(current['sequence']-1,)).fetchone()
        _require(rows is not None and load_bytes(rows[0]) == bundle['ledger_before'])
        proposed = bundle['ledger_after']
        proof = None
        try:
            proof = (verifier or reject_unverified_settlement)(deepcopy(bundle))
        except Exception:
            proof = None
        if verified_matches(proof, proposed):
            after = deepcopy(proposed)
        else:
            after = held_snapshot(current, proposed)
        self._commit(after)
        return deepcopy(after)

    def reconcile_held(self, bundle, proof):
        """Settle a grant held 'unknown' only with exact host provider proof.

        The current snapshot must be exactly the held snapshot settle() committed
        for this bundle, and the proof must match the bundle's proposed settlement
        (the same check settle() applies). Used when generation records were
        published after the post-agent window (BUG-063); never automatic.
        """
        validate('HostedBundle', bundle)
        current = self.snapshot()
        _require(current == held_snapshot(bundle['ledger_reserved'], bundle['ledger_after']))
        _require(verified_matches(proof, bundle['ledger_after']))
        after = dict(deepcopy(current), sequence=current['sequence']+1, previous_hash=canonical_hash(current),
                     grants=deepcopy(current['grants'][:-1]) + [deepcopy(bundle['ledger_after']['grants'][-1])])
        validate('HostedLedger', after)
        self._commit(after)
        return deepcopy(after)

    def reconcile_lost(self, grant_id, settled_nano_usd, proof_sha256, *, verified_generations=False, interrupted=False):
        """Settle a held grant whose response was lost (no generation ids).

        Normally for the last grant, held 'unknown' (see interrupted below); the caller
        (reconcile_lost.py) must have host-proven the amount from the dedicated
        key's stable provider-side usage minus the prior settled total. Invoked by
        an operator or the campaign runner's auto-settle chain, never by the
        launcher; the amount must lie within the original grant.

        interrupted=True (BUG-085): settlement never ran (launcher killed, or agent
        killed at its deadline and the attempt quarantined), so the grant is still
        'reserved' with no recorded ids; same proof applies. Replies with
        generation ids must have been host-verified by the caller; they are
        recorded in the proof, not the grant.
        """
        current = self.snapshot()
        grant = current['grants'][-1]
        if interrupted is True:
            _require(grant['state'] == 'reserved' and grant['grant_id'] == grant_id
                     and not grant['generation_ids'] and not grant['request_ids'])
        else:
            # Mixed attempts (some replies lost, others with generation ids) are allowed
            # only when the caller host-verified every generation id's record (BUG-073).
            _require(grant['state'] == 'unknown' and grant['grant_id'] == grant_id
                     and (not grant['generation_ids'] or verified_generations is True))
        _require(type(settled_nano_usd) is int and 0 <= settled_nano_usd <= grant['granted_nano_usd'])
        _require(isinstance(proof_sha256, str) and len(proof_sha256) == 64)
        settled = dict(deepcopy(grant), state='settled', settled_nano_usd=settled_nano_usd, outstanding_nano_usd=0)
        after = dict(deepcopy(current), sequence=current['sequence']+1, previous_hash=canonical_hash(current),
                     grants=deepcopy(current['grants'][:-1]) + [settled])
        validate('HostedLedger', after)
        self._commit(after)
        return deepcopy(after)

    def reconcile_unstarted(self, grant_id, proof_sha256):
        """Settle at zero a reservation whose agent never created a model client.

        Only for the last grant, still 'reserved' (settlement never ran) with no
        request or generation ids; the caller (reconcile_unstarted.py) must have
        host-proven that the agent wrote no events or calls and that the dedicated
        key's stable usage equals the prior settled total (BUG-077). Invoked by an
        operator or by the campaign runner's auto-settle chain, never by the launcher.
        """
        current = self.snapshot()
        grant = current['grants'][-1] if current['grants'] else None
        _require(grant is not None and grant['state'] == 'reserved' and grant['grant_id'] == grant_id
                 and not grant['generation_ids'] and not grant['request_ids'])
        _require(isinstance(proof_sha256, str) and len(proof_sha256) == 64)
        settled = dict(deepcopy(grant), state='settled', settled_nano_usd=0, outstanding_nano_usd=0)
        after = dict(deepcopy(current), sequence=current['sequence']+1, previous_hash=canonical_hash(current),
                     grants=deepcopy(current['grants'][:-1]) + [settled])
        validate('HostedLedger', after)
        self._commit(after)
        return deepcopy(after)

    def close(self):
        if self.db is not None:
            self.db.close(); self.db = None
        if self.lock is not None:
            os.close(self.lock); self.lock = None

    def __enter__(self): return self
    def __exit__(self,*_): self.close()
