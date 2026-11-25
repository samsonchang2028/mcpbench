"""T044 host-side provider evidence: collection, attestation and settlement.

Runs only in the trusted host process. The OpenRouter key is read here (never
printed, logged or written) to query authenticated provider metadata over
verified TLS, with no proxy and no redirect following. Every raw response is
stored privately with its sha256 and TLS peer-certificate digest. Receipt claims
are a pure function of those stored bytes plus recorded operator declarations.

AttestationVerifier re-derives every claim from the stored bytes. It proves the
claims follow from responses this host fetched over verified TLS; it does not
prove the provider signed them, and privacy/compatibility settings that the
provider does not report are explicit operator declarations.

GenerationSettlement releases capacity only when the provider's per-generation
charge records, fetched by the host, exactly equal every agent-reported cost
and the proposed settlement. Anything else leaves the full grant held.
"""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR, localcontext
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import secrets
import ssl
import stat
import time
from urllib.parse import quote

from contracts.hosted_validate import PROFILES
from contracts.validate import canonical_bytes, canonical_hash, load_bytes, validate
from eval.runner.artifacts import Artifacts
from .hosted import private_bytes, require
from .hosted_ledger import VerifiedSettlement
from .run import utc

HOST = 'openrouter.ai'
CHAT_ENDPOINT = 'https://openrouter.ai/api/v1/chat/completions'
MAX_RESPONSE = 8 * 1024**2
DERIVATION = 't044-v1'
DECIMAL_TEXT = re.compile(r'(0|[1-9][0-9]{0,10})(\.[0-9]{1,18})?')
PROVIDER_DECIMAL = re.compile(r'(0|[1-9][0-9]{0,17})(\.[0-9]{1,18})?')
# The two allowed (model_id, provider_slug) plan profiles; every budget field
# below must equal the chosen profile's (contracts/hosted_validate.py PROFILES).
PLAN_PROFILES = {(p['model_id'], p['provider_slug']): name for name, p in PROFILES.items()}
PROFILE_BUDGETS = ('context_tokens', 'completion_tokens', 'reasoning_effort', 'temperature', 'model_timeout_ms', 'task_timeout_ms')
PROVIDER_SLUG = PROFILES['p1-gpt-oss-20b-8k']['provider_slug']
# BUG-079: whole-call wall-clock bound for host settlement. The verifier runs
# inside the launcher's 30 s post-agent window, ahead of settle-grade and
# finalize (10 s each), so it may never consume that window. It starts no
# lookup unless fetch_timeout_s still remains and no retry wait that would end
# past the deadline; then it raises and the ledger holds the grant
# (reconcile_attempt.py settles later). The fetch timeout is a socket timeout
# per blocking operation, so a lookup that stalls in several operations can
# still end after the deadline; one that answers within it cannot.
SETTLEMENT_DEADLINE_S = 10.0
# OpenRouter generation records name a dated upstream snapshot while the chat
# response names the routed model id. Only these exact snapshots are accepted
# (2026-11-25, observed on the first T048 attempt); P1 accepts only its own id.
GENERATION_MODEL_SNAPSHOTS = {'google/gemma-4-31b-it': frozenset({'google/gemma-4-31b-it-20260402'})}
SETTLEMENT_FETCH_TIMEOUT_S = 5
RETRY_STATUS = {429, 502, 503, 504}
PRICING_KEYS = {'prompt', 'completion', 'input_cache_read', 'input_cache_write', 'request', 'internal_reasoning', 'discount'}
REQUEST_PARAMETERS = {'tools', 'max_tokens', 'temperature', 'reasoning'}
DECLARATIONS = dict(account_zdr_enforced=True, data_collection='deny', optional_logging=False, byok=False,
                    dedicated_key=True, other_consumers=False)
BUDGET_FIELDS = ('context_tokens', 'completion_tokens', 'reasoning_effort', 'temperature', 'model_requests',
                 'tool_calls', 'transient_retries', 'model_timeout_ms', 'task_timeout_ms')
PLAN_FIELDS = {'schema_version', 'kind', 'images', 'service_passfile', 'control_source', 'artifacts_parent', 'ledger_root',
               'key_ref', 'key_source_root', 'key_file', 'evidence_root', 'task_id', 'model_id', 'provider_slug',
               'budgets', 'declarations'}
RESPONSES = {'endpoint': ('endpoints',), 'compatibility': ('endpoints',), 'privacy': ('zdr',), 'key': ('key', 'credits')}
PATHS = {'endpoints': '/api/v1/models/{model}/endpoints', 'zdr': '/api/v1/endpoints/zdr',
         'key': '/api/v1/key', 'credits': '/api/v1/credits'}


def read_key(path):
    """Host-only key read under the agent's own file rules; never returned to logs."""
    path = Path(path).absolute()
    directory = os.open('/', os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in path.parts[1:-1]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory)
            os.close(directory); directory = child
        fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    finally:
        os.close(directory)
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(stream.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and stat.S_IMODE(info.st_mode) == 0o400
                and info.st_nlink == 1 and 1 <= info.st_size <= 4096, 'hosted_key_file')
        raw = stream.read(4097)
    require(1 <= len(raw) <= 4096 and not any(b in raw for b in b'\r\n\x00'), 'hosted_key_file')
    return raw.decode('utf-8')


class OpenRouterFetch:
    """GET an OpenRouter API path with the host-held key. Returns (status, body, tls_peer_sha256)."""
    def __init__(self, key_path, *, timeout=30):
        self.key_path, self.timeout = key_path, timeout

    def __call__(self, path):
        require(path.startswith('/api/v1/') and '\n' not in path and '\r' not in path, 'hosted_fetch_path')
        connection = http.client.HTTPSConnection(HOST, 443, context=ssl.create_default_context(), timeout=self.timeout)
        try:
            connection.request('GET', path, headers={'Authorization': 'Bearer ' + read_key(self.key_path),
                                                     'Accept': 'application/json', 'User-Agent': 'mcpbench-host-evidence/1'})
            response = connection.getresponse()
            peer = hashlib.sha256(connection.sock.getpeercert(binary_form=True)).hexdigest()
            body = response.read(MAX_RESPONSE + 1)
            require(len(body) <= MAX_RESPONSE, 'hosted_fetch_limit')
            return response.status, body, peer
        finally:
            connection.close()


def _parse(raw):
    value = json.loads(raw, parse_float=Decimal)
    require(isinstance(value, dict) and 'data' in value, 'hosted_provider_document')
    return value['data']


def _decimal(value, *, exact=True):
    """Prices and charges must be exact at 18 digits like the Go decoder.

    Float-accumulated account figures (key usage, credits) may carry longer
    binary-float tails; callers round them conservatively instead.
    """
    require(type(value) in (int, Decimal, str), 'hosted_provider_decimal')
    if type(value) is str:
        require(PROVIDER_DECIMAL.fullmatch(value) is not None, 'hosted_provider_decimal')
    number = Decimal(value)
    require(number.is_finite() and number >= 0, 'hosted_provider_decimal')
    with localcontext() as context:
        context.prec = 80
        require(not exact or number == number.quantize(Decimal(1).scaleb(-18)), 'hosted_provider_decimal')
    return number


def _exact_int(number):
    require(number == number.to_integral_value(), 'hosted_rate_inexact')
    return int(number)


def nano_ceil(value, *, exact=True):
    """Provider USD amount to nanoUSD, rounding up exactly like the agent decoder."""
    with localcontext() as context:
        context.prec = 80
        return int((_decimal(value, exact=exact) * 10**9).to_integral_value(rounding=ROUND_CEILING))


def plain_decimal(number, *, floor=False):
    with localcontext() as context:
        context.prec = 60
        if floor:
            number = number.quantize(Decimal(1).scaleb(-18), rounding=ROUND_FLOOR)
        text = format(number, 'f')
    if '.' in text:
        text = text.rstrip('0').rstrip('.')
    require(DECIMAL_TEXT.fullmatch(text) is not None, 'hosted_provider_decimal')
    return text


def _per_million(value):
    with localcontext() as context:
        context.prec = 60
        return _exact_int(_decimal(value) * 10**15)


def _endpoint_row(endpoints, plan):
    require(endpoints.get('id') == plan['model_id'], 'hosted_endpoint_model')
    rows = [row for row in endpoints.get('endpoints', []) if row.get('tag') == plan['provider_slug'] and row.get('model_id') == plan['model_id']]
    require(len(rows) == 1, 'hosted_endpoint_pin')
    return rows[0]


def derive(kind, docs, plan, context):
    """Pure claims derivation from parsed provider documents and declarations."""
    slug, budgets = plan['provider_slug'], plan['budgets']
    if kind in ('endpoint', 'compatibility'):
        row = _endpoint_row(docs['endpoints'], plan)
    if kind == 'endpoint':
        pricing = row['pricing']
        require(all(_decimal(v) == 0 for k, v in pricing.items() if k not in PRICING_KEYS), 'hosted_fee_classes')
        require(_decimal(pricing.get('discount', 0)) == 0, 'hosted_fee_classes')
        completion = _per_million(pricing['completion'])
        reasoning = _per_million(pricing['internal_reasoning']) if 'internal_reasoning' in pricing else completion
        with localcontext() as c:
            c.prec = 60
            request_fee = _exact_int(_decimal(pricing.get('request', '0')) * 10**9)
        return dict(endpoint=CHAT_ENDPOINT, model_id=plan['model_id'], provider_slug=slug, upstream_version=None,
                    provider_context_tokens=row['context_length'], provider_completion_tokens=row['max_completion_tokens'],
                    token_rates_nano_usd_per_million=dict(prompt=_per_million(pricing['prompt']), completion=completion,
                                                          reasoning=reasoning, cache_read=_per_million(pricing.get('input_cache_read', '0')),
                                                          cache_write=_per_million(pricing.get('input_cache_write', '0'))),
                    request_fee_nano_usd=request_fee, fee_classes_complete=True)
    if kind == 'compatibility':
        require(REQUEST_PARAMETERS <= set(row['supported_parameters']), 'hosted_parameters_unsupported')
        require(row.get('native_tools') == {} and row.get('status') == 0, 'hosted_endpoint_unavailable')
        require(budgets['context_tokens'] <= row['context_length'] and budgets['completion_tokens'] <= row['max_completion_tokens'], 'hosted_endpoint_ceiling')
        return dict(provider_slug=slug, context_tokens=budgets['context_tokens'], completion_tokens=budgets['completion_tokens'],
                    reasoning_effort=budgets['reasoning_effort'], temperature=budgets['temperature'], require_parameters=True,
                    allow_fallbacks=False, native_tools=False, redirects=False, proxy=False, cache_policy='no_explicit_cache')
    if kind == 'privacy':
        rows = [row for row in docs['zdr'] if row.get('tag') == slug and row.get('model_id') == plan['model_id']]
        require(len(rows) == 1 and rows[0].get('safety_retention') is False, 'hosted_zdr_ineligible')
        return dict(provider_slug=slug, zdr=True, safety_retention=False, data_collection='deny', optional_logging=False, byok=False)
    require(kind == 'key', 'hosted_receipt_kind')
    key, credits = docs['key'], docs['credits']
    require(key.get('is_management_key') is False and key.get('is_provisioning_key') is False, 'hosted_management_key')
    require(key.get('limit_reset') is None and key.get('limit') is not None, 'hosted_key_limit')
    require(key.get('include_byok_in_limit') is False and _decimal(key.get('byok_usage')) == 0, 'hosted_key_byok')
    expires = key.get('expires_at')
    checked = datetime.fromisoformat(context['checked_at'].replace('Z', '+00:00'))
    require(expires is None or datetime.fromisoformat(expires.replace('Z', '+00:00')) > checked + timedelta(hours=1), 'hosted_key_expiring')
    # Spend on this key beyond what the ledger has committed means another consumer.
    require(nano_ceil(key['usage'], exact=False) <= context['ledger_committed_nano_usd'], 'hosted_key_other_consumer')
    limit = _decimal(key['limit'])
    require(limit <= 10, 'hosted_key_limit')
    with localcontext() as context:
        context.prec = 80
        account = max(Decimal(0), _decimal(credits['total_credits'], exact=False) - _decimal(credits['total_usage'], exact=False))
        remaining = min(_decimal(key['limit_remaining'], exact=False), account, limit)
    return dict(key_ref=plan['key_ref'], key_limit_decimal_usd=plain_decimal(limit),
                key_effective_remaining_decimal_usd=plain_decimal(remaining, floor=True), key_limit_reset='none',
                dedicated_key=True, management_key=False, other_consumers=False)


def _mkdir_private(path):
    path.mkdir(mode=0o700, exist_ok=True)
    info = os.lstat(path)
    require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid() and stat.S_IMODE(info.st_mode) == 0o700, 'hosted_private_parent')


def _write_new(path, raw):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'wb') as stream:
        stream.write(raw); stream.flush(); os.fsync(stream.fileno())


def _replace(path, raw):
    temporary = path.with_name('.publish-' + secrets.token_hex(12))
    _write_new(temporary, raw)
    os.replace(temporary, path)


def _read_private(path, limit):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(stream.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and stat.S_IMODE(info.st_mode) == 0o600 and info.st_nlink == 1, 'hosted_private_file')
        raw = stream.read(limit + 1)
    require(len(raw) <= limit, 'hosted_private_limit')
    return raw


class EvidenceStore:
    """Private layout: collections/<collection_run_id>/{<name>.body,<kind>.attestation.json}."""
    def __init__(self, root):
        self.root = Path(root).absolute(); Artifacts(self.root)

    def collection(self, collection_run_id, *, create=True):
        validate('Identifier', collection_run_id)
        directory = self.root / 'collections' / collection_run_id
        if create:
            _mkdir_private(self.root / 'collections')
            _mkdir_private(directory)
        return directory

    def raw(self, collection_run_id, name):
        require(name in PATHS, 'hosted_response_name')
        return _read_private(self.collection(collection_run_id, create=False) / (name + '.body'), MAX_RESPONSE)

    def attestation(self, collection_run_id, kind):
        require(kind in RESPONSES, 'hosted_receipt_kind')
        return load_bytes(_read_private(self.collection(collection_run_id, create=False) / (kind + '.attestation.json'), 1024**2))


def collect(root, fetch, plan, *, ledger_committed_nano_usd, wall=lambda: datetime.now(timezone.utc)):
    """Fetch, store and derive all four receipts; returns (receipts, pins, provider_name)."""
    store = EvidenceStore(root)
    collection_run_id = 'collection-' + secrets.token_hex(12)
    directory = store.collection(collection_run_id)
    fetched = {}
    for name, template in PATHS.items():
        path = template.format(model=quote(plan['model_id'], safe='/'))
        at = wall()
        status, body, peer = fetch(path)
        require(status == 200, 'hosted_provider_status')
        _write_new(directory / (name + '.body'), body)
        fetched[name] = dict(name=name, path=path, status=status, fetched_at=utc(at),
                             sha256=hashlib.sha256(body).hexdigest(), tls_peer_sha256=peer)
    docs = {name: _parse(store.raw(collection_run_id, name)) for name in PATHS}
    receipts = {}
    for kind, names in RESPONSES.items():
        checked_at = min(fetched[name]['fetched_at'] for name in names)
        context = dict(checked_at=checked_at, ledger_committed_nano_usd=ledger_committed_nano_usd)
        record = dict(schema_version=1, kind='mcpbench.hosted-attestation', receipt_kind=kind, derivation=DERIVATION,
                      collection_run_id=collection_run_id, responses=[fetched[name] for name in names], plan=_plan_view(plan),
                      context=context)
        claims = derive(kind, {name: docs[name] for name in names}, plan, context)
        _write_new(directory / (kind + '.attestation.json'), canonical_bytes(record))
        receipts[kind] = dict(schema_version=1, kind=kind,
                              source='authenticated_provider_metadata' if kind in ('endpoint', 'key') else 'reviewed_operator_evidence',
                              checked_at=checked_at, collection_run_id=collection_run_id,
                              attestation_sha256=canonical_hash(record), claims=claims)
    pins = {}
    for kind, receipt in receipts.items():
        _replace(store.root / (kind + '.json'), canonical_bytes(receipt))
        pins[kind] = dict(file=kind + '.json', sha256=canonical_hash(receipt))
    provider_name = _endpoint_row(docs['endpoints'], plan)['provider_name']
    return receipts, pins, provider_name


def _plan_view(plan):
    return {k: deepcopy(plan[k]) for k in ('model_id', 'provider_slug', 'key_ref', 'budgets', 'declarations')}


class AttestationVerifier:
    """Re-derive each pinned receipt from this host's stored raw provider bytes."""
    def __init__(self, root, plan, *, ledger_committed_nano_usd):
        self.store, self.plan, self.committed = EvidenceStore(root), _plan_view(plan), ledger_committed_nano_usd

    def __call__(self, kind, receipt):
        try:
            self.check(kind, receipt)
            return True
        except Exception:
            return False

    def check(self, kind, receipt):
        """Raise ValueError naming the first failed binding; return None when attested."""
        try:
            record = self.store.attestation(receipt['collection_run_id'], kind)
        except (OSError, ValueError):
            raise ValueError('hosted_attestation_missing') from None
        require(canonical_hash(record) == receipt['attestation_sha256'] and record['receipt_kind'] == kind, 'hosted_attestation_binding')
        require(record['derivation'] == DERIVATION and record['plan'] == self.plan, 'hosted_attestation_plan')
        require(record['context'] == dict(checked_at=receipt['checked_at'], ledger_committed_nano_usd=self.committed), 'hosted_attestation_context')
        require([row['name'] for row in record['responses']] == list(RESPONSES[kind]), 'hosted_attestation_binding')
        docs = {}
        for row in record['responses']:
            raw = self.store.raw(record['collection_run_id'], row['name'])
            require(row['status'] == 200 and hashlib.sha256(raw).hexdigest() == row['sha256'], 'hosted_attestation_bytes')
            require(row['path'] == PATHS[row['name']].format(model=quote(self.plan['model_id'], safe='/')), 'hosted_attestation_binding')
            docs[row['name']] = _parse(raw)
        require(receipt['checked_at'] == min(row['fetched_at'] for row in record['responses']), 'hosted_attestation_context')
        require(derive(kind, docs, self.plan, record['context']) == receipt['claims'], 'hosted_attestation_claims')


ENDPOINT_ID = re.compile(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}')


def final_endpoint(data, provider_name):
    """endpoint_id of the successful, non-BYOK final provider response."""
    rows = data.get('provider_responses')
    require(isinstance(rows, list) and 0 < len(rows) <= 16, 'hosted_settlement_endpoint')
    last = rows[-1]
    require(isinstance(last, dict) and last.get('status') == 200 and last.get('is_byok') is False
            and last.get('provider_name') == provider_name
            and isinstance(last.get('endpoint_id'), str) and ENDPOINT_ID.fullmatch(last['endpoint_id']), 'hosted_settlement_endpoint')
    return last['endpoint_id']


class GenerationSettlement:
    """Settle only from host-fetched provider charge records.

    Each reported generation must match its agent-reported cost exactly, no id
    may repeat an earlier grant's, and the key's provider-side cumulative usage
    must equal prior ledger settlement plus this run's verified charges, so
    unreported calls hold the grant. Generation records name the provider
    but not necessarily the endpoint variant; the endpoint pin rests on the
    request's provider.only and the agent's route checks, not on settlement.
    """
    def __init__(self, root, fetch, *, provider_name, model_id, endpoint_pin=None, attempts=10, delay=3.0, sleep=time.sleep,
                 deadline_s=SETTLEMENT_DEADLINE_S, clock=time.monotonic, fetch_timeout_s=0.0):
        self.store, self.fetch = EvidenceStore(root), fetch
        self.provider_name, self.model_id = provider_name, model_id
        # One endpoint_id across every settled run of one (model, provider)
        # profile (operator rule, 2026-11-22; per profile since P2): the first
        # verified settlement records it; later ones must match. See endpoint_pin_path.
        self.endpoint_pin = None if endpoint_pin is None else Path(endpoint_pin)
        self.attempts, self.delay, self.sleep = attempts, delay, sleep
        self.deadline_s, self.clock, self._deadline = deadline_s, clock, None
        # Time a lookup may take; one is started only if this much remains.
        self.fetch_timeout_s = fetch_timeout_s

    def _expired(self, wait=0.0):
        return self._deadline is not None and self.clock() + wait > self._deadline

    def _get(self, path, retry):
        for attempt in range(self.attempts):
            require(not self._expired(self.fetch_timeout_s), 'hosted_generation_unavailable')
            status, body, peer = self.fetch(path)
            if status == 200:
                return body, peer
            require(status in retry, 'hosted_generation_status')
            if attempt + 1 < self.attempts:
                # Never start a wait that would end past the whole-call deadline.
                require(not self._expired(self.delay), 'hosted_generation_unavailable')
                self.sleep(self.delay)
        raise ValueError('hosted_generation_unavailable')

    def __call__(self, bundle):
        """Verify within deadline_s of wall clock for all lookups, or raise."""
        self._deadline = None if self.deadline_s is None else self.clock() + self.deadline_s
        try:
            return self._verify(bundle)
        finally:
            self._deadline = None

    def _verify(self, bundle):
        after = bundle['ledger_after']
        grant, prior = after['grants'][-1], after['grants'][:-1]
        require(bundle['ledger_reserved']['grants'][:-1] == prior, 'hosted_settlement_uncertain')
        usage = bundle['result']['usage']
        require(grant['state'] == 'settled' and grant['outstanding_nano_usd'] == 0, 'hosted_settlement_uncertain')
        require(all(row['cost_nano_usd'] is not None for row in usage), 'hosted_settlement_uncertain')
        require(all(g['state'] == 'settled' and g['outstanding_nano_usd'] == 0 for g in prior), 'hosted_settlement_uncertain')
        ids = [row['generation_id'] for row in usage if row['generation_id'] is not None]
        require(ids == grant['generation_ids'] and len(set(ids)) == len(ids), 'hosted_settlement_generation')
        require(not set(ids) & {i for g in prior for i in g['generation_ids']}, 'hosted_settlement_replay')
        # A charged call without a generation id cannot be looked up.
        require(all(row['generation_id'] is not None or row['cost_nano_usd'] == 0 for row in usage), 'hosted_settlement_generation')
        directory = self.store.collection('settlement-' + secrets.token_hex(12))
        lookups, total, endpoints = [], 0, set()
        for row in usage:
            if row['generation_id'] is None:
                continue
            path = '/api/v1/generation?id=' + quote(row['generation_id'], safe='')
            body, peer = self._get(path, {404} | RETRY_STATUS)
            name = 'generation-' + hashlib.sha256(row['generation_id'].encode()).hexdigest()[:32] + '.body'
            _write_new(directory / name, body)
            data = _parse(body)
            require(data.get('id') == row['generation_id'], 'hosted_settlement_identity')
            require(row['model_id'] == self.model_id, 'hosted_settlement_identity')
            require(data.get('model') == self.model_id
                    or data.get('model') in GENERATION_MODEL_SNAPSHOTS.get(self.model_id, ()), 'hosted_settlement_identity')
            require(data.get('provider_name') == self.provider_name and data.get('is_byok') is False, 'hosted_settlement_identity')
            endpoints.add(final_endpoint(data, self.provider_name))
            charged = nano_ceil(data['total_cost'])
            require(charged == row['cost_nano_usd'], 'hosted_settlement_charge')
            total += charged
            lookups.append(dict(generation_id=row['generation_id'], path=path, file=name,
                                sha256=hashlib.sha256(body).hexdigest(), tls_peer_sha256=peer, charged_nano_usd=charged))
        require(total == grant['settled_nano_usd'], 'hosted_settlement_charge')
        require(len(endpoints) <= 1, 'hosted_settlement_endpoint')
        pinned = self._pinned_endpoint()
        require(pinned is None or endpoints <= {pinned}, 'hosted_settlement_endpoint')
        key = self._key_usage(directory, prior, total, len(lookups))
        record = dict(schema_version=1, kind='mcpbench.hosted-settlement-proof', grant_id=grant['grant_id'],
                      settled_nano_usd=total, request_ids=grant['request_ids'], lookups=lookups, key_usage=key)
        _write_new(directory / 'proof.json', canonical_bytes(record))
        if self.endpoint_pin is not None and pinned is None and endpoints:
            _write_new(self.endpoint_pin, canonical_bytes(dict(schema_version=1, kind='mcpbench.hosted-endpoint-pin',
                       endpoint_id=next(iter(endpoints)), provider_name=self.provider_name, model_id=self.model_id,
                       first_grant_id=grant['grant_id'])) + b'\n')
        return VerifiedSettlement(grant_id=grant['grant_id'], settled_nano_usd=total, request_ids=grant['request_ids'],
                                  generation_ids=grant['generation_ids'], proof_sha256=canonical_hash(record))

    def _pinned_endpoint(self):
        if self.endpoint_pin is None or not self.endpoint_pin.exists():
            return None
        doc = load_bytes(private_bytes(self.endpoint_pin))
        require(isinstance(doc, dict) and doc.get('kind') == 'mcpbench.hosted-endpoint-pin'
                and doc.get('provider_name') == self.provider_name and doc.get('model_id') == self.model_id
                and ENDPOINT_ID.fullmatch(str(doc.get('endpoint_id', ''))), 'hosted_settlement_endpoint_pin')
        return doc['endpoint_id']

    def _key_usage(self, directory, prior, total, calls):
        """Key usage must reach prior + this run and never exceed it (no unreported calls).

        Compared in nanoUSD with usage rounded up. Ledger amounts are per-call
        ceilings and provider usage is float-accumulated, so each call allows
        one nanoUSD of slack in each direction beyond the ceiling gap.
        """
        settled = sum(g['settled_nano_usd'] for g in prior)
        n = calls + sum(len(g['generation_ids']) for g in prior)
        low, high = settled + total - 2 * n, settled + total + n
        for attempt in range(self.attempts):
            body, peer = self._get('/api/v1/key', RETRY_STATUS)
            name = 'key-%02d.body' % attempt
            _write_new(directory / name, body)
            usage = nano_ceil(_parse(body)['usage'], exact=False)
            require(usage <= high, 'hosted_settlement_unreported_usage')
            if usage >= low:
                return dict(file=name, sha256=hashlib.sha256(body).hexdigest(), tls_peer_sha256=peer, attempts=attempt + 1,
                            usage_nano_usd=usage, bounds_nano_usd=[low, high])
            if attempt + 1 < self.attempts:
                require(not self._expired(self.delay), 'hosted_generation_unavailable')
                self.sleep(self.delay)
        raise ValueError('hosted_settlement_usage_lag')


def load_plan(path):
    plan = load_bytes(private_bytes(path))
    # planned_run (optional): operator-frozen run/attempt IDs from a T045 run plan.
    require(isinstance(plan, dict) and set(plan) in (PLAN_FIELDS, PLAN_FIELDS | {'planned_run'}), 'hosted_plan_fields')
    if 'planned_run' in plan:
        ids = plan['planned_run']
        require(isinstance(ids, dict) and set(ids) == {'run_id', 'attempt_id'}
                and all(isinstance(ids[k], str) and re.fullmatch(prefix + r'[a-z0-9-]{1,56}', ids[k])
                        for k, prefix in (('run_id', 'run-'), ('attempt_id', 'attempt-'))), 'hosted_plan_planned_run')
    require(plan['schema_version'] == 1 and plan['kind'] == 'mcpbench.hosted-live-plan', 'hosted_plan_kind')
    require(plan['model_id'] in {p['model_id'] for p in PROFILES.values()}, 'hosted_plan_model')
    require((plan['model_id'], plan['provider_slug']) in PLAN_PROFILES, 'hosted_plan_provider')
    require(plan['declarations'] == DECLARATIONS, 'hosted_plan_declarations')
    require(isinstance(plan['budgets'], dict) and set(plan['budgets']) == set(BUDGET_FIELDS), 'hosted_plan_budgets')
    profile = plan_profile(plan)
    require(all(plan['budgets'][k] == profile[k] for k in PROFILE_BUDGETS), 'hosted_plan_budgets')
    return plan


def plan_profile(plan):
    """The one allowed profile a plan's (model_id, provider_slug) names."""
    name = PLAN_PROFILES.get((plan['model_id'], plan['provider_slug']))
    require(name is not None, 'hosted_plan_provider')
    return PROFILES[name]


def endpoint_pin_path(ledger_root, model_id, provider_slug):
    """Endpoint pin file for one (model, provider) profile under the ledger root.

    P1 keeps the original endpoint-pin.json, so its recorded pin stays in force;
    every other profile gets its own file and its own first-settlement pin.
    """
    p1 = PROFILES['p1-gpt-oss-20b-8k']
    if (model_id, provider_slug) == (p1['model_id'], p1['provider_slug']):
        return Path(ledger_root) / 'endpoint-pin.json'
    digest = hashlib.sha256((model_id + '|' + provider_slug).encode()).hexdigest()[:16]
    return Path(ledger_root) / ('endpoint-pin-' + digest + '.json')


def hosted_config(plan, receipts, provider_name):
    endpoint, budgets = receipts['endpoint']['claims'], plan['budgets']
    config = dict(schema_version=1, backend='openrouter', endpoint=endpoint['endpoint'], model_id=endpoint['model_id'],
                  provider_slug=plan['provider_slug'], provider_display_name=provider_name,
                  upstream_version=None, version_missing_reason='not_reported',
                  **{k: budgets[k] for k in BUDGET_FIELDS},
                  provider_context_tokens=endpoint['provider_context_tokens'],
                  provider_completion_tokens=endpoint['provider_completion_tokens'],
                  allow_fallbacks=False, require_parameters=True, zdr=True, safety_retention=False, data_collection='deny',
                  optional_logging=False, byok=False, native_tools=False, redirects=False, proxy=False,
                  cache_policy='no_explicit_cache', fee_classes_complete=True,
                  token_rates_nano_usd_per_million=endpoint['token_rates_nano_usd_per_million'],
                  request_fee_nano_usd=endpoint['request_fee_nano_usd'],
                  **{kind + '_evidence_hash': canonical_hash(receipts[kind]) for kind in ('endpoint', 'privacy', 'compatibility')})
    validate('HostedConfig', config)
    return config


def ledger_committed(snapshot):
    grants = snapshot['grants']
    # Any unknown or reserved grant needs reviewed operator reconciliation first.
    require(all(g['state'] == 'settled' for g in grants), 'hosted_ledger_unreconciled')
    return sum(g['settled_nano_usd'] + g['outstanding_nano_usd'] for g in grants)


def live_operator(plan, ledger, fetch, *, wall=lambda: datetime.now(timezone.utc)):
    """Collect fresh evidence and return (operator, proofs, settlement_verifier)."""
    from .hosted import PinnedEvidenceStore, load_operator
    committed = ledger_committed(ledger.snapshot())
    receipts, pins, provider_name = collect(plan['evidence_root'], fetch, plan, ledger_committed_nano_usd=committed, wall=wall)
    config = hosted_config(plan, receipts, provider_name)
    operator = {k: deepcopy(plan[k]) for k in ('images', 'service_passfile', 'control_source', 'artifacts_parent', 'ledger_root',
                                                'key_ref', 'key_source_root', 'key_file', 'evidence_root', 'task_id')}
    operator.update(schema_version=1, kind='mcpbench.hosted-operator', evidence_pins=pins, hosted_config=config)
    path = Path(plan['evidence_root']) / 'collections' / receipts['key']['collection_run_id'] / 'operator.json'
    _write_new(path, canonical_bytes(operator))
    operator = load_operator(path)
    proofs = PinnedEvidenceStore(plan['evidence_root'], pins,
                                 attestation_verifier=AttestationVerifier(plan['evidence_root'], plan, ledger_committed_nano_usd=committed))
    # BUG-079: a blocking lookup must not outlive the settlement deadline either.
    fetch_timeout = 0.0
    if isinstance(fetch, OpenRouterFetch):
        fetch = OpenRouterFetch(fetch.key_path, timeout=min(fetch.timeout, SETTLEMENT_FETCH_TIMEOUT_S))
        fetch_timeout = fetch.timeout
    settlement = GenerationSettlement(plan['evidence_root'], fetch, provider_name=provider_name, model_id=plan['model_id'],
                                      fetch_timeout_s=fetch_timeout,
                                      endpoint_pin=endpoint_pin_path(plan['ledger_root'], plan['model_id'], plan['provider_slug']))
    return operator, proofs, settlement
