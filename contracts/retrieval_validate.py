"""Offline validation of the frozen T026 retrieval comparison protocol (v1) and
its T049 breadth-catalog successor (v2).

Shape plus cross-field invariants only. Validity proves neither a working
selector nor any observed strategy result.

Protocol v2 (mcpbench-retrieval-v2) must equal v1 except for its identity
(protocol_id, protocol_version, frozen_on), the hierarchy domain list (the v1
core domains plus fifteen declared breadth domains), max_domains = 3 with the
matching routing prompt, and the catalogs section naming catalog/scaled-v2.
"""
import hashlib
import json
import re

from referencing import Resource

from . import validate as c

SCHEMA = json.loads((c.ROOT / 'retrieval/v1/schema.json').read_text())
SCHEMA_V2 = json.loads((c.ROOT / 'retrieval/v2/schema.json').read_text())
REGISTRY = c.REGISTRY.with_resource(SCHEMA['$id'], Resource.from_contents(SCHEMA)).with_resource(
    SCHEMA_V2['$id'], Resource.from_contents(SCHEMA_V2))
ENTRYPOINTS = frozenset(SCHEMA['$defs'])
PROTOCOL_FILE = 'retrieval/v1/protocol.json'
PROTOCOL_FILES = {1: PROTOCOL_FILE, 2: 'retrieval/v2/protocol.json'}
PROTOCOL_IDS = {1: 'mcpbench-retrieval-v1', 2: 'mcpbench-retrieval-v2'}
SCHEMAS = {1: SCHEMA, 2: SCHEMA_V2}
# Top-level and hierarchy/catalogs keys a v2 protocol may change relative to v1.
V2_CHANGED = {'protocol_id', 'protocol_version', 'frozen_on'}
V2_HIERARCHY_CHANGED = {'breadth_domains', 'scaled_catalog_domains', 'routing_system_prompt', 'max_domains'}
V2_CATALOGS_CHANGED = {'scaled_owner', 'scaled_dir', 'scaled_generator_version'}
V2_BREADTH_COUNT = 15


def validate(name, value, version=1):
    c._require(name in ENTRYPOINTS and version in SCHEMAS, 'unknown retrieval contract')
    c._walk(value)
    errors = c.StrictValidator({'$ref': SCHEMAS[version]['$id'] + '#/$defs/' + name}, registry=REGISTRY,
                               format_checker=c.FORMATS).iter_errors(value)
    c._require(next(errors, None) is None, 'retrieval shape in ' + name)
    c._no_secret_keys(value)
    if name == 'RetrievalProtocol':
        _protocol(value)
        if version == 2:
            _protocol_v2(value)
    if name == 'SelectionTrace':
        _trace(value)
        c._require(value['protocol_id'] in PROTOCOL_IDS.values(), 'unknown protocol_id')


def _protocol(p):
    s = p['splits']
    c._require(s['held_out_below'] < s['modulus'], 'held-out residue range')
    k = p['k']
    c._require(k['grid'] == sorted(k['grid']) and k['primary'] in k['grid'], 'k grid/primary')
    c._require(p['pilot']['k'] == k['primary'], 'pilot uses primary k')
    c._require(p['fusion']['weights'] == [1, 1], 'unequal fusion weights')
    r = p['attempt_count_rule']
    c._require(r['min_repetitions'] <= r['max_repetitions'], 'repetition bounds')
    h = p['hierarchy']
    ids = [d['domain_id'] for d in h['core_domains']]
    c._require(ids == sorted(ids) and len(set(ids)) == len(ids), 'domains not unique/ascending')
    c._require(set(ids) == {t['domain'] for t in c.CATALOG['tools']}, 'core domains differ from catalog')
    c._require(h['max_domains'] < len(ids), 'routing selects every domain')
    c._require(f"at most {h['max_domains']} " in h['routing_system_prompt'], 'routing prompt max mismatch')
    c._require(str(h['max_domains']) in h['routing_system_prompt'], 'routing prompt max mismatch')
    c._require(len(c.CATALOG['tools']) == p['catalogs']['sizes'][0], 'core catalog size')
    dev = p['embedders']['development']
    c._require(c.canonical_hash(dev['identity']) == dev['config_sha256'], 'dev embedder hash')
    prod = p['embedders']['production']
    if prod['status'] == 'unresolved':
        c._require(dev['identity']['model_id'] not in {x['model_id'] for x in prod['candidates']},
                   'dev embedder offered as production')


def routing_domains(p):
    """Every routable domain of a protocol, ascending by ID."""
    h = p['hierarchy']
    return sorted(h['core_domains'] + h.get('breadth_domains', []), key=lambda d: d['domain_id'])


def _protocol_v2(p):
    v1 = c.load_file(c.ROOT / PROTOCOL_FILE)
    c._require(set(p) == set(v1), 'v2 protocol keys differ from v1')
    for key in set(p) - V2_CHANGED - {'hierarchy', 'catalogs'}:
        c._require(p[key] == v1[key], 'v2 protocol changes frozen v1 section ' + key)
    for section, changed in (('hierarchy', V2_HIERARCHY_CHANGED), ('catalogs', V2_CATALOGS_CHANGED)):
        a, b = p[section], v1[section]
        c._require(set(a) - changed == set(b) - changed, 'v2 protocol keys differ from v1 in ' + section)
        for key in set(a) - changed:
            c._require(a[key] == b[key], f'v2 protocol changes frozen v1 field {section}.{key}')
    h = p['hierarchy']
    breadth = [d['domain_id'] for d in h['breadth_domains']]
    core = [d['domain_id'] for d in h['core_domains']]
    c._require(breadth == sorted(breadth) and len(set(breadth)) == V2_BREADTH_COUNT, 'breadth domains not unique/ascending')
    c._require(not set(breadth) & set(core), 'breadth domain shadows a core domain')
    c._require(h['max_domains'] == 3 and h['max_domains'] < len(core) + len(breadth), 'v2 max_domains')
    expected = v1['hierarchy']['routing_system_prompt'].replace('at most 2 ', 'at most 3 ')
    c._require(h['routing_system_prompt'] == expected, 'v2 routing prompt differs from v1 beyond max_domains')
    descriptions = [d['description'] for d in routing_domains(p)]
    c._require(all('\n' not in x and '\r' not in x for x in descriptions), 'domain description line break')


def _trace(t):
    c._require(t['exposed_ids'] == [] or set(t['exposed_ids']) <= set(t['candidate_ids']), 'exposed unauthorized tool')
    c._require(len(t['scores']) == len(t['exposed_ids']), 'scores/exposure length')
    c._require(t['candidate_ids'] == sorted(t['candidate_ids']), 'candidates not ID-sorted')
    for i in range(1, len(t['scores'])):
        prev, cur = t['scores'][i - 1], t['scores'][i]
        c._require(prev > cur or (prev == cur and t['exposed_ids'][i - 1] < t['exposed_ids'][i]), 'tie order')
    if t['strategy'] == 'full_context':
        c._require(t['exposed_ids'] == t['candidate_ids'], 'full context truncated')
        c._require(t['embedding_calls'] == t['model_calls'] == 0 and t['index_sha256'] == '', 'full context cost')
    if t['strategy'] != 'hierarchical':
        c._require(t['model_calls'] == 0 and t['prompt_tokens'] == t['completion_tokens'] == 0, 'routing cost on non-hierarchical')


def family_of(task_id):
    return re.sub(r'-[0-9]+$', '', task_id)


def split_for(protocol, task_id):
    """Hash assignment for a new task family. Families already recorded in a
    frozen contract or observed in any run stay development-only."""
    s = protocol['splits']
    digest = hashlib.sha256((s['salt'] + ':' + family_of(task_id)).encode('utf-8')).hexdigest()
    return 'held_out' if int(digest[:s['hex_prefix_chars']], 16) % s['modulus'] < s['held_out_below'] else 'development'


def load_protocol(version=1):
    value = c.load_file(c.ROOT / PROTOCOL_FILES[version])
    validate('RetrievalProtocol', value, version)
    c._require(value['protocol_id'] == PROTOCOL_IDS[version], 'protocol_id does not match its file')
    return value
