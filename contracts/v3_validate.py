"""Cross-field invariants of the v3 contract batch (AgentRequest v3, Event v3
retrieval.completed, StrategyBudgets). Called from validate.validate after the
closed v3 schema check. Validity proves no selector ran and no strategy result.
"""
import json

from . import validate as c

PROTOCOL = json.loads((c.ROOT / 'retrieval/v1/protocol.json').read_text())
# T049: retrieval.completed may name protocol v2 (breadth catalogs, max_domains 3).
PROTOCOLS = {p['protocol_id']: p for p in (PROTOCOL, json.loads((c.ROOT / 'retrieval/v2/protocol.json').read_text()))}
HOSTED = json.loads((c.ROOT / 'hosted/v1/schema.json').read_text())
DEV_EMBEDDER = PROTOCOL['embedders']['development']
_MANIFEST = json.loads((c.ROOT / 'manifest.json').read_text())['retrieval_embedder_production']
PRODUCTION_EMBEDDER = json.loads((c.ROOT / _MANIFEST['file']).read_text())['identity']
RANKED = {'semantic_top_k', 'hybrid', 'hierarchical'}
FULL = {'smoke3', 'full_context'}
DETAIL_KIND = {'full_context': 'none', 'semantic_top_k': 'semantic', 'hybrid': 'hybrid', 'hierarchical': 'hierarchical'}
# The ten-tool contract catalog is the only catalog whose tool domains this
# validator can see; scaled catalogs are checked against their snapshot by Go.
# Requests and events carry the canonical catalog hash (not the file hash that
# catalog snapshots and indexes record).
CONTRACT_CATALOG_HASH = c.canonical_hash(c.CATALOG)
DOMAIN_OF = {t['name']: t['domain'] for t in c.CATALOG['tools']}


def strategy_of(exposure):
    return 'full_context' if exposure in FULL else exposure


def _pins(exposure, size, k, index, embedder):
    if exposure == 'smoke3':
        c._require(size == 10, 'smoke exposure outside the ten-tool catalog')
    if exposure in FULL:
        c._require(k is None and index is None and embedder is None, 'full-context exposure carries index pins')
    else:
        c._require(k in PROTOCOL['k']['grid'] and index is not None and embedder is not None, 'ranked exposure lacks k/index/embedder pins')


def semantics(name, value):
    if name == 'AgentRequest':
        _request(value)
    elif name == 'Event' and value['event_type'] == 'retrieval.completed':
        _retrieval(value['data'])
    elif name == 'StrategyBudgets':
        _budgets(value)


def _request(q):
    r = q['retrieval']
    c._require(q['strategy'] == strategy_of(r['exposure']), 'strategy does not match exposure')
    # AgentRequest v3 carries only the frozen native budget (v1 Budgets, 4096
    # context tokens). Ten-tool full context does not fit it: explicit exclusion.
    c._require(r['exposure'] != 'full_context', 'full_context excluded from native budget')
    _pins(r['exposure'], r['catalog_size'], r['k'], r['index_sha256'], r['embedder_config_sha256'])


def _retrieval(d):
    exposure, strategy, size = d['exposure'], d['strategy'], d['catalog_size']
    c._require(strategy == strategy_of(exposure), 'strategy does not match exposure')
    _pins(exposure, size, d['k'], d['index_sha256'], d['embedder_config_sha256'])
    c._require((d['embedder'] is None) == (d['embedder_config_sha256'] is None), 'embedder label/pin mismatch')
    emb = d['embedder']
    if emb is not None:
        c._require(emb['config_sha256'] == d['embedder_config_sha256'], 'embedder label hash mismatch')
        if emb['model_id'] == DEV_EMBEDDER['identity']['model_id']:
            c._require(emb['config_sha256'] == DEV_EMBEDDER['config_sha256'] and emb['development_only'], 'development embedder not labelled')
        c._require(not (emb['development_only'] and d['semantic_findings']), 'development embedder reported as semantic finding')
        # Only the registered production embedder can be a non-development label.
        production = {k: emb[k] for k in PRODUCTION_EMBEDDER} == PRODUCTION_EMBEDDER
        c._require(emb['development_only'] or production, 'unregistered production embedder')
        c._require(not production or not emb['development_only'], 'production embedder labelled development')
        c._require(d['semantic_findings'] == production, 'semantic finding label does not match the embedder')
    else:
        c._require(not d['semantic_findings'], 'semantic finding without embedder')
    exposed, authorized = d['exposed_tool_ids'], d['authorized_tool_ids']
    c._require(len(authorized) + d['denied_count'] <= size, 'candidates exceed catalog size')
    if d['catalog_hash'] == CONTRACT_CATALOG_HASH:
        c._require(size == 10 and set(authorized) <= set(DOMAIN_OF), 'tool outside the contract catalog')
    # smoke3 keeps the legacy MCP list order; every other exposure ranks over
    # candidates in tool-ID order.
    c._require(exposure == 'smoke3' or authorized == sorted(authorized), 'authorized candidates not in tool-ID order')
    c._require([s['tool_id'] for s in d['selected']] == exposed, 'selected/exposed mismatch')
    scores = [s['score'] for s in d['selected']]
    if exposure == 'full_context':
        c._require(exposed == authorized, 'full context truncated or unordered')
    if exposure == 'smoke3':
        c._require(exposed == authorized, 'smoke exposure differs from authorized list')
    if exposure in FULL:
        c._require(all(s == 0 for s in scores), 'full context carries scores')
    else:
        c._require(len(exposed) <= d['k'], 'exposure exceeds k')
        for i in range(1, len(scores)):
            c._require(scores[i - 1] > scores[i] or (scores[i - 1] == scores[i] and exposed[i - 1] < exposed[i]), 'tie order')
    cost = d['cost']
    if strategy != 'hierarchical':
        c._require(cost['model_calls'] == cost['routing_prompt_tokens'] == cost['routing_completion_tokens'] == 0, 'routing cost on non-hierarchical')
    if exposure in FULL:
        c._require(cost['embedding_calls'] == 0 and cost['embedding_tokens'] in (None, 0), 'embedding cost on full context')
    if cost['model_calls'] == 0:
        c._require(cost['routing_prompt_tokens'] == cost['routing_completion_tokens'] == 0, 'routing tokens without call')
    detail = d['detail']
    c._require(detail['kind'] == DETAIL_KIND[strategy], 'detail kind does not match strategy')
    c._require(('hybrid' in detail) == (detail['kind'] == 'hybrid') and ('routing' in detail) == (detail['kind'] == 'hierarchical'), 'detail sections do not match kind')
    if 'hybrid' in detail:
        cands = detail['hybrid']['candidates']
        c._require({x['tool_id'] for x in cands} == set(authorized) and len(cands) == len(authorized), 'hybrid candidates differ from authorized')
        c._require([x['fused_rank'] for x in cands] == list(range(1, len(cands) + 1)), 'hybrid fused ranks')
        c._require([x['tool_id'] for x in cands][:len(exposed)] == exposed, 'hybrid exposure is not the fused prefix')
        c._require(detail['hybrid']['keyword_list_len'] == sum(1 for x in cands if x['bm25_rank'] > 0), 'keyword list length')
        c._require(detail['hybrid']['vector_list_len'] == len(cands) and all(x['vector_rank'] > 0 for x in cands), 'vector list length')
    if 'routing' in detail:
        rt = detail['routing']
        c._require(rt['offered_domains'] == sorted(rt['offered_domains']) and rt['chosen_domains'] == sorted(rt['chosen_domains']), 'domains unordered')
        c._require(set(rt['chosen_domains']) <= set(rt['offered_domains']), 'chosen domain not offered')
        c._require(len(rt['chosen_domains']) <= PROTOCOLS[d['protocol_id']]['hierarchy']['max_domains'], 'more chosen domains than the protocol allows')
        c._require(rt['model_calls'] == cost['model_calls'] and rt['prompt_tokens'] == cost['routing_prompt_tokens'] and rt['completion_tokens'] == cost['routing_completion_tokens'], 'routing detail/cost mismatch')
        routed = rt['outcome'] == 'routed'
        c._require(routed == (rt['model_calls'] == 1) and routed == bool(rt['chosen_domains']) and routed == (rt['request_sha256'] != ''), 'routing outcome inconsistent')
        c._require(routed or (not rt['offered_domains'] and not exposed), 'unrouted selection exposed tools')
        if size == 10 and d['catalog_hash'] == CONTRACT_CATALOG_HASH:
            c._require(all(DOMAIN_OF.get(t) in rt['chosen_domains'] for t in exposed), 'exposed tool outside chosen domains')


def _budgets(b):
    budgets = HOSTED['$defs']['HostedRequest']['properties']['budgets']
    # Context/output budgets are profile-dependent in hosted/v1 (anyOf). This
    # comparison profile restates P1, the first branch; the Gemma P2 profile is
    # a probe-only hosted profile and is not part of the strategy-budgets set.
    hosted = {k: v if 'const' in v else budgets['anyOf'][0]['properties'][k] for k, v in budgets['properties'].items()}
    native = c.SCHEMA['$defs']['Budgets']['properties']
    model = c.SCHEMA['$defs']['Model']['properties']
    profiles = {p['profile']: p for p in b['profiles']}
    c._require(set(profiles) == {'hosted_openrouter_v1', 'native_ollama_v1'}, 'budget profiles')
    for name, frozen, source in [('hosted_openrouter_v1', hosted, 'hosted/v1#HostedRequest.budgets'), ('native_ollama_v1', native, 'v1#Budgets')]:
        p = profiles[name]
        c._require(p['source_contract'] == source, 'budget source contract')
        # Budgets are restated from their frozen contracts, never changed.
        c._require((p['total_context_tokens'], p['completion_tokens'], p['model_requests'], p['tool_calls'], p['task_timeout_ms'])
                   == tuple(frozen[k]['const'] for k in ['context_tokens', 'output_tokens', 'model_turns', 'tool_calls', 'task_timeout_ms']),
                   'restated budget differs from frozen contract')
        c._require(p['input_tokens_upper_bound'] == p['total_context_tokens'] - p['completion_tokens'], 'input bound')
        c._require(len(excluded_of(p)) == len(p['excluded']), 'duplicate exclusion')
        c._require(not any(x['exposure'] in p['exposures'] and x['k'] is None for x in p['excluded']), 'exposure both admitted and excluded')
    c._require((model['context_tokens']['const'], model['output_tokens']['const']) == (native['context_tokens']['const'], native['output_tokens']['const']), 'native model budget')
    h, n = profiles['hosted_openrouter_v1'], profiles['native_ollama_v1']
    four = {'full_context', 'semantic_top_k', 'hybrid', 'hierarchical'}
    # Overflow at large catalogs is an outcome, never an exclusion (protocol v1).
    c._require(h['comparison_eligible'] and four <= set(h['exposures']) and not h['excluded'], 'hosted profile must admit all four strategies')
    from .hosted_validate import PROFILES
    p1 = PROFILES['p1-gpt-oss-20b-8k']
    c._require(h['model_id'] == p1['model_id'] and h['input_tokens_upper_bound'] == p1['input_tokens_upper_bound'], 'hosted input bound')
    c._require(not n['comparison_eligible'] and ('full_context', 10, None) in excluded_of(n), 'native ten-tool exclusion missing')


def excluded_of(profile):
    return {(x['exposure'], x['catalog_size'], x['k']) for x in profile['excluded']}
