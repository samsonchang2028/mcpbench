"""Closed trusted identities; the security peer is never a benchmark corpus."""
from dataclasses import dataclass
import hashlib
from pathlib import Path

from contracts.validate import canonical_hash, load_file, seed_hash, validate

BASELINE_ID = 'fictional-billing-dev'
SECURITY_PEER_ID = 'fictional-security-peer'
_ROOT = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class _Identity:
    fixture_id: str
    path: str
    canonical_sha256: str
    fixture_version: str
    tenant_id: str
    seed_sha256: str
    migration_version: int = 1
    migration_sha256: str = '91ffa388d285037db4bdb61cffa1b609b82043dad8bf5158208a20f67d95a861'

    @property
    def metadata(self):
        return (self.migration_version, self.migration_sha256, self.fixture_version,
                self.tenant_id, self.seed_sha256)


# Literal complete identities, never generated from the files being accepted.
_IDENTITIES = (
    _Identity(BASELINE_ID, 'eval/fixtures/v1/fixture.json',
              '8a741991784ca83bf2a3eb7366c3e9fe6a528595f78614f508acb81a64ecf1c7',
              '1', 'TENANT-001',
              '8303fb14daf4ae93b75a9df9b2faa56ff9f28ab2d0c489689e9159ad848f9c78'),
    _Identity(SECURITY_PEER_ID, 'db/fixtures/security-peer-v1.json',
              '39fe929ab2e391072071f3b4db9f3bb1caba3547ce2cc9a4f36487aa9d4c97b1',
              'security-peer-1', 'TENANT-002',
              '1fd351c4d6fb303fba77c2badf232201ca8c0e26b05d629e42e96b7ae1bb8bce'),
)


def _one(matches):
    matches = tuple(matches)
    if len(matches) != 1:
        raise ValueError('unknown or ambiguous trusted fixture')
    return matches[0]


def load(fixture_id=BASELINE_ID):
    """Load a pinned registration by ID; paths and caller seeds are not accepted."""
    entry = _one(item for item in _IDENTITIES if type(fixture_id) is str and
                 item.fixture_id == fixture_id)
    value = load_file(_ROOT / entry.path)
    validate('Fixture', value)
    actual = (value['fixture_id'], canonical_hash(value), value['fixture_version'],
              value['tenant_id'], value['seed_hash'], value['migration_version'])
    expected = (entry.fixture_id, entry.canonical_sha256, entry.fixture_version,
                entry.tenant_id, entry.seed_sha256, str(entry.migration_version))
    migration = hashlib.sha256((_ROOT / 'db/migrations/001_application.up.sql').read_bytes()).hexdigest()
    if actual != expected or seed_hash(value) != entry.seed_sha256 or migration != entry.migration_sha256:
        raise ValueError('unregistered fixture or migration identity')
    return value


def resolve(mapping, migration_row):
    """Resolve established identity only from registered tenant + exact metadata."""
    validate('RunMapping', mapping)
    if (not isinstance(migration_row, (tuple, list)) or len(migration_row) != 5 or
            type(migration_row[0]) is not int or
            any(type(value) is not str for value in migration_row[1:])):
        raise ValueError('missing or malformed fixture metadata')
    entry = _one(item for item in _IDENTITIES if migration_row is not None and
                 tuple(migration_row) == item.metadata and
                 mapping['tenant_id'] == item.tenant_id)
    return load(entry.fixture_id)


def registered(value):
    """Validate a supplied lifecycle seed against its complete immutable identity."""
    source = load(value.get('fixture_id'))
    if canonical_hash(value) != canonical_hash(source):
        raise ValueError('unregistered fixture contents')
    return source
