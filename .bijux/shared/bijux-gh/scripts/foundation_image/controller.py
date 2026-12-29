"""Read the independently installed IaC controller claim before image writes."""
from __future__ import annotations

import os
import hashlib
import platform
import stat
from pathlib import Path
import re
import shutil
import subprocess
import sys

from . import build, contracts, evidence, layout, mapping_recovery, proof_tools, provider

CONTROLLER='bijux/bijux-iac'
SOURCE_URL='https://github.com/'+CONTROLLER+'.git'


def require(condition,message):
    if not condition:raise ValueError(message)


def git(directory,*arguments):
    environment={key:value for key,value in os.environ.items() if key in {'PATH','LANG','LC_ALL'}}
    environment.update(HOME=str(directory),GIT_CONFIG_NOSYSTEM='1',GIT_CONFIG_GLOBAL=os.devnull,
        GIT_TERMINAL_PROMPT='0',GIT_NO_REPLACE_OBJECTS='1',GIT_OPTIONAL_LOCKS='0')
    command=['git','-c','safe.directory='+str(directory),'-c','core.hooksPath='+os.devnull,
             '-c','core.fsmonitor=false','-c','protocol.ext.allow=never','-c','protocol.file.allow=never',
             '-C',str(directory),*arguments]
    result=subprocess.run(command,env=environment,stdin=subprocess.DEVNULL,capture_output=True,timeout=180)
    require(result.returncode==0 and len(result.stdout)<=8*1024*1024,
            'fixed public controller source operation failed; no alternate source selected')
    return result.stdout


def checkout(directory,repository,revision):
    """The caller first supplies its independently installed exact source policy."""
    contracts.profile(repository);contracts.revision(revision)
    directory=layout.fresh_directory(directory)
    git(directory,'init','--quiet');git(directory,'remote','add','origin','https://github.com/'+repository+'.git')
    git(directory,'fetch','--quiet','--depth','1','origin',revision)
    require(git(directory,'rev-parse','FETCH_HEAD').decode().strip()==revision,'controller fetch returned a different commit')
    git(directory,'checkout','--quiet','--detach',revision)
    require(git(directory,'rev-parse','HEAD').decode().strip()==revision
            and not git(directory,'status','--porcelain','--untracked-files=all'),
            'controller source is not an exact clean physical checkout')
    return directory


def request(environment):
    raw=environment.get('FOUNDATION_INPUTS_JSON','').encode()
    repository=environment.get('GITHUB_REPOSITORY','')
    identifier=environment.get('GITHUB_REPOSITORY_ID','')
    owner=environment.get('GITHUB_REPOSITORY_OWNER_ID','')
    require(re.fullmatch(r'[1-9][0-9]*',identifier) and re.fullmatch(r'[1-9][0-9]*',owner),
            'native foundation numeric identity is unavailable')
    owned=contracts.profile(repository,int(identifier),int(owner))
    observed=evidence.decode(raw)
    # GitHub omits optional empty strings from its native inputs context. Only
    # candidate-only empty promotion fields receive defaults at this boundary;
    # the shared eight-field contract and all supplied values stay strict.
    if observed.get('operation')=='candidate':
        observed={**{name:'' for name in contracts.PROMOTION_FIELDS},**observed}
    normalized=contracts.inputs(observed,repository,repository_id=owned['repository_id'],
        signer_revision=environment.get('GITHUB_SHA') if observed.get('operation')=='repair-mapping' else None)
    require(environment.get('GITHUB_EVENT_NAME')=='workflow_dispatch'
            and environment.get('GITHUB_REF')=='refs/heads/main'
            and environment.get('GITHUB_SHA')==mapping_recovery.signer_source(normalized),
            'image request must identify this actual manual main source')
    return normalized


def install_verifier(controller_source,output):
    """Acquire the one locked verifier through the independently installed source policy."""
    require(platform.system()=='Linux' and platform.machine() in {'x86_64','amd64'},
            'image proof bootstrap requires its native Linux AMD64 control runner')
    module=controller_source/'scripts/publication/images/runtime.py'
    require(module.is_file() and not module.is_symlink(),
            'accepted controller lacks the supported verifier-only installer')
    output=layout.fresh_directory(output)
    child={'PATH':'/usr/local/bin:/usr/bin:/bin','LANG':'C','LC_ALL':'C',
           'HOME':str(output),'PYTHONDONTWRITEBYTECODE':'1'}
    raw,error,status=build.run_bounded([sys.executable,'-E','-s','-B','-m',
        'scripts.publication.images.runtime','--verifier-only'],cwd=controller_source,env=child,timeout=120)
    (output/'installer.stdout.json').write_bytes(raw);(output/'installer.stderr').write_bytes(error)
    require(status==0 and 0<len(raw)<=contracts.MAX_EVIDENCE_BYTES,
            'source-owned verifier acquisition failed; ambient executables are not a fallback')
    result=evidence.decode(raw)
    expected=controller_source/'artifacts/publication/runtime/linux_amd64/gh'
    require(set(result)=={'schema_version','status','version','executable','executable_sha256','writer_grants'}
            and type(result.get('schema_version')) is int and result['schema_version']==1
            and result.get('status')=='verified' and result.get('version')==proof_tools.trust.VERIFIER_VERSION
            and result.get('executable')==str(expected) and result.get('writer_grants') is False
            and isinstance(result.get('executable_sha256'),str) and re.fullmatch(r'[a-f0-9]{64}',result['executable_sha256']),
            'verifier installer returned an unexpected source/runtime identity')
    require(expected==expected.resolve() and all(not p.is_symlink() for p in expected.parents),
            'installed verifier cannot use a path alias')
    with os.fdopen(os.open(expected,os.O_RDONLY|os.O_NOFOLLOW),'rb') as stream:
        before=os.fstat(stream.fileno())
        require(stat.S_ISREG(before.st_mode) and before.st_nlink==1 and 0<before.st_size<=128*1024*1024,
                'installed verifier is not a bounded ordinary executable')
        digest=hashlib.file_digest(stream,'sha256').hexdigest();after=os.fstat(stream.fileno())
    final=expected.stat()
    def identity(row):return row.st_dev,row.st_ino,row.st_size,row.st_mtime_ns,row.st_ctime_ns,row.st_nlink
    require(identity(before)==identity(after)==identity(final) and digest==result['executable_sha256']
            and os.access(expected,os.X_OK),'installed verifier bytes changed before qualification')
    return str(expected)


def admission(root,shared_root,environment,output):
    """No private approval or durable lease is inferred from the App actor alone."""
    require(environment.get('FOUNDATION_PUBLICATION_ENABLED')=='true',
            'foundation image publication is not activated by IaC')
    normalized=request(environment)
    require(normalized['operation'] in {'bootstrap','promote','repair-mapping'},'publisher admission cannot convert a candidate into a release')
    revision=environment.get('FOUNDATION_CONTROLLER_REVISION','');contracts.revision(revision)
    stage=environment.get('FOUNDATION_PUBLICATION_STAGE')
    require(stage in {'promotion','release-mapping'},'unsupported protected image operation stage')
    require(stage!='release-mapping' or normalized['operation'] in {'promote','repair-mapping'},
            'digest-only bootstrap cannot publish a release mapping')
    require(normalized['operation']!='repair-mapping' or stage=='release-mapping',
            'mapping repair cannot acquire image copy admission')
    output=layout.fresh_directory(output)
    # This exact source pin is an operator-installed policy input, never learned
    # from candidate metadata. The signed live claim then authenticates its actual
    # execution, target attempt, retained lease and complete source/action closure.
    api=provider.reader(shared_root,CONTROLLER,environment.get('GH_TOKEN',''))
    identity=api.request('');head=api.request('/commits/main')
    require(identity.get('full_name')==CONTROLLER and type(identity.get('id')) is int and identity['id']==1223469411
            and type(identity.get('owner',{}).get('id')) is int and identity['owner']['id']==contracts.OWNER_ID
            and identity.get('visibility')=='public' and head.get('sha')==revision
            and isinstance(head.get('parents'),list) and len(head['parents'])==2,
            'installed controller is not the current accepted public IaC merge')
    controller_source=checkout(output/'controller-source',CONTROLLER,revision)
    standard_revision=(controller_source/'.github/standards/bijux-std.sha').read_text().strip()
    contracts.revision(standard_revision)
    require(normalized['operation']!='repair-mapping' or standard_revision==mapping_recovery.signer_source(normalized),
            'installed controller and actual mapping signer use different accepted Std code')
    root=Path(root).absolute();shared_root=Path(shared_root).absolute()
    if (root/'shared')==shared_root:
        require(standard_revision==environment.get('GITHUB_SHA'),
                'controller accepted Std pin differs from this accepted executable source')
        standard_source=root
    else:
        require((root/'.github/standards/bijux-std.sha').read_text().strip()==standard_revision,
                'target and controller have different accepted shared Std revisions')
        standard_source=checkout(output/'standard-source','bijux/bijux-std',standard_revision)
    module=controller_source/'scripts/publication/github/claims.py'
    require(module.is_file() and not module.is_symlink(),
            'accepted controller lacks the supported foundation-image claim verifier')
    verifier=install_verifier(controller_source,output/'verifier-installation')
    tools=proof_tools.prepare(output/'tools',gh=verifier)
    path=output/'request.json';path.write_bytes(evidence.canonical(normalized))
    run=environment.get('GITHUB_RUN_ID','');attempt=environment.get('GITHUB_RUN_ATTEMPT','')
    require(re.fullmatch(r'[1-9][0-9]*',run) and re.fullmatch(r'[1-9][0-9]*',attempt),
            'actual publisher run or attempt is unavailable')
    receipt={'schema_version':1,'status':'verified','request':normalized,
             'controller_revision':revision,'standard_revision':standard_revision,
             'publisher_run_id':int(run),'publisher_attempt':int(attempt),'stage':stage,
             'controller_source':str(controller_source),'standard_source':str(standard_source),
             'gh':tools['gh'],'trusted_root':str(tools['trusted_root']),'tool_environment':tools['environment']}
    # The initial guard uses the same fixed worker: its bounded issuer/artifact
    # wait must complete before any target write. A single-shot early read would
    # race the controller that has just dispatched this job.
    session=ClaimSession(receipt,environment,output/'claim-verification')
    try:receipt['claim']=session.current
    finally:session.close()
    require(api.request('/commits/main').get('sha')==revision
            and git(controller_source,'rev-parse','HEAD').decode().strip()==revision
            and not git(controller_source,'status','--porcelain','--untracked-files=no'),
            'controller source changed before publisher admission completed')
    (output/'admission.json').write_bytes(evidence.canonical(receipt))
    return receipt


def reobserve(receipt,environment,output):
    """Reexecute the independently pinned live reader; a saved receipt is no grant."""
    normalized=request(environment)
    require(evidence.equal(normalized,receipt['request'])
            and environment.get('FOUNDATION_CONTROLLER_REVISION')==receipt['controller_revision']
            and environment.get('FOUNDATION_PUBLICATION_ENABLED')=='true',
            'protected request or installed controller policy changed')
    source=Path(receipt['controller_source']);standard=Path(receipt['standard_source'])
    require(git(source,'rev-parse','HEAD').decode().strip()==receipt['controller_revision']
            and not git(source,'status','--porcelain','--untracked-files=all')
            and git(standard,'rev-parse','HEAD').decode().strip()==receipt['standard_revision']
            and not git(standard,'status','--porcelain','--untracked-files=all'),
            'accepted controller or standard source changed before live claim observation')
    output=layout.fresh_directory(output)
    path=output/'request.json';path.write_bytes(evidence.canonical(normalized))
    stage=environment.get('FOUNDATION_PUBLICATION_STAGE');purpose=claim_purpose(receipt)
    require(stage==receipt['stage'],'publisher operation stage changed')
    command=[sys.executable,'-E','-s','-B','-m','scripts.publication.github.claims',
        '--controller-revision',receipt['controller_revision'],'--publisher-run',str(receipt['publisher_run_id']),
        '--publisher-attempt',str(receipt['publisher_attempt']),'--standard-source',str(standard),
        '--request-json',str(path),'--artifacts',str(output/'verification'),'--gh',receipt['gh'],
        '--trusted-root',receipt['trusted_root'],'--purpose',purpose]
    child={key:environment[key] for key in ('LANG','LC_ALL','GITHUB_JOB','GITHUB_REPOSITORY','GITHUB_REPOSITORY_ID',
        'GITHUB_REPOSITORY_OWNER_ID','GITHUB_RUN_ID','GITHUB_RUN_ATTEMPT','GITHUB_SHA','GITHUB_REF','GITHUB_EVENT_NAME',
        'GITHUB_ACTOR','GITHUB_ACTOR_ID','GITHUB_TRIGGERING_ACTOR') if key in environment}
    child.update(receipt['tool_environment'])
    child.update(GH_TOKEN=environment.get('GH_TOKEN',''),PYTHONDONTWRITEBYTECODE='1',HOME=str(output))
    raw,error,status=build.run_bounded(command,cwd=source,env=child,timeout=300)
    (output/'stdout.json').write_bytes(raw);(output/'stderr').write_bytes(error)
    require(status==0 and 0<len(raw)<=contracts.MAX_EVIDENCE_BYTES,'fresh signed controller claim is unavailable; no retry admitted')
    verified=evidence.decode(raw)
    require(verified.get('status')=='verified' and verified.get('request_sha256')==contracts.request_sha256(normalized)
            and verified.get('purpose')==purpose and verified.get('controller_revision')==receipt['controller_revision']
            and type(verified.get('publisher_run_id')) is int and verified['publisher_run_id']==receipt['publisher_run_id']
            and type(verified.get('publisher_attempt')) is int and verified['publisher_attempt']==receipt['publisher_attempt'],
            'fresh controller claim differs from this exact publisher invocation')
    api=provider.reader(Path(standard)/'shared',CONTROLLER,environment.get('GH_TOKEN',''))
    require(api.request('/commits/main').get('sha')==receipt['controller_revision'],
            'controller accepted source changed during live claim verification')
    return verified


def resume(root,shared_root,environment):
    """Reuse only verified source/tool locations; the new live worker grants nothing from this JSON."""
    from .source import captured
    root=Path(root).absolute();owner=root/'artifacts/foundation-images/work/guard-admission'
    receipt=evidence.decode(captured(owner/'admission.json')[0])
    normalized=request(environment)
    require(environment.get('FOUNDATION_PUBLICATION_ENABLED')=='true'
            and receipt.get('status')=='verified' and evidence.equal(receipt.get('request'),normalized)
            and receipt.get('controller_revision')==environment.get('FOUNDATION_CONTROLLER_REVISION')
            and receipt.get('stage')==environment.get('FOUNDATION_PUBLICATION_STAGE')
            and receipt.get('controller_source')==str(owner/'controller-source')
            and receipt.get('publisher_run_id')==contracts.positive_string(environment.get('GITHUB_RUN_ID'),'publisher run')
            and receipt.get('publisher_attempt')==contracts.positive_string(environment.get('GITHUB_RUN_ATTEMPT'),'publisher attempt'),
            'retained guard source locations differ from this native invocation')
    expected_standard=root if Path(shared_root)==root/'shared' else owner/'standard-source'
    require(receipt.get('standard_source')==str(expected_standard),
            'retained guard substituted another accepted standards source')
    return receipt


def claim_purpose(receipt):
    if receipt['request']['operation']=='repair-mapping':
        require(receipt['stage']=='release-mapping','mapping repair cannot request copy authority')
        return 'mapping-repair'
    return 'copy' if receipt['stage']=='promotion' else 'release-receipt'


class ClaimSession:
    """One fixed accepted reader, bounded owned pipes and live write-boundary freshness."""
    def __init__(self,receipt,environment,output):
        import selectors
        import time
        self.receipt=receipt;self.environment=environment;self.started=time.monotonic();self.selector=selectors.DefaultSelector()
        self.output=layout.fresh_directory(output);self.buffer=bytearray();self.errors=bytearray();self.closed=False
        source=Path(receipt['controller_source']);standard=Path(receipt['standard_source'])
        require(git(source,'rev-parse','HEAD').decode().strip()==receipt['controller_revision']
                and not git(source,'status','--porcelain','--untracked-files=all')
                and git(standard,'rev-parse','HEAD').decode().strip()==receipt['standard_revision']
                and not git(standard,'status','--porcelain','--untracked-files=all'),
                'accepted source changed before starting the live claim reader')
        path=self.output/'request.json';path.write_bytes(evidence.canonical(receipt['request']))
        purpose=claim_purpose(receipt)
        command=[sys.executable,'-E','-s','-B','-m','scripts.publication.github.claims',
            '--controller-revision',receipt['controller_revision'],'--publisher-run',str(receipt['publisher_run_id']),
            '--publisher-attempt',str(receipt['publisher_attempt']),'--standard-source',str(standard),
            '--request-json',str(path),'--artifacts',str(self.output/'verification'),'--gh',receipt['gh'],
            '--trusted-root',receipt['trusted_root'],'--purpose',purpose,'--session']
        child={key:environment[key] for key in ('LANG','LC_ALL','GITHUB_JOB','GITHUB_REPOSITORY','GITHUB_REPOSITORY_ID',
            'GITHUB_REPOSITORY_OWNER_ID','GITHUB_RUN_ID','GITHUB_RUN_ATTEMPT','GITHUB_SHA','GITHUB_REF','GITHUB_EVENT_NAME',
            'GITHUB_ACTOR','GITHUB_ACTOR_ID','GITHUB_TRIGGERING_ACTOR') if key in environment}
        child.update(receipt['tool_environment']);child.update(GH_TOKEN=environment.get('GH_TOKEN',''),
            PYTHONDONTWRITEBYTECODE='1',HOME=str(self.output))
        self.process=subprocess.Popen(command,cwd=source,env=child,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,start_new_session=True)
        self.selector.register(self.process.stdout,selectors.EVENT_READ);self.selector.register(self.process.stderr,selectors.EVENT_READ)
        try:self.current=self._verified(self._read(),operation='initial')
        except BaseException:self.close();raise

    def _read(self,*,limit=None):
        import time
        began=time.monotonic()
        while b'\n' not in self.buffer:
            remaining=300-(time.monotonic()-self.started)
            if limit is not None:remaining=min(remaining,limit-(time.monotonic()-began))
            require(remaining>0,'fixed live claim session exceeded its shared deadline')
            require(self.selector.get_map(),'live claim reader closed without a complete response')
            for key,_ in self.selector.select(min(remaining,1)):
                body=os.read(key.fileobj.fileno(),65536)
                if not body:self.selector.unregister(key.fileobj);continue
                (self.buffer if key.fileobj is self.process.stdout else self.errors).extend(body)
                require(len(self.buffer)+len(self.errors)<=contracts.MAX_EVIDENCE_BYTES,
                        'fixed claim session response exceeded its bounded transport')
        raw,_,rest=self.buffer.partition(b'\n');self.buffer=bytearray(rest)
        return evidence.decode(bytes(raw))

    def _verified(self,value,*,operation):
        receipt=self.receipt;purpose=claim_purpose(receipt)
        require(value.get('session_operation')==operation
                and value.get('freshness')==('references-clock-current' if operation=='recheck' else 'native-source-current')
                and value.get('status')=='verified' and value.get('request_sha256')==contracts.request_sha256(receipt['request'])
                and value.get('purpose')==purpose and value.get('controller_revision')==receipt['controller_revision']
                and type(value.get('publisher_run_id')) is int and value['publisher_run_id']==receipt['publisher_run_id']
                and type(value.get('publisher_attempt')) is int and value['publisher_attempt']==receipt['publisher_attempt'],
                'live claim session returned another request or native publisher')
        return value

    def observe(self,*,fresh):
        require(not self.closed and type(fresh) is bool,'live claim session is closed or command is invalid')
        self.process.stdin.write(b'fresh\n' if fresh else b'recheck\n');self.process.stdin.flush()
        value=self._verified(self._read(),operation='fresh' if fresh else 'recheck')
        require(value.get('claim_sha256')==self.current.get('claim_sha256'),
                'live claim session changed its authenticated durable claim')
        self.current=value;return value

    def close(self):
        import signal
        if self.closed:return
        self.closed=True
        try:
            if self.process.poll() is None:
                self.process.stdin.write(b'close\n');self.process.stdin.flush()
                value=self._read(limit=2);require(value.get('status')=='closed','claim session close was not acknowledged')
                require(self.process.wait(timeout=2)==0,'claim session did not exit cleanly')
        except (ValueError,OSError,subprocess.TimeoutExpired):
            if self.process.poll() is None:
                try:os.killpg(self.process.pid,signal.SIGKILL)
                except ProcessLookupError:pass
                self.process.wait()
        finally:
            self.selector.close()
            for stream in (self.process.stdin,self.process.stdout,self.process.stderr):stream.close()
