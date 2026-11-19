"""Actual private temporary file checks; credentials are fictional test bytes."""
import os
from pathlib import Path
import tempfile
import unittest

from launcher.hosted import PrivateSources, private_bytes


@unittest.skipUnless(os.getuid()==1000 and os.getgid()==1000,'fixed UID/GID1000 source contract')
class SourcesIndependent(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='mcpbench-fictional-sources-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.key = self.root/'fictional-key'
        self.key.write_bytes(b'FICTIONAL-MCPBENCH-TEMPORARY-KEY-DO-NOT-USE')
        self.key.chmod(0o400)
        self.output = self.root/'output'
        self.output.mkdir(mode=0o700)
        self.sources = PrivateSources()
        self.addCleanup(self.sources.close)

    def test_actual_directory_link_count_is_recorded_without_fabrication(self):
        actual = self.output.stat().st_nlink
        self.assertGreaterEqual(actual,1)
        self.sources.add('fictional-output-ref',self.output,root=self.root,mode=0o700,directory=True)
        self.assertEqual(self.sources.entries['fictional-output-ref'][1].st_nlink,actual)
        mounted = self.sources.mount('fictional-output-ref')
        self.assertEqual(mounted.stat().st_ino,self.output.stat().st_ino)

    def test_hard_linked_key_is_rejected(self):
        os.link(self.key,self.root/'fictional-second-link')
        with self.assertRaises(ValueError):
            self.sources.add('fictional-key-ref',self.key,root=self.root,mode=0o400)

    def test_symlink_key_and_parent_are_rejected(self):
        linked = self.root/'fictional-symlink'
        linked.symlink_to(self.key)
        with self.assertRaises((ValueError,OSError)):
            self.sources.add('fictional-key-ref',linked,root=self.root,mode=0o400)
        outside = self.root/'linked-parent'
        outside.symlink_to(self.output,target_is_directory=True)
        with self.assertRaises((ValueError,OSError)):
            self.sources.add('fictional-parent-ref',outside,root=self.root,mode=0o700,directory=True)

    def test_key_size_mode_and_source_alias_fail_closed(self):
        self.sources.add('fictional-key-ref',self.key,root=self.root,mode=0o400)
        with self.assertRaises(ValueError):
            self.sources.add('fictional-alias-ref',self.key,root=self.root,mode=0o400)
        self.key.chmod(0o600)
        with self.assertRaises(ValueError):
            self.sources.mount('fictional-key-ref')
        for count in (0,4097):
            path=self.root/('fictional-size-'+str(count))
            path.write_bytes(b'x'*count);path.chmod(0o400)
            with self.assertRaises(ValueError):
                self.sources.add('fictional-size-ref-'+str(count),path,root=self.root,mode=0o400)

    def test_private_operator_bytes_are_readable_and_hardlinks_rejected(self):
        path=self.root/'operator.json'
        raw=b'{"kind":"fictional-private-operator-test"}'
        path.write_bytes(raw);path.chmod(0o600)
        self.assertEqual(private_bytes(path),raw)
        os.link(path,self.root/'operator-alias.json')
        with self.assertRaises(ValueError):
            private_bytes(path)


class CommandIsolationIndependent(unittest.TestCase):
    def test_only_hosted_agent_command_receives_fourth_key_mount(self):
        from contracts.validate import load_file
        from launcher.hosted import HostedDockerTransport
        class FixedSources:
            def __init__(self): self.refs=[]
            def mount(self, reference):
                self.refs.append(reference)
                return Path('/fictional-owned-mcpbench-source')/reference
        launch=load_file(Path('contracts/hosted/v1/launch.example.json'))
        sources=FixedSources()
        driver=HostedDockerTransport({name:'sha256:'+char*64 for name,char in
                    [('agent','a'),('evaluator','b'),('mcp','c'),('gateway','d')]},'/fictional/service.pgpass')
        driver.bind_hosted(sources,launch)
        root=Path('/fictional-owned-mcpbench-attempt')
        paths={name:root/name for name in ('control','evaluator','mcp-control','mcp-output',
                    'agent-input','agent-output','verifier-input','verifier-output')}
        command=driver.command('agent','run',paths)
        mounts=[command[i+1] for i,arg in enumerate(command) if arg=='--mount']
        self.assertEqual(len(mounts),4)
        for row in launch['mounts']:
            self.assertEqual(sum(dict(part.split('=',1) for part in mount.split(',') if '=' in part).get('dst')==row['target'] for mount in mounts),1)
        self.assertEqual(set(sources.refs),{row['source_ref'] for row in launch['mounts']})
        before=len(sources.refs)
        for child,phase in [('verifier','verify'),('evaluator','prepare'),('evaluator','settle-grade')]:
            with self.subTest(child=child,phase=phase):
                command=driver.command(child,phase,paths)
                self.assertNotIn('/run/secrets/openrouter-api-key',' '.join(command))
                self.assertNotIn('OPENROUTER_API_KEY',' '.join(command))
        self.assertEqual(len(sources.refs),before,'non-agent command accessed hosted key sources')
