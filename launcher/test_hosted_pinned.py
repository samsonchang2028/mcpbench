"""LV2 pinned-strategy hosted launch: offline, no Docker, SQL service, network or key."""
from copy import deepcopy
import hashlib
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from contracts.hosted_validate import BASE_ARGV, INDEX_TARGET, validate as validate_hosted
from contracts.hosted_runtime_validate import validate as validate_runtime
from contracts.retrieval_validate import validate as validate_retrieval
from contracts.validate import canonical_bytes, canonical_hash, load_bytes, load_file, validate
from eval.runner.artifacts import Artifacts, wire_bytes
from eval.runner.hosted import join_core
from eval.runner.test_lifecycle import ScriptedBackend
from launcher.hosted import HostedDockerTransport
from launcher.hosted_ledger import HostedLedger
from launcher.hosted_retrieval import STRATEGIES, load_selection, select_retrieval
from launcher.test_hosted import FakeProofs, SyntheticLauncher, SyntheticTransport
from launcher.test_hosted_ledger import fictional_verifier
from launcher.test_run import Clock

ROOT = Path(__file__).resolve().parents[1]
PROD = 'catalog/v1/ten-tool.prod-index.json'
DEV = 'catalog/v1/ten-tool.dev-index.json'
PROD_MANIFEST = load_file(ROOT/'catalog/v1/ten-tool.prod-index.manifest.json')
DEV_MANIFEST = load_file(ROOT/'catalog/v1/ten-tool.dev-index.manifest.json')
EXAMPLE = {'full_context': 'full-context', 'semantic_top_k': 'semantic', 'hybrid': 'hybrid', 'hierarchical': 'hierarchical'}
IMAGES = {'agent': 'sha256:'+'a'*64, 'evaluator': 'sha256:'+'b'*64, 'mcp': 'sha256:'+'c'*64, 'gateway': 'sha256:'+'d'*64}
CONTROL = {'database.json': b'{}', 'controller.pgpass': b'fictional-controller', 'grader.pgpass': b'fictional-grader'}
UID1000 = os.getuid() == 1000 and os.getgid() == 1000


def selection(strategy, index=PROD, reported=True):
    if strategy == 'full_context':
        return select_retrieval(strategy, catalog_size=10, k=None, index_file=None, reported=reported)
    return select_retrieval(strategy, catalog_size=10, k=5, index_file=index, reported=reported)


def selection_event(pin, stream, request, sequence):
    """Event v3 retrieval.completed for the pin, from the frozen v3 examples."""
    event = load_file(ROOT/f'contracts/v3/event-retrieval-{EXAMPLE[pin["exposure"]]}.example.json')
    event.update(run_id=request['run_id'], attempt_id=request['attempt_id'], stream_id=stream, event_id=f'agent-{sequence}', sequence=sequence)
    data = event['data']
    if pin['k'] is not None:
        body = load_bytes((ROOT/(PROD if pin['index_sha256'] == PROD_MANIFEST['index_sha256'] else DEV)).read_bytes())['body']
        production = not body['embedder']['model_id'].startswith('mcpbench-dev')
        data.update(index_sha256=pin['index_sha256'], embedder_config_sha256=pin['embedder_config_sha256'],
                    embedder=dict(body['embedder'], development_only=not production), semantic_findings=production)
    return event


def selection_trace(data):
    """retrieval/v1 SelectionTrace consistent with one retrieval.completed event."""
    cost = data['cost']
    return dict(strategy=data['strategy'], protocol_id=data['protocol_id'], catalog_hash=PROD_MANIFEST['catalog_sha256'],
                query_sha256=data['query_hash'], candidate_ids=sorted(data['authorized_tool_ids']), denied_count=data['denied_count'],
                exposed_ids=data['exposed_tool_ids'], scores=[row['score'] for row in data['selected']],
                embedder_config_sha256=data['embedder_config_sha256'] or '', index_sha256=data['index_sha256'] or '',
                embedding_calls=cost['embedding_calls'], model_calls=cost['model_calls'], prompt_tokens=cost['routing_prompt_tokens'],
                completion_tokens=cost['routing_completion_tokens'], duration_us=cost['duration_us'])


class CapturingTransport(SyntheticTransport):
    """Records the real Docker agent command, built while the verified sources are held."""
    def bind_hosted(self, sources, launch):
        super().bind_hosted(sources, launch)
        self.sources = sources

    def execute(self, child, phase, paths, timeout, quota):
        if child == 'agent':
            docker = HostedDockerTransport(IMAGES, '/fictional/service')
            docker.bind_hosted(self.sources, self.launch)
            self.agent_command = docker.command('agent', 'run', paths)
        return super().execute(child, phase, paths, timeout, quota)


class PinnedTransport(CapturingTransport):
    """The agent of a pinned run writes a v3-only stream and its selection trace."""
    def execute(self, child, phase, paths, timeout, quota):
        outcome = super().execute(child, phase, paths, timeout, quota)
        if child != 'agent':
            return outcome
        self.mounted_index = (paths['agent-input']/'transport/index.json').read_bytes() if (paths['agent-input']/'transport/index.json').exists() else None
        request = load_bytes((paths['agent-input']/'transport/request.json').read_bytes())['request']
        output = paths['agent-output']/'transport'
        finished = load_bytes((output/'events.jsonl').read_bytes())
        retrieval = selection_event(request['retrieval'], finished['stream_id'], request, 1)
        retrieval['timestamp'] = finished['timestamp']
        finished.update(schema_version=3, event_id='agent-2', sequence=2, elapsed_ms=retrieval['elapsed_ms']+20)
        (output/'events.jsonl').unlink()
        files = Artifacts(paths['agent-output'])
        files.write_bytes('transport/events.jsonl', b''.join(wire_bytes(e)+b'\n' for e in (retrieval, finished)))
        files.write('transport/selection-trace.json', selection_trace(retrieval['data']))
        return outcome


def lifecycle(root, pinned, transport_class=PinnedTransport):
    """One synthetic hosted lifecycle; identical clock, task, fixture and ledger per call."""
    os.chmod(root, 0o700); root = Path(root)
    keyroot = root/'keys'; keyroot.mkdir(mode=0o700)
    key = keyroot/'fictional'; key.write_bytes(b'FICTIONAL-TEST-NOT-A-CREDENTIAL'); key.chmod(0o400)
    parent = root/'runs'; parent.mkdir(mode=0o700)
    clock = Clock(); backend = ScriptedBackend(); transport = transport_class(clock, backend)
    operator = dict(hosted_config=load_file(ROOT/'contracts/hosted/v1/config.example.json'), key_ref='fictional-key-reference',
                    key_source_root=str(keyroot), key_file='fictional')
    ledger = HostedLedger.create(root/'ledger', key_ref=operator['key_ref'])
    launcher = SyntheticLauncher(parent, transport, ledger, operator, proofs=FakeProofs(), settlement_verifier=fictional_verifier,
                                 monotonic=clock.mono, wall=clock.wall, selection=pinned)
    try:
        final = launcher.run(backend.task, backend.fixture, dict(mapping=deepcopy(backend.mapping), idempotency_key=backend.scope.idempotency_key), CONTROL)
        return launcher, transport, backend, ledger, final
    except BaseException:
        ledger.close(); raise


class SelectionTests(unittest.TestCase):
    def test_pins_are_derived_from_committed_bytes(self):
        full = selection('full_context')
        self.assertEqual(full.pin(), dict(exposure='full_context', catalog_size=10, k=None, index_sha256=None, embedder_config_sha256=None))
        self.assertIsNone(full.index_bytes)
        for strategy in STRATEGIES[1:]:
            with self.subTest(strategy=strategy):
                value = selection(strategy)
                self.assertEqual(value.index_bytes, (ROOT/PROD).read_bytes())
                self.assertEqual(value.pin(), dict(exposure=strategy, catalog_size=10, k=5, index_sha256=PROD_MANIFEST['index_sha256'],
                                                   embedder_config_sha256=load_file(ROOT/'contracts/manifest.json')['retrieval_embedder_production']['config_sha256']))
                self.assertEqual(value.argv, BASE_ARGV+f' --exposure {strategy} --index {INDEX_TARGET}')
        dev = selection('hybrid', DEV, reported=False)
        self.assertEqual((dev.index_sha256, dev.embedder_config_sha256), (DEV_MANIFEST['index_sha256'], DEV_MANIFEST['embedder_config_sha256']))

    def test_scaled_catalog_selections(self):
        # T033: hash-pinned scaled catalogs are served (MCP --catalog-size, agent served sizes).
        full = select_retrieval('full_context', catalog_size=100, k=None, index_file=None, reported=False)
        self.assertEqual(full.pin()['catalog_size'], 100)
        for size in (100, 1000):
            manifest = load_file(ROOT/f'catalog/scaled/{size}.prod-index.manifest.json')
            with self.subTest(size=size):
                value = select_retrieval('hybrid', catalog_size=size, k=5, index_file=f'catalog/scaled/{size}.prod-index.json', reported=False)
                self.assertEqual((value.pin()['catalog_size'], value.index_sha256), (size, manifest['index_sha256']))

    def test_closed_selection_rejections(self):
        cases = [
            ('unknown strategy', 'hosted_retrieval_strategy', lambda: select_retrieval('smoke3', catalog_size=10, k=None, index_file=None, reported=True)),
            ('ten-tool index at 1000', 'hosted_retrieval_index_stale', lambda: select_retrieval('hybrid', catalog_size=1000, k=5, index_file=PROD, reported=True)),
            ('scaled index at 10', 'hosted_retrieval_index_stale', lambda: select_retrieval('hybrid', catalog_size=10, k=5, index_file='catalog/scaled/100.prod-index.json', reported=True)),
            ('other size', 'hosted_retrieval_catalog_size', lambda: select_retrieval('hybrid', catalog_size=50, k=5, index_file=PROD, reported=True)),
            ('bool size', 'hosted_retrieval_catalog_size', lambda: select_retrieval('hybrid', catalog_size=True, k=5, index_file=PROD, reported=True)),
            ('full context k', 'hosted_retrieval_full_context_pins', lambda: select_retrieval('full_context', catalog_size=10, k=5, index_file=None, reported=True)),
            ('full context index', 'hosted_retrieval_full_context_pins', lambda: select_retrieval('full_context', catalog_size=10, k=None, index_file=PROD, reported=True)),
            ('ranked k missing', 'hosted_retrieval_k', lambda: select_retrieval('semantic_top_k', catalog_size=10, k=None, index_file=PROD, reported=True)),
            ('ranked k off grid', 'hosted_retrieval_k', lambda: select_retrieval('semantic_top_k', catalog_size=10, k=4, index_file=PROD, reported=True)),
            ('index missing', 'hosted_retrieval_index_unregistered', lambda: select_retrieval('hybrid', catalog_size=10, k=5, index_file=None, reported=True)),
            ('vectors file', 'hosted_retrieval_index_unregistered', lambda: select_retrieval('hybrid', catalog_size=10, k=5, index_file='catalog/v1/ten-tool.prod-vectors.json', reported=True)),
            ('traversal', 'hosted_retrieval_index_unregistered', lambda: select_retrieval('hybrid', catalog_size=10, k=5, index_file='catalog/v1/../v1/ten-tool.prod-index.json', reported=True)),
            ('absolute', 'hosted_retrieval_index_unregistered', lambda: select_retrieval('hybrid', catalog_size=10, k=5, index_file=str(ROOT/PROD), reported=True)),
            ('reported dev index', 'hosted_retrieval_reported_requires_production', lambda: select_retrieval('hierarchical', catalog_size=10, k=5, index_file=DEV, reported=True)),
            ('reported not bool', 'hosted_retrieval_reported', lambda: select_retrieval('hierarchical', catalog_size=10, k=5, index_file=PROD, reported=1)),
        ]
        for name, code, call in cases:
            with self.subTest(name):
                with self.assertRaises(ValueError) as caught:
                    call()
                self.assertEqual(str(caught.exception), code)

    def repo_copy(self, root):
        for relative in ('catalog/v1', 'contracts/retrieval', 'internal/retrieval/embed'):
            shutil.copytree(ROOT/relative, Path(root)/relative)
        for relative in ('contracts/manifest.json', 'contracts/v1/catalog.json'):
            (Path(root)/relative).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT/relative, Path(root)/relative)
        return Path(root)

    def test_index_tamper_and_mismatch_rejected(self):
        original = (ROOT/PROD).read_bytes()
        envelope = load_bytes(original)
        retitled = deepcopy(envelope); retitled['body']['catalog_version'] = '2'
        rehashed = deepcopy(retitled); rehashed['index_sha256'] = hashlib.sha256(canonical_bytes(rehashed['body'])).hexdigest()
        cases = [
            ('body edited, recorded hash kept', canonical_bytes(retitled)+b'\n', 'hosted_retrieval_index_tampered'),
            ('body edited and rehashed', canonical_bytes(rehashed)+b'\n', 'hosted_retrieval_index_mismatch'),
            ('non-canonical bytes', original.replace(b'{', b'{ ', 1), 'hosted_retrieval_index_corrupt'),
            ('extra envelope field', canonical_bytes(dict(envelope, extra=1))+b'\n', 'hosted_retrieval_index_corrupt'),
        ]
        for name, raw, code in cases:
            with self.subTest(name), tempfile.TemporaryDirectory() as root:
                root = self.repo_copy(root)
                (root/PROD).write_bytes(raw)
                with self.assertRaises(ValueError) as caught:
                    select_retrieval('semantic_top_k', catalog_size=10, k=5, index_file=PROD, reported=True, root=root)
                self.assertEqual(str(caught.exception), code)
        with tempfile.TemporaryDirectory() as root:
            root = self.repo_copy(root)
            manifest = load_file(root/'catalog/v1/ten-tool.prod-index.manifest.json')
            manifest['embedder_config_sha256'] = DEV_MANIFEST['embedder_config_sha256']
            (root/'catalog/v1/ten-tool.prod-index.manifest.json').write_bytes(canonical_bytes(manifest))
            with self.assertRaises(ValueError) as caught:
                select_retrieval('hybrid', catalog_size=10, k=5, index_file=PROD, reported=True, root=root)
            self.assertEqual(str(caught.exception), 'hosted_retrieval_embedder_mismatch')
        with tempfile.TemporaryDirectory() as root:
            root = self.repo_copy(root)
            (root/'internal/retrieval/embed/production.json').write_bytes(b'{}')
            with self.assertRaises(ValueError) as caught:
                select_retrieval('hybrid', catalog_size=10, k=5, index_file=PROD, reported=True, root=root)
            self.assertEqual(str(caught.exception), 'hosted_retrieval_embedder_pin')
        with tempfile.TemporaryDirectory() as root:
            root = self.repo_copy(root)
            (root/PROD).unlink(); (root/PROD).symlink_to(root/DEV)
            with self.assertRaises(OSError):
                select_retrieval('hybrid', catalog_size=10, k=5, index_file=PROD, reported=True, root=root)
        value = selection('semantic_top_k')
        value.verify_index_bytes(original)
        for raw in (canonical_bytes(rehashed)+b'\n', original[:-1], (ROOT/DEV).read_bytes()):
            with self.assertRaises(ValueError):
                value.verify_index_bytes(raw)
        with self.assertRaises(ValueError):
            selection('full_context').verify_index_bytes(original)

    def test_private_selection_file(self):
        with tempfile.TemporaryDirectory() as root:
            os.chmod(root, 0o700)
            path = Path(root)/'retrieval.json'
            body = dict(schema_version=1, kind='mcpbench.hosted-retrieval-selection', strategy='hybrid', catalog_size=10, k=5, index_file=PROD, reported=True)
            path.write_bytes(canonical_bytes(body)); path.chmod(0o600)
            self.assertEqual(load_selection(path).pin(), selection('hybrid').pin())
            for change in ({'extra': True}, {'kind': 'other'}, {'catalog_size': 100}):
                with self.subTest(change=change):
                    path.chmod(0o600); path.write_bytes(canonical_bytes(dict(body, **change)))
                    with self.assertRaises(ValueError):
                        load_selection(path)
            path.write_bytes(canonical_bytes(body)); path.chmod(0o644)
            with self.assertRaises(ValueError):
                load_selection(path)

    def test_launcher_rejects_untrusted_selection_objects(self):
        from launcher.hosted import HostedLauncher
        with self.assertRaises(ValueError):
            HostedLauncher('/nonexistent', None, None, {}, proofs=FakeProofs(), selection=selection('hybrid').pin())


def run_strategy(strategy, index=PROD, reported=True):
    """Run one pinned lifecycle and keep everything the assertions inspect."""
    with tempfile.TemporaryDirectory() as root:
        pinned = selection(strategy, index, reported)
        launcher, transport, backend, ledger, final = lifecycle(root, pinned)
        with ledger:
            command = HostedDockerTransport(IMAGES, '/fictional/service')
            command.bind_hosted(launcher.sources, transport.launch)
            verifier = command.command('verifier', 'verify', launcher.paths)
            files = launcher.files
            return dict(
                pinned=pinned, invocation=deepcopy(launcher.invocation), launch=deepcopy(transport.launch), final=final,
                agent=transport.agent_command, verifier=verifier, mounted_index=transport.mounted_index,
                manifest=launcher.host.load('journal/hosted-runtime-manifest.json'),
                evaluator=files.load('input/config.json'),
                bundle=files.load('evidence/hosted-bundle.json', 'HostedBundle'),
                metrics=files.load('evidence/hosted-metrics.json'),
                evaluation=Artifacts(launcher.paths['evaluator']).read(final['outputs']['evaluation'], 'EvaluationResult'),
                agent_request=load_bytes((launcher.paths['agent-input']/'transport/request.json').read_bytes()),
                streams={name: files.read_jsonl(path) for name, path in [('agent', 'events/agent.jsonl'), ('mcp', 'events/mcp.jsonl')]},
                fixture=backend.fixture, task=backend.task, ledger=ledger.snapshot(), tables_restored=backend.tables == backend.seed)


@unittest.skipUnless(UID1000, 'fixed launch identity requires UID/GID1000')
class PinnedLifecycleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.runs = {strategy: run_strategy(strategy) for strategy in STRATEGIES}

    def test_each_strategy_runs_end_to_end(self):
        for strategy, run in self.runs.items():
            with self.subTest(strategy=strategy):
                invocation, request = run['invocation'], run['invocation']['request']
                validate_hosted('HostedInvocationV2', invocation)
                self.assertEqual((invocation['schema_version'], request['schema_version'], request['strategy']), (2, 2, strategy))
                self.assertEqual(request['retrieval'], run['pinned'].pin())
                self.assertEqual(run['agent_request'], invocation)
                self.assertTrue(run['final']['original_pass'])
                self.assertTrue(run['evaluation']['comparison_valid'])
                self.assertTrue(run['tables_restored'])
                self.assertEqual(run['ledger']['grants'][0]['state'], 'settled')

    def test_launch_command_and_index_mount_per_strategy(self):
        base = BASE_ARGV.split()
        for strategy, run in self.runs.items():
            with self.subTest(strategy=strategy):
                launch, agent, ranked = run['launch'], run['agent'], strategy != 'full_context'
                validate_hosted('HostedLaunch', launch)
                self.assertEqual((launch['schema_version'], launch['strategy'], launch['index_sha256']), (2, strategy, run['pinned'].index_sha256))
                self.assertEqual(launch['argv'], run['pinned'].argv)
                suffix = ['--exposure', strategy] + (['--index', INDEX_TARGET] if ranked else [])
                self.assertEqual(agent[-len(base)-len(suffix):], base+suffix)
                mounts = [agent[i+1] for i, part in enumerate(agent) if part == '--mount']
                index_mounts = [m for m in mounts if f'dst={INDEX_TARGET}' in m]
                self.assertEqual(len(mounts), 5 if ranked else 4)
                self.assertEqual(len(index_mounts), int(ranked))
                if ranked:
                    self.assertTrue(index_mounts[0].endswith(',readonly'))
                    self.assertEqual(run['mounted_index'], (ROOT/PROD).read_bytes())
                    row = next(m for m in launch['mounts'] if m['target'] == INDEX_TARGET)
                    self.assertEqual((row['read_only'], row['size_bytes']), (True, len((ROOT/PROD).read_bytes())))
                else:
                    self.assertIsNone(run['mounted_index'])
                self.assertNotIn('--exposure', run['verifier'])
                self.assertNotIn(INDEX_TARGET, ' '.join(run['verifier']))

    def test_evidence_records_strategy_and_pin(self):
        for strategy, run in self.runs.items():
            with self.subTest(strategy=strategy):
                pin = run['pinned'].pin()
                manifest = run['manifest']
                validate_runtime('HostedRuntimeManifestV2', manifest)
                self.assertEqual((manifest['schema_version'], manifest['strategy'], manifest['retrieval'], manifest['index_file'], manifest['reported_run']),
                                 (2, strategy, pin, run['pinned'].index_file, True))
                self.assertEqual(manifest['invocation_hash'], canonical_hash(run['invocation']))
                validate_runtime('HostedEvaluatorConfig', run['evaluator'])
                bundle = run['bundle']
                self.assertEqual((bundle['schema_version'], bundle['request']['strategy'], bundle['launch']['strategy']), (2, strategy, strategy))
                self.assertEqual(bundle['selection_trace']['strategy'], strategy)
                validate_retrieval('SelectionTrace', bundle['selection_trace'])
                self.assertEqual((run['metrics']['strategy'], run['metrics']['retrieval'], run['metrics']['selection_complete']), (strategy, pin, True))
                self.assertTrue(all(row['schema_version'] == 3 for row in run['streams']['agent']))

    def test_strategies_share_every_fairness_input(self):
        """Only the strategy label and retrieval pin may differ between strategies."""
        reference = self.runs['full_context']
        for strategy, run in self.runs.items():
            with self.subTest(strategy=strategy):
                a, b = reference['invocation'], run['invocation']
                self.assertEqual(canonical_hash(b['config']), canonical_hash(a['config']))
                self.assertEqual(b['request']['config_hash'], a['request']['config_hash'])
                self.assertEqual(b['request']['budgets'], a['request']['budgets'])
                self.assertEqual(b['request']['principal_id'], a['request']['principal_id'])
                self.assertEqual(b['request']['prompt'], a['request']['prompt'])
                self.assertEqual(b['admission'], a['admission'])
                self.assertEqual(b['reserved_grant'], a['reserved_grant'])
                self.assertEqual(b['reserved_grant']['granted_nano_usd'], a['reserved_grant']['granted_nano_usd'])
                self.assertEqual(run['manifest']['fixture_hash'], reference['manifest']['fixture_hash'])
                self.assertEqual(run['manifest']['runtime_task_hash'], reference['manifest']['runtime_task_hash'])
                self.assertEqual(run['manifest']['hosted_config_hash'], reference['manifest']['hosted_config_hash'])
                self.assertEqual(run['fixture']['seed_hash'], reference['fixture']['seed_hash'])
                self.assertEqual(canonical_hash(run['task']), canonical_hash(reference['task']))
                differing = {k for k in set(a['request']) | set(b['request']) if a['request'].get(k) != b['request'].get(k)}
                self.assertEqual(differing, set() if strategy == 'full_context' else {'strategy', 'retrieval'})
                self.assertEqual({k for k in a if a[k] != b[k]}, set() if strategy == 'full_context' else {'request'})

    def test_v1_path_unchanged_without_selection(self):
        with tempfile.TemporaryDirectory() as root:
            launcher, transport, _, ledger, final = lifecycle(root, None, CapturingTransport)
            with ledger:
                invocation, launch = launcher.invocation, transport.launch
                validate('HostedInvocation', invocation)
                validate_hosted('HostedLaunch', launch)
                self.assertEqual((invocation['schema_version'], launch['schema_version'], launch['argv']), (1, 1, BASE_ARGV))
                self.assertEqual(len(launch['mounts']), 4)
                self.assertNotIn('retrieval', invocation['request'])
                self.assertEqual(launcher.runtime_manifest['schema_version'], 1)
                self.assertEqual(launcher.files.load('evidence/hosted-bundle.json')['schema_version'], 1)
                self.assertNotIn('strategy', launcher.files.load('evidence/hosted-metrics.json'))
                self.assertTrue(final['original_pass'])
                agent = transport.agent_command
                self.assertEqual(len([part for part in agent if part == '--mount']), 4)
                self.assertEqual(agent[-len(BASE_ARGV.split()):], BASE_ARGV.split())
                self.assertNotIn('--exposure', agent)
                # The pinned full-context invocation is this v1 invocation relabelled.
                pinned = deepcopy(self.runs['full_context']['invocation'])
                pinned['schema_version'] = pinned['request']['schema_version'] = 1
                pinned['request'].pop('retrieval')
                self.assertEqual(pinned, invocation)

    def test_tampered_index_copy_blocks_launch_before_reservation(self):
        import launcher.hosted as hosted_module
        write = hosted_module.write_index_copy
        def tamper(target, raw):
            return write(target, raw.replace(b'"n":10', b'"n":11'))
        with tempfile.TemporaryDirectory() as root, patch.object(hosted_module, 'write_index_copy', tamper):
            os.chmod(root, 0o700)
            keyroot = Path(root)/'keys'; keyroot.mkdir(mode=0o700)
            key = keyroot/'fictional'; key.write_bytes(b'FICTIONAL-TEST-NOT-A-CREDENTIAL'); key.chmod(0o400)
            parent = Path(root)/'runs'; parent.mkdir(mode=0o700)
            clock = Clock(); backend = ScriptedBackend(); transport = PinnedTransport(clock, backend)
            operator = dict(hosted_config=load_file(ROOT/'contracts/hosted/v1/config.example.json'), key_ref='fictional-key-reference',
                            key_source_root=str(keyroot), key_file='fictional')
            with HostedLedger.create(Path(root)/'ledger', key_ref=operator['key_ref']) as ledger:
                initial = ledger.snapshot()
                launcher = SyntheticLauncher(parent, transport, ledger, operator, proofs=FakeProofs(), monotonic=clock.mono,
                                             wall=clock.wall, selection=selection('hybrid'))
                with self.assertRaises(ValueError):
                    launcher.run(backend.task, backend.fixture, dict(mapping=deepcopy(backend.mapping), idempotency_key=backend.scope.idempotency_key), CONTROL)
                self.assertEqual(ledger.snapshot(), initial)
                self.assertFalse(any(call[0] == 'agent' for call in transport.calls))

    def test_evaluator_rejects_inconsistent_v3_selection_evidence(self):
        run = self.runs['hybrid']
        bundle, streams = run['bundle'], run['streams']
        self.assertTrue(join_core(bundle, streams))
        def stream_with(change):
            changed = deepcopy(streams)
            change(next(row for row in changed['agent'] if row['event_type'] == 'retrieval.completed'), changed)
            return changed
        cases = {
            'pin k differs': (bundle, stream_with(lambda e, _: e['data'].update(k=10))),
            'index differs': (bundle, stream_with(lambda e, _: e['data'].update(index_sha256='0'*64))),
            'exposure differs from trace': (bundle, stream_with(lambda e, _: e['data'].update(exposed_tool_ids=e['data']['exposed_tool_ids'][:4], selected=e['data']['selected'][:4]))),
            'trace missing for selection': (dict(deepcopy(bundle), selection_trace=None), streams),
            'v2 agent event in pinned stream': (bundle, stream_with(lambda _, s: s['agent'][-1].update(schema_version=2))),
        }
        for name, (candidate, changed) in cases.items():
            with self.subTest(name):
                with self.assertRaises((ValueError, KeyError)):
                    join_core(candidate, changed)
        dropped = deepcopy(streams)
        dropped['agent'] = [row for row in dropped['agent'] if row['event_type'] != 'retrieval.completed']
        dropped['agent'][0]['sequence'] = 1
        with self.assertRaisesRegex(ValueError, '^hosted_selection_trace$'):
            join_core(bundle, dropped)
        # A failed selection has neither event nor trace, but the stream stays v3.
        join_core(dict(deepcopy(bundle), selection_trace=None), dropped)
        dropped['agent'][0]['schema_version'] = 2
        with self.assertRaisesRegex(ValueError, '^hosted_pinned_stream_version$'):
            join_core(dict(deepcopy(bundle), selection_trace=None), dropped)

    def test_bundle_contract_binds_launch_request_and_trace(self):
        bundle = self.runs['semantic_top_k']['bundle']
        validate_hosted('HostedBundle', bundle)
        mutations = {
            'launch strategy relabelled': lambda b: b['launch'].update(strategy='hybrid', argv=self.runs['hybrid']['launch']['argv']),
            'launch index pin differs': lambda b: b['launch'].update(index_sha256=DEV_MANIFEST['index_sha256']),
            'trace strategy differs': lambda b: b['selection_trace'].update(strategy='hybrid'),
            'trace index differs': lambda b: b['selection_trace'].update(index_sha256=DEV_MANIFEST['index_sha256']),
            'v1 shape at v2': lambda b: b.pop('selection_trace'),
            'index mount dropped': lambda b: b['launch'].update(mounts=[m for m in b['launch']['mounts'] if m['target'] != INDEX_TARGET]),
        }
        for name, mutate in mutations.items():
            with self.subTest(name):
                bad = deepcopy(bundle); mutate(bad)
                with self.assertRaises(ValueError):
                    validate_hosted('HostedBundle', bad)


if __name__ == '__main__':
    unittest.main()
