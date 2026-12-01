"""Explicit trusted hosted launch. Importing performs no runtime or key access.

Pinned proof files attest declared operator-reviewed claims and file integrity,
not the truth/authentication of provider responses. T044 must collect and review
actual provenance before provisioning these private pins. No examples authorize
production: receipts/configs whose canonical hash equals any contracts/hosted/v1
example object are rejected, every receipt needs a collection run id and
attestation digest, and the default attestation verifier rejects (no real proof
exists before T044). Settlement likewise defaults to a rejecting verifier, so
agent-reported costs never release capacity. Test collectors/verifiers are
injectable only by trusted Python callers.
"""
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import os
from pathlib import Path
import stat

from contracts.validate import ROOT as CONTRACTS_ROOT, canonical_bytes, canonical_hash, load_bytes, validate
from contracts.hosted_runtime_validate import runtime_task, validate as validate_runtime
from contracts.hosted_validate import BASE_ARGV, INDEX_TARGET
from eval.runner.artifacts import BUNDLE_BYTES, Artifacts, wire_bytes
from eval.runner.hosted import collect_hosted_bundle, contains_key_material, hosted_metrics
from .hosted_ledger import reject_unverified_settlement
from .hosted_retrieval import RetrievalSelection
from .run import Launcher, utc
from .transport import DockerTransport

TARGETS = ('/run/mcpbench/request.json','/run/secrets/auth.json','/run/mcpbench/output','/run/secrets/openrouter-api-key')
EXAMPLES = CONTRACTS_ROOT/'hosted/v1'
# Host-copied agent-derived evaluator inputs scanned for key-shaped material.
SCANNED_INPUTS = ('events/agent.jsonl','events/mcp.jsonl','agent/result.json')


def require(ok, code='hosted_admission_unavailable'):
    if not ok: raise ValueError(code)


def freshness(admission, now):
    require(now.tzinfo is not None)
    for field, limit in [('admitted_at',60),('endpoint_checked_at',3600),('privacy_checked_at',3600),('compatibility_checked_at',3600),('key_checked_at',60)]:
        age = (now-datetime.fromisoformat(admission[field].replace('Z','+00:00'))).total_seconds()
        require(0<=age<=limit,'hosted_evidence_stale')


def fictional_example_hashes(directory=EXAMPLES):
    """Canonical hashes of every object in the read-only fictional examples.

    Includes each whole file (canonical and raw sha256) and every nested
    object, so an example (or an embedded example object) is never admission.
    """
    hashes=set()
    def walk(value):
        if isinstance(value,dict):
            hashes.add(canonical_hash(value))
            for item in value.values(): walk(item)
        elif isinstance(value,list):
            for item in value: walk(item)
    for path in sorted(Path(directory).glob('*.json')):
        raw=path.read_bytes()
        hashes.add(hashlib.sha256(raw).hexdigest())
        walk(load_bytes(raw))
    require(hashes,'hosted_examples_unavailable')
    return frozenset(hashes)


def reject_unattested(kind, receipt):
    """Default attestation verifier: no authenticated T044 proof, so reject."""
    return False


def write_index_copy(target,raw):
    """Owner-only exclusive run-local index copy (may exceed the 1 MiB document limit)."""
    fd=os.open(target,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'wb') as stream:
        stream.write(raw);stream.flush();os.fsync(stream.fileno())


def private_bytes(path):
    path=Path(path).absolute()
    directory=os.open('/',os.O_RDONLY|os.O_DIRECTORY)
    try:
        for part in path.parts[1:-1]:
            child=os.open(part,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=directory)
            os.close(directory);directory=child
        parent=os.fstat(directory)
        require(parent.st_uid==os.getuid() and stat.S_IMODE(parent.st_mode)==0o700,'hosted_private_parent')
        fd=os.open(path.name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=directory)
        with os.fdopen(fd,'rb') as stream:
            info=os.fstat(stream.fileno())
            require(stat.S_ISREG(info.st_mode) and info.st_uid==os.getuid() and stat.S_IMODE(info.st_mode)==0o600 and info.st_nlink==1,'hosted_private_file')
            raw=stream.read(1024**2+1)
        require(0<len(raw)<=1024**2,'hosted_private_limit')
        load_bytes(raw)
        return raw
    finally:os.close(directory)


class PinnedEvidenceStore:
    """Closed sanitized claims pinned by trusted private operator configuration.

    source labels are declarations requiring external T044 review; this class
    never claims they cryptographically authenticate an upstream response.
    """
    def __init__(self, root, pins, *, attestation_verifier=reject_unattested):
        self.root=Path(root).absolute(); Artifacts(self.root)
        self.attestation_verifier=attestation_verifier
        self.fictional=fictional_example_hashes()
        require(set(pins)=={'endpoint','privacy','compatibility','key'})
        self.pins=deepcopy(pins)
        for name,pin in self.pins.items():
            require(set(pin)=={'file','sha256'} and pin['file']==name+'.json')
            validate('SHA256',pin['sha256'])

    def verify(self, config, admission, now):
        freshness(admission,now)
        # Fail closed on example identity rather than on name substrings.
        require(canonical_hash(config) not in self.fictional and canonical_hash(admission) not in self.fictional,'hosted_fictional_receipt')
        for name in self.pins:
            raw=private_bytes(self.root/self.pins[name]['file'])
            receipt=load_bytes(raw)
            digest=canonical_hash(receipt)
            require(digest not in self.fictional and hashlib.sha256(raw).hexdigest() not in self.fictional
                    and canonical_hash(receipt['claims'] if isinstance(receipt,dict) and isinstance(receipt.get('claims'),dict) else {}) not in self.fictional,'hosted_fictional_receipt')
            require(digest==self.pins[name]['sha256']==admission[name+'_evidence_hash'])
            validate_runtime('HostedEvidenceReceipt',receipt)
            require(receipt['kind']==name and receipt['collection_run_id'] and receipt['attestation_sha256'],'hosted_receipt_attestation')
            # Only a trusted T044 verifier authenticating the collection run and
            # attestation may return exactly True; the default rejects.
            require(self.attestation_verifier(name,deepcopy(receipt)) is True,'hosted_receipt_unattested')
            require(receipt['source']==('authenticated_provider_metadata' if name in {'endpoint','key'} else 'reviewed_operator_evidence'))
            require(receipt['checked_at']==admission[name+'_checked_at'])
            claims=receipt['claims']
            if name=='key':
                expected={k:admission[k] for k in ('key_ref','key_limit_decimal_usd','key_effective_remaining_decimal_usd','key_limit_reset','dedicated_key','management_key','other_consumers')}
            elif name=='endpoint':
                expected={k:config[k] for k in ('endpoint','model_id','provider_slug','upstream_version','provider_context_tokens','provider_completion_tokens','token_rates_nano_usd_per_million','request_fee_nano_usd','fee_classes_complete')}
            elif name=='privacy':
                expected={k:config[k] for k in ('provider_slug','zdr','safety_retention','data_collection','optional_logging','byok')}
            else:
                expected={k:config[k] for k in ('provider_slug','context_tokens','completion_tokens','reasoning_effort','temperature','require_parameters','allow_fallbacks','native_tools','redirects','proxy','cache_policy')}
            require(claims==expected)


def load_operator(path):
    value=load_bytes(private_bytes(path))
    require(set(value)=={'schema_version','kind','images','service_passfile','control_source','artifacts_parent','ledger_root','key_ref','key_source_root','key_file','evidence_root','evidence_pins','hosted_config','task_id'},'hosted_operator_fields')
    require(type(value['schema_version']) is int and value['schema_version']==1 and value['kind']=='mcpbench.hosted-operator')
    for name in ('service_passfile','control_source','artifacts_parent','ledger_root','key_source_root','evidence_root'):
        require(type(value[name]) is str and Path(value[name]).is_absolute(),'hosted_operator_path')
    require(type(value['key_file']) is str and value['key_file'] and '/' not in value['key_file'] and value['key_file'] not in {'.','..'})
    validate('Identifier',value['key_ref']);validate('Identifier',value['task_id']);validate('HostedConfig',value['hosted_config'])
    PinnedEvidenceStore(value['evidence_root'],value['evidence_pins'])
    return value


class PrivateSources:
    """Keep verified inodes open until child completion; never read the key.

    Ancestors outside the designated private root must be symlink-free. Within
    that root every ancestor is UID/GID1000 mode0700. Files have one actual link.
    Output directory st_nlink is recorded as observed; directory size is N/A (0).
    """
    def __init__(self): self.fds=[];self.entries={};self.identities=set()

    def add(self, reference, path, *, root, mode, directory=False):
        require(reference not in self.entries,'hosted_source_duplicate')
        path,root=Path(path).absolute(),Path(root).absolute()
        require(path==root or root in path.parents,'hosted_source_containment')
        fd=os.open('/',os.O_RDONLY|os.O_DIRECTORY)
        try:
            for part in path.parts[1:-1]:
                child=os.open(part,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=fd)
                os.close(fd);fd=child
                # Only the private containment root and its descendants are
                # required 0700; / and /home have ordinary system permissions.
                current=Path(os.readlink(f'/proc/self/fd/{fd}'))
                if current==root or root in current.parents:
                    info=os.fstat(fd)
                    require((info.st_uid,info.st_gid,stat.S_IMODE(info.st_mode))==(1000,1000,0o700),'hosted_private_parent')
            flags=os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|(os.O_DIRECTORY if directory else 0)
            source=os.open(path.name,flags,dir_fd=fd)
            try:
                info=os.fstat(source)
                require((info.st_uid,info.st_gid,stat.S_IMODE(info.st_mode))==(1000,1000,mode),'hosted_private_source')
                require((stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)) and (directory or info.st_nlink==1),'hosted_private_type')
                require((info.st_dev,info.st_ino) not in self.identities,'hosted_source_alias')
                self.identities.add((info.st_dev,info.st_ino))
                if mode==0o400: require(1<=info.st_size<=4096,'hosted_key_size')
                self.entries[reference]=(source,info,directory)
                self.fds.append(source)
            except BaseException:
                os.close(source);raise
        finally: os.close(fd)

    def mount(self, reference):
        source,info,directory=self.entries[reference]
        current=os.fstat(source)
        require((current.st_dev,current.st_ino,current.st_uid,current.st_gid,current.st_mode,current.st_nlink,current.st_size)==(info.st_dev,info.st_ino,info.st_uid,info.st_gid,info.st_mode,info.st_nlink,info.st_size),'hosted_source_changed')
        # Resolve the held descriptor to a bind source path. Runc rejects some
        # /proc/<pid>/fd/<n> bind sources; the descriptor stays open for identity.
        return Path(os.readlink(f'/proc/self/fd/{source}'))

    def close(self):
        for fd in self.fds: os.close(fd)
        self.fds=[]


class HostedDockerTransport(DockerTransport):
    def bind_hosted(self,sources,launch):
        validate('HostedLaunch',launch)
        self.hosted_sources,self.hosted_launch=sources,deepcopy(launch)

    def command(self,child,phase,paths):
        command=super().command(child,phase,paths)
        if (child,phase)!=('agent','run'): return command
        require(hasattr(self,'hosted_sources'),'hosted_launch_unbound')
        # Replace exactly the three existing agent mounts and append only key.
        result=[];index=0
        while index<len(command):
            if command[index]=='--mount': index+=2;continue
            result.append(command[index]);index+=1
        insertion=result.index('--entrypoint')
        mounts=[]
        for row in self.hosted_launch['mounts']:
            mounts+=self.mount(self.hosted_sources.mount(row['source_ref']),row['target'],row['read_only'])
        # A pinned launch appends exactly its validated --exposure/--index suffix.
        base=BASE_ARGV.split()
        require(result[-len(base):]==base,'hosted_launch_argv')
        suffix=self.hosted_launch['argv'].split()[len(base):]
        return result[:insertion]+mounts+result[insertion:]+suffix


class HostedLauncher(Launcher):
    def __init__(self,parent,transport,ledger,operator,*,proofs=None,settlement_verifier=reject_unverified_settlement,selection=None,**clocks):
        super().__init__(parent,transport,**clocks)
        self.ledger,self.operator=ledger,deepcopy(operator)
        # Trusted operator retrieval selection (pinned hosted v2 run); None keeps
        # the hosted v1 full-context request and launch bytes unchanged.
        require(selection is None or type(selection) is RetrievalSelection,'hosted_retrieval_selection')
        self.selection=selection
        self.proofs=proofs or PinnedEvidenceStore(operator['evidence_root'],operator['evidence_pins'])
        # Host-verified provider-side settlement proof hook (T044). The default
        # rejects, so every grant is committed 'unknown' with a full hold.
        self.settlement_verifier=settlement_verifier
        self.sources=None
        self.reservation_committed=False

    def run(self,task,fixture,config,control_files):
        """config supplies trusted mapping/idempotency only, never model settings."""
        require(set(config)=={'mapping','idempotency_key'},'hosted_run_config')
        hosted=self.operator['hosted_config'];validate('HostedConfig',hosted)
        before=self.ledger.snapshot()
        # Collector supplies current, sanitized admission facts using host clock.
        # Pinned files carry immutable observation anchors; admitted_at is fresh.
        now=self.wall()
        admission=self.admission_from_proofs(hosted,config['mapping'],before,now)
        self.proofs.verify(hosted,admission,now)
        # Plan only: the invocation binds the exact reserved snapshot before
        # prepare, but the durable commit waits for before_child's freshness
        # recheck, immediately before agent launch. A failed prepare/recheck
        # therefore strands no grant. A commit followed by a failure before the
        # agent produces settleable evidence leaves 'reserved', which blocks
        # admission until reviewed operator reconciliation (never automatic).
        self.hosted_admission=admission
        self.before,self.reserved,grant=self.ledger.plan_reservation(hosted,admission)
        runtime=runtime_task(task,hosted)
        from eval.runner.hosted import request_catalog
        catalog_id,catalog_hash=(request_catalog() if self.selection is None else
                                 request_catalog(self.selection.catalog_size,self.selection.catalog_family))
        request=dict(schema_version=1,run_id=config['mapping']['run_id'],attempt_id=config['mapping']['attempt_id'],task_id=task['task_id'],
                     prompt=task['prompt'],strategy='full_context',catalog_id=catalog_id,principal_id=task['principal_id'],
                     catalog_hash=catalog_hash,budgets=runtime['budgets'],
                     config_hash=canonical_hash(hosted),grant_id=grant['grant_id'],admission_hash=canonical_hash(admission))
        version=1
        if self.selection is not None:
            # Only the version, strategy label and retrieval pin differ by strategy.
            version=2
            request.update(schema_version=2,strategy=self.selection.strategy,retrieval=self.selection.pin())
        self.invocation=dict(schema_version=version,kind='mcpbench.hosted-invocation',request=request,config=hosted,admission=admission,
                             reserved_grant=grant,reserved_ledger_hash=canonical_hash(self.reserved))
        validate('HostedInvocationV2' if version==2 else 'HostedInvocation',self.invocation)
        evaluator=dict(schema_version=1,kind='mcpbench.hosted-evaluator-config',**config,runtime_task=runtime,
                       trace_paths=['events/agent.jsonl','events/mcp.jsonl'],hosted_config=hosted,
                       hosted_config_hash=canonical_hash(hosted),invocation=self.invocation)
        validate_runtime('HostedEvaluatorConfig',evaluator)
        self.runtime_manifest=dict(schema_version=1,kind='mcpbench.hosted-runtime-manifest',run_id=config['mapping']['run_id'],
                                   attempt_id=config['mapping']['attempt_id'],source_task_hash=canonical_hash(task),runtime_task_hash=canonical_hash(runtime),
                                   fixture_hash=canonical_hash(fixture),evaluator_config_hash=canonical_hash(evaluator),hosted_config_hash=canonical_hash(hosted),
                                   invocation_hash=canonical_hash(self.invocation),budgets=runtime['budgets'])
        if self.selection is None:
            validate_runtime('HostedRuntimeManifest',self.runtime_manifest)
        else:
            self.runtime_manifest.update(schema_version=2,strategy=self.selection.strategy,retrieval=self.selection.pin(),
                                         index_file=self.selection.index_file,reported_run=self.selection.reported)
            validate_runtime('HostedRuntimeManifestV2',self.runtime_manifest)
        try: return super().run(task,fixture,evaluator,control_files)
        finally:
            if self.sources is not None:self.sources.close()

    def admission_from_proofs(self,config,mapping,before,now):
        from contracts.hosted_validate import call_bound
        # This method is also a code-only fixture seam; production reads only
        # trusted pinned evidence files, and verify rechecks exact hashes/claims.
        require(isinstance(self.proofs,PinnedEvidenceStore),'hosted_proof_collector_required')
        receipts={name:load_bytes(private_bytes(self.proofs.root/pin['file'])) for name,pin in self.proofs.pins.items()}
        key=receipts['key']['claims']
        admission=dict(schema_version=1,run_id=mapping['run_id'],attempt_id=mapping['attempt_id'],config_hash=canonical_hash(config),
                       grant_id='grant-'+mapping['attempt_id'],admitted_at=utc(now),ledger_hash=canonical_hash(before),
                       grant_nano_usd=8*call_bound(config),**key)
        for name,receipt in receipts.items():
            admission[name+'_checked_at']=receipt['checked_at'];admission[name+'_evidence_hash']=canonical_hash(receipt)
        # Parse raw capacity exactly; validator checks the raw lifetime cap before
        # accepting downward conversion. Decimal is never a budget arithmetic source.
        for name in ('key_limit','key_effective_remaining'):
            text=admission[name+'_decimal_usd']
            require(type(text) is str and len(text)<=31,'hosted_capacity_format')
            whole,dot,fraction=text.partition('.')
            require(whole.isascii() and whole.isdigit() and len(whole)<=11 and (not dot or (fraction.isascii() and fraction.isdigit() and len(fraction)<=18)),'hosted_capacity_format')
            admission[name+'_nano_usd']=int(whole)*1_000_000_000+int((fraction+'0'*9)[:9])
        validate('HostedAdmission',admission)
        return admission

    def agent_request_contract(self): return 'HostedInvocation' if self.selection is None else 'HostedInvocationV2'

    def execution_metadata(self,config):
        return dict(backend='openrouter',hosted_config_hash=config['hosted_config_hash'],evaluator_config_hash=canonical_hash(config),runtime_task=config['runtime_task'])

    def before_child(self,kind,inputs,request):
        if kind!='agent':return
        require(request==self.invocation,'hosted_invocation_substitution')
        self.proofs.verify(request['config'],request['admission'],self.wall())
        require(self.ledger.snapshot()==self.before,'hosted_reservation_changed')
        self.sources=PrivateSources()
        refs=('request-ref','auth-ref','output-ref',self.operator['key_ref'])
        fixed=(inputs.root/'transport/request.json',inputs.root/'transport/auth.json',self.paths['agent-output']/'transport',Path(self.operator['key_source_root'])/self.operator['key_file'])
        for index,(reference,path) in enumerate(zip(refs,fixed)):
            self.sources.add(reference,path,root=Path(self.operator['key_source_root']) if index==3 else self.root,
                             mode=0o400 if index==3 else 0o700 if index==2 else 0o600,directory=index==2)
        raw=canonical_bytes(request)
        source=self.sources.entries[refs[0]][0]
        require(os.pread(source,len(raw)+1,0)==raw,'hosted_request_bytes')
        mounts=[]
        for index,(target,reference) in enumerate(zip(TARGETS,refs)):
            info=self.sources.entries[reference][1]
            mounts.append(dict(target=target,source_ref=reference,read_only=index!=2,kind='directory' if index==2 else 'file',
                               uid=1000,gid=1000,mode=0o700 if index==2 else 0o400 if index==3 else 0o600,
                               parent_mode=0o700,symlink=False,link_count=info.st_nlink,size_bytes=0 if index==2 else info.st_size))
        if self.selection is not None and self.selection.ranked:
            # Private run-local copy of the verified index bytes, re-verified
            # through the held descriptor that is mounted read-only.
            # Owner-only exclusive copy (scaled indexes exceed the 1 MiB artifact
            # document limit); re-verified below through the held descriptor.
            write_index_copy(inputs.root/'transport/index.json',self.selection.index_bytes)
            self.sources.add('index-ref',inputs.root/'transport/index.json',root=self.root,mode=0o600)
            source,info,_=self.sources.entries['index-ref']
            self.selection.verify_index_bytes(os.pread(source,info.st_size+1,0))
            mounts.append(dict(target=INDEX_TARGET,source_ref='index-ref',read_only=True,kind='file',uid=1000,gid=1000,mode=0o600,
                               parent_mode=0o700,symlink=False,link_count=info.st_nlink,size_bytes=info.st_size))
        admission=request['admission']
        self.launch={k:admission[k] for k in ('run_id','attempt_id','config_hash','grant_id','key_ref')}
        self.launch.update(schema_version=1,admission_hash=canonical_hash(admission),role='agent',uid=1000,gid=1000,
                           argv=BASE_ARGV,environment={},mounts=mounts,redaction_registered=True,ledger_mount=False,
                           invocation_hash=hashlib.sha256(raw).hexdigest())
        if self.selection is not None:
            self.launch.update(schema_version=2,argv=self.selection.argv,strategy=self.selection.strategy,index_sha256=self.selection.index_sha256)
        validate('HostedLaunch',self.launch)
        self.transport.bind_hosted(self.sources,self.launch)
        self.host.write('journal/hosted-launch.json',self.launch,contract='HostedLaunch')
        self.host.write('journal/hosted-runtime-manifest.json',self.runtime_manifest)
        # Charge a host-only observation slot before admitting the child. Consume
        # it before post-exit parsing/clock/quota checks, retaining the real exit
        # even if the child exhausted its artifact budget or hard-crashed.
        path='journal/hosted-agent-observation.json'
        reserved='journal/reserved-hosted-agent-observation.json'
        self.host.write_bytes(reserved,b' '*65536)
        self.host._control_slots[path]=(reserved,65536)
        # Last step before launch: durably commit the planned reservation.
        self.ledger.commit_reservation(request['config'],request['admission'],self.reserved)
        self.reservation_committed=True
        self.host.write('journal/hosted-reserved.json',dict(schema_version=1,ledger_hash=canonical_hash(self.reserved),
                        reconciliation='reviewed operator reconciliation required if no settlement follows'),private=True)

    def observe_child_outcome(self,kind,outcome,started):
        if kind!='agent':return
        observation=dict(schema_version=1,run_id=self.run_id,attempt_id=self.attempt,
                         termination=outcome.termination,returncode=outcome.returncode,
                         signal=outcome.signal,reaped=outcome.reaped,
                         started_monotonic=started,ended_monotonic=outcome.ended_monotonic,
                         scope='launcher transport observation before artifact admission')
        self.host._consume_control_slot('journal/hosted-agent-observation.json',wire_bytes(observation)+b'\n')

    def key_material_in_inputs(self):
        """Fail-closed scan of host-copied evaluator inputs; never returns a value."""
        for path in SCANNED_INPUTS:
            try:
                directory,name=self.files._parent(path)
                try:
                    fd=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=directory)
                    with os.fdopen(fd,'rb') as stream: raw=stream.read(1024**2+1)
                finally: os.close(directory)
            except FileNotFoundError:
                continue
            except Exception:
                return True  # unreadable input cannot be cleared
            if contains_key_material(raw): return True
        return False

    def after_agent_evidence(self,output):
        """Publish evidence and settle; agent-reported costs never release capacity.

        Settlement is 'committed' (capacity released) only when the injected
        host verifier returns provider-side proof; otherwise 'held_unverified'
        (grant committed 'unknown', full hold). Key-shaped material in any
        host-copied artifact holds the grant, publishes no bundle, records the
        result incomplete and quarantines without echoing the match.
        """
        settlement_status='not_attempted'
        reservation_released=False
        reason=None
        acknowledged=False
        leaked=self.key_material_in_inputs()
        try:
            streams={name:self.files.read_jsonl(path) for name,path in [('agent','events/agent.jsonl'),('mcp','events/mcp.jsonl')]}
            bundle=collect_hosted_bundle(Artifacts(output.root/'transport'),invocation=self.invocation,launch=self.launch,
                                        ledger_before=self.before,ledger_reserved=self.reserved,core_streams=streams)
            leaked=leaked or contains_key_material(wire_bytes(bundle,BUNDLE_BYTES)) or contains_key_material(wire_bytes(hosted_metrics(bundle)))
            if not leaked:
                # Publish immutable evidence (agent-reported, unverified) before
                # settling; the evaluator also requires the durable acknowledgment.
                self.files.write('evidence/hosted-bundle.json',bundle,contract='HostedBundle')
                self.files.write('evidence/hosted-metrics.json',hosted_metrics(bundle))
            settlement_status='unknown'
            reservation_released=None
            after=self.ledger.settle(bundle,verifier=reject_unverified_settlement if leaked else self.settlement_verifier)
            verified=after['grants'][-1]['state']=='settled'
            settlement_status='committed' if verified else 'held_unverified'
            reservation_released=verified
            if leaked:
                reason='hosted_key_material_detected'
            else:
                self.files.write('evidence/hosted-settled.json',dict(schema_version=1,ledger_hash=canonical_hash(after),
                                 proposed_ledger_hash=canonical_hash(bundle['ledger_after']),settlement_verified=verified))
                acknowledged=True
                if not verified: reason='hosted_settlement_unverified'
        except Exception:
            reason='hosted_key_material_detected' if leaked else 'hosted_evidence_incomplete'
        if reason is not None:
            self.host.write('journal/hosted-incomplete.json',dict(schema_version=1,reason=reason,
                            settlement_status=settlement_status,reservation_released=reservation_released,
                            settlement_acknowledged=acknowledged),private=True)
        if leaked:
            raise ValueError('hosted_key_material_detected')
