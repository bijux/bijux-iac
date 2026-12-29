"""Verify public bundles with the maintained CLI; never admit decoded bearer claims."""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
import re
import subprocess

from ..contracts.discovery import require

ISSUER='https://token.actions.githubusercontent.com'
VERIFIER_VERSION='2.107.0'
ROLES={'accepted-pull-request':{'pull_request'},'review-decision':{'pull_request_target','pull_request_review'},
       'existing-main':{'push','workflow_dispatch'},'merge-group':{'merge_group'}}


def ordinary_file(path,maximum):
    path=Path(path).absolute()
    require(all(not parent.is_symlink() for parent in (path,*path.parents))
            and path.is_file() and path.stat().st_nlink==1 and 0<path.stat().st_size<=maximum,
            'Bounded ordinary public proof input is unavailable')
    return path


def repository_metadata(value,name,identity,owner_identity):
    require(isinstance(value,dict) and value.get('full_name')==name and type(value.get('id')) is int
            and value['id']==identity and type(value.get('owner',{}).get('id')) is int
            and value['owner']['id']==owner_identity,'Current immutable repository or owner identity differs')


def _checked_origin(results,subject_hash,policy,run,jobs,checks):
    """Interpret established verification output; this helper alone authenticates nothing."""
    require(isinstance(results,list) and len(results)==1 and isinstance(results[0],dict),'Exactly one verified proof subject is required')
    verified=results[0].get('verificationResult',{})
    require(verified.get('mediaType')=='application/vnd.dev.sigstore.verificationresult+json;version=0.1',
            'Unsupported maintained verifier result version')
    certificate=verified.get('signature',{}).get('certificate',{})
    require(isinstance(certificate,dict),'Authenticated certificate extensions are unavailable')
    repository=policy['repository'];base='https://github.com/'+repository
    source=certificate.get('sourceRepositoryDigest');root=certificate.get('buildConfigDigest')
    require(isinstance(source,str) and re.fullmatch(r'[a-f0-9]{40}',source)
            and isinstance(root,str) and re.fullmatch(r'[a-f0-9]{40}',root),
            'Authenticated executed source and root revisions are unavailable')
    event=certificate.get('buildTrigger');ref=certificate.get('sourceRepositoryRef')
    require(policy.get('role') in ROLES and event in ROLES[policy['role']]
            and event==run.get('event') and ref==policy['source_ref'],
            'Authenticated event role or source ref differs')
    require(policy['role']!='existing-main' or ref=='refs/heads/main','Existing-main proof must bind the actual main ref')
    require(policy.get('signer_mode') in (None,'reusable-workflow','inline-root'),'Unsupported explicit signer mode')
    inline=policy.get('signer_mode')=='inline-root'
    if inline:
        require(policy['role']=='existing-main' and event=='workflow_dispatch' and ref=='refs/heads/main'
                and policy['signer_repository']==repository and policy['signer_path']==policy['root_path']
                and policy['signer_revision']==policy.get('context_source_revision')==source==root,
                'Inline signer must bind one independently expected manual-main executed source')
    signer_uri='https://github.com/'+policy['signer_repository']+'/'+policy['signer_path']+'@'+(ref if inline else policy['signer_revision'])
    expected={'issuer':ISSUER,'sourceRepositoryURI':base,'sourceRepositoryIdentifier':str(policy['repository_id']),
              'sourceRepositoryOwnerIdentifier':str(policy['owner_id']),
              'sourceRepositoryOwnerURI':'https://github.com/'+repository.split('/')[0],
              'buildSignerURI':signer_uri,'subjectAlternativeName':signer_uri,
              'buildSignerDigest':policy['signer_revision'],'runnerEnvironment':'github-hosted',
              'buildConfigURI':base+'/'+policy['root_path']+'@'+ref,
              'runInvocationURI':base+'/actions/runs/'+str(run['id'])+'/attempts/'+str(run['run_attempt'])}
    require(all(certificate.get(key)==value for key,value in expected.items()),
            'Authenticated issuer numeric origin signer root or invocation differs')
    require(type(run.get('id')) is int and run['id']>0 and type(run.get('run_attempt')) is int and run['run_attempt']>0
            and run.get('workflow_id')==policy['workflow_id'] and type(run.get('workflow_id')) is int
            and run.get('path')==policy['root_path'] and run.get('repository',{}).get('id')==policy['repository_id'],
            'Native workflow identity differs from the signed origin')
    require(isinstance(jobs,dict) and isinstance(jobs.get('jobs'),list) and type(jobs.get('total_count')) is int
            and 0<len(jobs['jobs'])<=1000 and all(isinstance(row,dict) for row in jobs['jobs'])
            and jobs['total_count']==len(jobs['jobs'])
            and len({row.get('id') for row in jobs['jobs']})==len(jobs['jobs']),
            'Complete distinct attempt-job population is required for signer correlation')
    signers=[row for row in jobs['jobs'] if row.get('name')==policy['signer_job_name']]
    require(len(signers)==1,'Missing or ambiguous actual signer job')
    signer=signers[0]
    prefix='https://api.github.com/repos/'+repository+'/check-runs/'
    require(type(signer.get('id')) is int and signer['id']>0 and signer.get('run_id')==run['id']
            and signer.get('run_attempt')==run['run_attempt'] and signer.get('head_sha')==run.get('head_sha')
            and signer.get('status')=='completed' and signer.get('conclusion')=='success'
            and isinstance(signer.get('check_run_url'),str)
            and re.fullmatch(re.escape(prefix)+r'[1-9][0-9]*',signer['check_run_url']),
            'Signer is not the successful exact native attempt member')
    require(isinstance(checks,dict) and isinstance(checks.get('check_runs'),list)
            and type(checks.get('total_count')) is int and checks['total_count']==len(checks['check_runs'])
            and all(isinstance(row,dict) and type(row.get('id')) is int and row['id']>0 for row in checks['check_runs'])
            and len({row['id'] for row in checks['check_runs']})==len(checks['check_runs']),
            'Complete independent filter-all check population is unavailable')
    selected=[row for row in checks['check_runs'] if row.get('url')==signer['check_run_url']]
    require(len(selected)==1,'Actual signer check member is missing or ambiguous')
    check=selected[0]
    require(check['id']==int(signer['check_run_url'][len(prefix):]) and check.get('name')==signer['name']
            and check.get('app',{}).get('id')==15368 and check.get('app',{}).get('slug')=='github-actions'
            and check.get('check_suite',{}).get('id')==run.get('check_suite_id')
            and check.get('head_sha')==run['head_sha'] and check.get('status')==signer['status']
            and check.get('conclusion')==signer['conclusion'],
            'Native signer App suite head or physical check identity differs')
    statement=verified.get('statement',{});subjects=statement.get('subject')
    require(statement.get('_type')=='https://in-toto.io/Statement/v1'
            and isinstance(subjects,list) and len(subjects)==1
            and subjects[0].get('digest')=={'sha256':subject_hash},'Verified proof subject bytes differ')
    timestamps=verified.get('verifiedTimestamps')
    require(isinstance(timestamps,list) and timestamps and all(isinstance(row,dict) and isinstance(row.get('timestamp'),str)
            and row.get('type') in {'Tlog','TimestampAuthority'} for row in timestamps),
            'Established verifier timestamp coverage is unavailable')
    return {'schema_version':1,'status':'verified','issuer':ISSUER,'repository_id':policy['repository_id'],
            'owner_id':policy['owner_id'],'subject_sha256':subject_hash,'verified_timestamps':timestamps,
            'signer':{'repository':policy['signer_repository'],'revision':policy['signer_revision'],
                      'path':policy['signer_path'],'job_id':signer['id'],'check_run_url':signer['check_run_url'],
                      'job_claim_scope':'unique-native-attempt-member; no signed check_run_id extension'},
            'execution':{'run_id':run['id'],'attempt':run['run_attempt'],'event':event,'native_head_sha':run['head_sha']},
            'root_source':{'revision':root,'path':policy['root_path'],'accepted_policy_revision':policy['accepted_policy_revision']},
            'context_source':{'revision':source,'ref':ref}}


def accepted_signer_closure(policy, origin):
    """Bind either an exact reusable signer or the authenticated root itself."""
    closure=policy.get('closure')
    require(isinstance(closure,dict),'Complete accepted root-to-signer/action closure is unavailable')
    root_nodes=[row for row in closure.get('nodes',[]) if isinstance(row,dict) and row.get('kind')=='root']
    require(len(root_nodes)==1 and root_nodes[0].get('repository')==policy['repository']
            and root_nodes[0].get('path')==policy['root_path'] and root_nodes[0].get('sha256')==policy['root_sha256'],
            'Accepted closure root differs from authenticated origin')
    signer_nodes=[row for row in closure.get('nodes',[]) if isinstance(row,dict) and row.get('kind')=='workflow'
                  and row.get('repository')==policy['signer_repository'] and row.get('path')==policy['signer_path']
                  and row.get('revision')==policy['signer_revision'] and row.get('sha256')==policy['signer_sha256']]
    inline=policy.get('signer_mode')=='inline-root'
    require(not inline or (policy['signer_repository']==policy['repository'] and policy['signer_path']==policy['root_path']),
            'Inline signer must use the owning root repository and path')
    if inline:
        require(not signer_nodes and policy['signer_repository_id']==policy['repository_id']
                and policy['signer_owner_id']==policy['owner_id']
                and policy['signer_sha256']==policy['root_sha256']
                and policy['signer_revision']==origin['root_source']['revision']==origin['context_source']['revision'],
                'Inline signer must be the exact authenticated executed root and context source')
    else:
        require(len(signer_nodes)==1,'Accepted reusable signer differs from authenticated origin')
    return closure


def verify(subject,bundle,policy,*,run,jobs,checks,metadata,source_bytes,trusted_root,reobserve,parser=None):
    """Run established signature verification and independently bind immutable native/source inputs.

    Callbacks are trusted, bounded fixed-origin readers owned by the caller. Saved
    JSON, a self-reported predicate or a matching run head cannot replace them.
    """
    require(isinstance(policy,dict) and all(type(policy.get(key)) is int and policy[key]>0 for key in
            ('repository_id','owner_id','signer_repository_id','signer_owner_id','workflow_id')),
            'Immutable numeric source signer and workflow identities are required')
    require(all(isinstance(policy.get(key),str) and re.fullmatch(r'\.github/workflows/[A-Za-z0-9_.-]+\.ya?ml',policy[key])
                for key in ('root_path','signer_path')),'Canonical workflow source paths are required')
    require(isinstance(policy.get('context_source_revision'),str) and re.fullmatch(r'[a-f0-9]{40}',policy['context_source_revision']),
            'Independent immutable context source revision is required')
    initial={'run':run,'jobs':jobs,'checks':checks}
    require(reobserve()==initial,'Current highest role run attempt or complete native population changed')
    subject=ordinary_file(subject,16*1024*1024);bundle=ordinary_file(bundle,16*1024*1024)
    trusted_root=ordinary_file(trusted_root,1024*1024)
    require(hashlib.sha256(trusted_root.read_bytes()).hexdigest()==policy['trusted_root_sha256'],
            'Accepted maintained trust-root bytes differ')
    for key in ('signer_revision','accepted_policy_revision'):
        require(isinstance(policy.get(key),str) and re.fullmatch(r'[a-f0-9]{40}',policy[key]),'Accepted immutable proof policy revision is required')
    identities={policy['repository']:(policy['repository_id'],policy['owner_id'])}
    signer_identity=(policy['signer_repository_id'],policy['signer_owner_id'])
    require(policy['signer_repository'] not in identities or identities[policy['signer_repository']]==signer_identity,
            'A shared source/signer name has conflicting immutable numeric identities')
    identities[policy['signer_repository']]=signer_identity
    tested=policy.get('tested_source')
    if tested is not None:
        require(isinstance(tested,dict) and isinstance(tested.get('repository'),str)
                and all(type(tested.get(key)) is int and tested[key]>0 for key in ('repository_id','owner_id')),
                'Independent numeric tested-source ownership is required')
        identity=(tested['repository_id'],tested['owner_id'])
        require(tested['repository'] not in identities or identities[tested['repository']]==identity,
                'Tested source name has conflicting immutable numeric identities')
        identities[tested['repository']]=identity
    for name,(identity,owner_identity) in identities.items():
        repository_metadata(metadata(name),name,identity,owner_identity)
    version=subprocess.check_output(['gh','--version'],text=True).splitlines()[0]
    require(version.startswith('gh version '+VERIFIER_VERSION+' '),'Unsupported maintained verifier version')
    command=['gh','attestation','verify',str(subject),'--bundle',str(bundle),'--repo',policy['repository'],
             '--signer-workflow',policy['signer_repository']+'/'+policy['signer_path'],
             '--signer-digest',policy['signer_revision'],'--source-ref',policy['source_ref'],
             '--source-digest',policy['context_source_revision'],'--cert-oidc-issuer',ISSUER,
             '--deny-self-hosted-runners','--custom-trusted-root',str(trusted_root),'--format','json']
    result=subprocess.run(command,capture_output=True,check=False,timeout=90)
    require(result.returncode==0 and 0<len(result.stdout)<=16*1024*1024,
            'Maintained execution-origin verification is unavailable or failed')
    origin=_checked_origin(json.loads(result.stdout),hashlib.sha256(subject.read_bytes()).hexdigest(),policy,run,jobs,checks)
    require(origin['context_source']['revision']==policy['context_source_revision'],
            'Authenticated context source differs from its independently expected relationship')
    root_body=None
    for repository,revision,path,digest in [
            (policy['repository'],origin['root_source']['revision'],policy['root_path'],policy['root_sha256']),
            (policy['signer_repository'],policy['signer_revision'],policy['signer_path'],policy['signer_sha256'])]:
        body=source_bytes(repository,revision,path)
        require(isinstance(body,bytes) and 0<len(body)<=1024*1024 and hashlib.sha256(body).hexdigest()==digest,
                'Executed root or signer source differs from accepted immutable bytes')
        if repository==policy['repository'] and path==policy['root_path']:root_body=body
    from .closure import verify_closure,yaml_document,checkout_contract
    if tested is not None:
        origin['tested_source']=checkout_contract((parser or yaml_document)(root_body),tested,
            context_repository=policy['repository'],context_revision=origin['context_source']['revision'])
    closure=accepted_signer_closure(policy,origin)

    origin['closure']=verify_closure(closure,root_revision=origin['root_source']['revision'],
        source_bytes=source_bytes,referenced_workflows=run.get('referenced_workflows'),parser=parser or yaml_document)
    for name,(identity,owner_identity) in identities.items():
        repository_metadata(metadata(name),name,identity,owner_identity)
    require(reobserve()==initial,'Current highest role run attempt or complete native population changed')
    origin.update(verifier=version,trusted_root_sha256=policy['trusted_root_sha256'],
                  root_sha256=policy['root_sha256'],signer_sha256=policy['signer_sha256'])
    return origin
