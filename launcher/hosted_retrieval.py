"""Trusted operator retrieval selection for pinned hosted runs (LV2).

Only trusted operator configuration selects the strategy; the model never does.
The launcher derives every pin itself: index_sha256 from the committed index
bytes and embedder_config_sha256 from the index manifest, cross-checked against
the registered production pin or the protocol development embedder. The verified
index bytes are kept in memory, so the mounted copy is bound to them rather
than to a repository path that could change after selection.
"""
from dataclasses import dataclass, field
import hashlib
import os
from pathlib import Path
import stat

from contracts.hosted_validate import pinned_argv
from contracts.validate import ROOT as CONTRACTS_ROOT, canonical_bytes, load_bytes, load_file

REPO = CONTRACTS_ROOT.parent
STRATEGIES = ('full_context', 'semantic_top_k', 'hybrid', 'hierarchical')
SERVED_CATALOG_SIZE = 10  # the frozen ten-tool contract catalog
# Hash-pinned scaled catalogs served by the MCP server (--catalog-size) and the
# agent (internal/catalog/served); T033 pilot.
SCALED_CATALOG_SIZES = frozenset({100, 1000})
SERVED_CATALOG_SIZES = frozenset({SERVED_CATALOG_SIZE}) | SCALED_CATALOG_SIZES
UNSERVED_CATALOG_SIZES = frozenset()
INDEX_LIMIT = 8 * 1024**2  # 1000-tool production index is ~4.5 MB; agent limit 64 MiB
SELECTION_FIELDS = frozenset({'schema_version', 'kind', 'strategy', 'catalog_size', 'k', 'index_file', 'reported'})


def require(ok, code='hosted_retrieval_selection'):
    if not ok: raise ValueError(code)


def committed_indexes(root=REPO):
    """Repository-relative index path -> its committed catalog/v1 manifest."""
    found = {}
    for folder in ('catalog/v1', 'catalog/scaled'):
        for path in sorted((Path(root)/folder).glob('*-index.manifest.json')):
            manifest = load_file(path)
            name = manifest.get('index_file')
            require(manifest.get('kind') == 'mcpbench.index-manifest' and isinstance(name, str) and name.startswith(folder + '/')
                    and name.endswith('-index.json') and '/' not in name[len(folder) + 1:], 'hosted_retrieval_index_manifest')
            found[name] = manifest
    return found


def read_index(path):
    """Exact bytes of a regular, non-symlink, bounded index file."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as stream:
        require(stat.S_ISREG(os.fstat(stream.fileno()).st_mode), 'hosted_retrieval_index_file')
        raw = stream.read(INDEX_LIMIT + 1)
    require(0 < len(raw) <= INDEX_LIMIT, 'hosted_retrieval_index_file')
    return raw


def index_body_sha256(raw):
    """index_sha256 as the Go agent computes it: SHA-256 of the canonical body.

    The file must be the exact canonical envelope plus one newline, and its
    recorded index_sha256 must equal the recomputed digest.
    """
    envelope = load_bytes(raw, max_bytes=INDEX_LIMIT)
    require(isinstance(envelope, dict) and set(envelope) == {'body', 'index_sha256'}, 'hosted_retrieval_index_corrupt')
    require(raw == canonical_bytes(envelope) + b'\n', 'hosted_retrieval_index_corrupt')
    digest = hashlib.sha256(canonical_bytes(envelope['body'])).hexdigest()
    require(digest == envelope['index_sha256'], 'hosted_retrieval_index_tampered')
    return digest, envelope['body']


def embedder_pins(root=REPO):
    """(production identity, development identity) as recorded in index bodies."""
    root = Path(root)
    contracts = load_file(root/'contracts/manifest.json')['retrieval_embedder_production']
    raw = (root/'contracts'/contracts['file']).read_bytes()
    require(hashlib.sha256(raw).hexdigest() == contracts['sha256'] and raw == (root/'internal/retrieval/embed/production.json').read_bytes(), 'hosted_retrieval_embedder_pin')
    production = load_bytes(raw)['identity']
    require(production['config_sha256'] == contracts['config_sha256'], 'hosted_retrieval_embedder_pin')
    dev = load_file(root/'contracts/retrieval/v1/protocol.json')['embedders']['development']
    development = {k: dev['identity'][k] for k in ('model_id', 'version', 'dimension', 'normalization')}
    development['config_sha256'] = dev['config_sha256']
    return production, development


@dataclass(frozen=True)
class RetrievalSelection:
    """A verified, closed selection. Construct only through select_retrieval."""
    strategy: str
    catalog_size: int
    k: int | None
    index_file: str | None
    reported: bool
    index_sha256: str | None
    embedder_config_sha256: str | None
    index_bytes: bytes | None = field(repr=False)

    @property
    def ranked(self): return self.strategy != 'full_context'

    @property
    def argv(self): return pinned_argv(self.strategy)

    def pin(self):
        """contracts/hosted/v2 HostedRetrievalPin."""
        return dict(exposure=self.strategy, catalog_size=self.catalog_size, k=self.k,
                    index_sha256=self.index_sha256, embedder_config_sha256=self.embedder_config_sha256)

    def verify_index_bytes(self, raw):
        """Mount-time integrity check of the copy the agent will read."""
        require(self.ranked and raw == self.index_bytes and index_body_sha256(raw)[0] == self.index_sha256, 'hosted_retrieval_index_tampered')


def catalog_sha256(size, root=REPO):
    """Catalog identity an index of this size must bind."""
    root = Path(root)
    if size == SERVED_CATALOG_SIZE:
        return hashlib.sha256((root/'contracts/v1/catalog.json').read_bytes()).hexdigest()
    require(size in SCALED_CATALOG_SIZES, 'hosted_retrieval_catalog_size')
    manifest = load_file(root/f'catalog/scaled/{size}.manifest.json')
    served = load_file(root/f'internal/catalog/served/{size}.manifest.json')
    require(manifest.get('kind') == 'mcpbench.scaled-catalog-manifest' and manifest.get('size') == size
            and served.get('catalog_sha256') == manifest.get('catalog_sha256'), 'hosted_retrieval_scaled_catalog')
    return manifest['catalog_sha256']


def select_retrieval(strategy, *, catalog_size, k, index_file, reported, root=REPO):
    require(strategy in STRATEGIES, 'hosted_retrieval_strategy')
    require(type(catalog_size) is int, 'hosted_retrieval_catalog_size')
    # Scaled catalogs are contract-labelled but the agent serves only ten tools.
    require(catalog_size in SERVED_CATALOG_SIZES, 'hosted_retrieval_catalog_size')
    require(type(reported) is bool, 'hosted_retrieval_reported')
    if strategy == 'full_context':
        require(k is None and index_file is None, 'hosted_retrieval_full_context_pins')
        return RetrievalSelection(strategy, catalog_size, None, None, reported, None, None, None)
    root = Path(root)
    protocol = load_file(root/'contracts/retrieval/v1/protocol.json')
    require(type(k) is int and k in protocol['k']['grid'], 'hosted_retrieval_k')
    manifests = committed_indexes(root)
    require(type(index_file) is str and index_file in manifests, 'hosted_retrieval_index_unregistered')
    manifest = manifests[index_file]
    raw = read_index(root/index_file)
    digest, body = index_body_sha256(raw)
    require(manifest['index_bytes'] == len(raw) and manifest['index_sha256'] == digest, 'hosted_retrieval_index_mismatch')
    catalog = catalog_sha256(catalog_size, root)
    require(manifest['catalog_sha256'] == body['catalog_hash'] == catalog and manifest['protocol_id'] == body['protocol_id'] == protocol['protocol_id'], 'hosted_retrieval_index_stale')
    embedder = body['embedder']
    require(manifest['embedder'] == embedder and manifest['embedder_config_sha256'] == embedder['config_sha256'], 'hosted_retrieval_embedder_mismatch')
    production, development = embedder_pins(root)
    require(embedder in (production, development), 'hosted_retrieval_embedder_unpinned')
    require(not reported or embedder == production, 'hosted_retrieval_reported_requires_production')
    return RetrievalSelection(strategy, catalog_size, k, index_file, reported, digest, embedder['config_sha256'], raw)


def load_selection(path, *, root=REPO):
    """Read a private operator selection file (same boundary as the operator file)."""
    from .hosted import private_bytes
    value = load_bytes(private_bytes(path))
    require(isinstance(value, dict) and set(value) == SELECTION_FIELDS, 'hosted_retrieval_fields')
    require(type(value['schema_version']) is int and value['schema_version'] == 1 and value['kind'] == 'mcpbench.hosted-retrieval-selection')
    return select_retrieval(value['strategy'], catalog_size=value['catalog_size'], k=value['k'],
                            index_file=value['index_file'], reported=value['reported'], root=root)
