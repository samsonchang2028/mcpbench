"""Offline validation of the frozen T026 retrieval comparison protocol.

Shape plus cross-field invariants only. Validity proves neither a working
selector nor any observed strategy result.
"""
import hashlib
import json
import re

from referencing import Resource

from . import validate as c

SCHEMA = json.loads((c.ROOT / 'retrieval/v1/schema.json').read_text())
REGISTRY = c.REGISTRY.with_resource(SCHEMA['$id'], Resource.from_contents(SCHEMA))
ENTRYPOINTS = frozenset(SCHEMA['$defs'])
PROTOCOL_FILE = 'retrieval/v1/protocol.json'


def validate(name, value):
    c._require(name in ENTRYPOINTS, 'unknown retrieval contract')
    c._walk(value)
    errors = c.StrictValidator({'$ref': SCHEMA['$id'] + '#/$defs/' + name}, registry=REGISTRY,
                               format_checker=c.FORMATS).iter_errors(value)
    c._require(next(errors, None) is None, 'retrieval shape in ' + name)
    c._no_secret_keys(value)
    if name == 'RetrievalProtocol':
        _protocol(value)
    if name == 'SelectionTrace':
        _trace(value)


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
    c._require(str(h['max_domains']) in h['routing_system_prompt'], 'routing prompt max mismatch')
    c._require(len(c.CATALOG['tools']) == p['catalogs']['sizes'][0], 'core catalog size')
    dev = p['embedders']['development']
    c._require(c.canonical_hash(dev['identity']) == dev['config_sha256'], 'dev embedder hash')
    prod = p['embedders']['production']
    if prod['status'] == 'unresolved':
        c._require(dev['identity']['model_id'] not in {x['model_id'] for x in prod['candidates']},
                   'dev embedder offered as production')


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


def load_protocol():
    value = c.load_file(c.ROOT / PROTOCOL_FILE)
    validate('RetrievalProtocol', value)
    return value
