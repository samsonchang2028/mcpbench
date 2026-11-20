"""Offline checks for the frozen T026 retrieval protocol; no selector or model runs."""
from copy import deepcopy
import hashlib
import unittest

from contracts import validate as c
from contracts import retrieval_validate as r


class RetrievalContracts(unittest.TestCase):
    def setUp(self):
        self.protocol = r.load_protocol()
        self.trace = c.load_file(c.ROOT / 'retrieval/v1/selection-trace.example.json')

    def reject(self, name, value):
        with self.assertRaises(c.ContractError):
            r.validate(name, value)

    def mutated(self, path, value):
        p = deepcopy(self.protocol)
        node = p
        for key in path[:-1]:
            node = node[key]
        node[path[-1]] = value
        return p

    def test_manifest_hashes_and_examples(self):
        m = c.load_file(c.ROOT / 'manifest.json')['retrieval_v1']
        for f, h in [('schema_file', 'schema_sha256'), ('protocol_file', 'protocol_sha256')]:
            self.assertEqual(m[h], hashlib.sha256((c.ROOT / m[f]).read_bytes()).hexdigest())
        self.assertEqual(m['schema_id'], r.SCHEMA['$id'])
        self.assertEqual(set(m['entrypoints']), r.ENTRYPOINTS)
        self.assertEqual({e['file'] for e in m['examples']},
                         {str(p.relative_to(c.ROOT)) for p in (c.ROOT / 'retrieval/v1').glob('*.json')} - {m['schema_file']})
        for e in m['examples']:
            with self.subTest(file=e['file']):
                r.validate(e['contract'], c.load_file(c.ROOT / e['file']))

    def test_frozen_parameters(self):
        p = self.protocol
        self.assertTrue(p['frozen_before_live_strategy_data'])
        self.assertEqual((p['k']['primary'], p['k']['grid']), (5, [3, 5, 10]))
        self.assertEqual((p['keyword']['k1_milli'], p['keyword']['b_milli']), (1200, 750))
        self.assertEqual((p['fusion']['method'], p['fusion']['constant']), ('rrf', 60))
        self.assertEqual(p['tie_break'], 'score_desc_then_tool_id_bytewise_asc')
        self.assertEqual(p['hierarchy']['max_domains'], 2)
        self.assertFalse(p['missing_index']['full_context_fallback'])
        self.assertFalse(p['prefilter']['permissions_from_embeddings'])
        self.assertEqual(p['embedders']['production']['status'], 'unresolved')
        r.validate('EmbedderIdentity', p['embedders']['development']['identity'])

    def test_negative_protocols(self):
        for path, value in [
            (('k', 'primary'), 4),
            (('pilot', 'k'), 3),
            (('fusion', 'weights'), [2, 1]),
            (('missing_index', 'full_context_fallback'), True),
            (('prefilter', 'permissions_from_embeddings'), True),
            (('prefilter', 'order'), 'after_ranking'),
            (('query', 'history_policy'), 'full_history'),
            (('splits', 'held_out_tuning'), True),
            (('splits', 'held_out_below'), 10),
            (('budgets', 'identical_across_strategies'), False),
            (('index', 'vector_database_service'), True),
            (('hierarchy', 'routing_retries'), 1),
            (('hierarchy', 'max_domains'), 5),
            (('hierarchy', 'core_domains'), self.protocol['hierarchy']['core_domains'][:4]),
            (('embedders', 'development', 'config_sha256'), '0' * 64),
            (('embedders', 'development', 'identity', 'dimension'), 512),
            (('frozen_before_live_strategy_data',), False),
            (('strategies',), ['full_context', 'semantic_top_k', 'hybrid']),
        ]:
            with self.subTest(path=path):
                self.reject('RetrievalProtocol', self.mutated(path, value))
        p = deepcopy(self.protocol)
        p['embedders']['production']['candidates'] = [
            {'model_id': 'mcpbench-dev-hash', 'dimension': 256, 'acquisition': 'gated_local_pull_and_review'},
            p['embedders']['production']['candidates'][0]]
        self.reject('RetrievalProtocol', p)
        p = deepcopy(self.protocol)
        p['extra'] = 1
        self.reject('RetrievalProtocol', p)

    def test_resolved_production_embedder_shape(self):
        p = deepcopy(self.protocol)
        p['embedders']['production'] = dict(status='resolved', resolved_on='2026-12-01', model_id='ollama:nomic-embed-text',
                                            version='v1.5', dimension=768, normalization='l2', digest='a' * 64,
                                            config_sha256='b' * 64, review='synthetic shape check only')
        r.validate('RetrievalProtocol', p)
        del p['embedders']['production']['digest']
        self.reject('RetrievalProtocol', p)

    def test_negative_traces(self):
        bad = [
            dict(exposed_ids=self.trace['exposed_ids'] + ['billing_create_draft_invoice'], scores=self.trace['scores'] + [0]),
            dict(exposed_ids=self.trace['exposed_ids'][:3], scores=[0, 0, 0]),
            dict(exposed_ids=list(reversed(self.trace['exposed_ids'])), candidate_ids=self.trace['candidate_ids']),
            dict(scores=self.trace['scores'][:-1]),
            dict(model_calls=1),
            dict(embedding_calls=1),
            dict(strategy='mystery'),
        ]
        for change in bad:
            with self.subTest(change=sorted(change)):
                self.reject('SelectionTrace', {**self.trace, **change})
        ranked = {**self.trace, 'strategy': 'semantic_top_k', 'exposed_ids': ['billing_list_items', 'billing_get_customer'],
                  'scores': [0.9, 0.9], 'embedding_calls': 1, 'embedder_config_sha256': 'c' * 64, 'index_sha256': 'd' * 64}
        self.reject('SelectionTrace', ranked)  # tie not broken by ascending tool ID
        ranked['exposed_ids'] = ['billing_get_customer', 'billing_list_items']
        r.validate('SelectionTrace', ranked)

    def test_split_rule(self):
        self.assertEqual(r.family_of('draft-invoice-001'), 'draft-invoice')
        self.assertEqual(r.split_for(self.protocol, 'x-1'), r.split_for(self.protocol, 'x-2'))
        splits = [r.split_for(self.protocol, f'family_{i}') for i in range(200)]
        self.assertTrue(40 <= splits.count('held_out') <= 80)
        # Previously recorded tasks keep their frozen development labels.
        for name in ('task', 'read-task'):
            self.assertEqual(c.load_file(c.ROOT / f'v1/{name}.example.json')['split'], 'development')


if __name__ == '__main__':
    unittest.main()
