"""Invoke maintained origin verification before interpreting infrastructure proof."""
from pathlib import Path
import hashlib
from scripts.io.json import strict_json
from scripts.standards.ci import load_ci
from scripts.standards.source import ordinary,require
from scripts.validation.github.collector import contract
from scripts.validation.github.completion import completed
from scripts.validation.github.contracts import ROOT_PATH,SIGNER,SOURCE


def verify(root,profile,run_id,attempt,*,api,source_bytes,metadata,config,modules=None,parser=None):
    """Profile/readers are independently admitted inputs, never candidate artifact fields."""
    contract(config);modules=modules or load_ci(root);_,attestation,family,artifacts,_=modules
    policy=profile['policy']
    require(profile.get('admission') in {'isolated-qualification-only','independently-qualified-production'}
        and policy.get('root_path')==ROOT_PATH and policy.get('signer_job_name')==SIGNER
        and policy.get('role') in {'accepted-pull-request','existing-main'},'Infrastructure proof policy is unadmitted')
    repository='bijux/bijux-iac-qualification' if profile['admission']=='isolated-qualification-only' else SOURCE['repository']
    identity=1513781654 if profile['admission']=='isolated-qualification-only' else SOURCE['repository_id']
    require(policy.get('repository')==repository and policy.get('repository_id')==identity
        and policy.get('owner_id')==SOURCE['owner_id'],'Qualification cannot substitute production ownership')
    initial=api.snapshot(run_id);run=initial['run']
    require(run.get('run_attempt')==attempt and run.get('status')=='completed' and run.get('conclusion')=='success',
        'Current complete infrastructure attempt did not succeed')
    def current():
        rows=api.pages('/actions/workflows/'+str(policy['workflow_id'])+'/runs','workflow_runs')['workflow_runs']
        matching=[row for row in rows if row.get('head_sha')==run.get('head_sha') and row.get('event')==run.get('event')
            and row.get('head_branch')==run.get('head_branch')]
        require(matching and max(matching,key=lambda row:(row['run_number'],row['id']))['id']==run_id,
            'A newer infrastructure execution supersedes this proof')
        if policy['role']=='existing-main':
            require(api.request('/commits/main').get('sha')==run.get('head_sha'),'Current infrastructure main changed')
        else:
            source_ref=policy.get('source_ref','').split('/')
            require(len(source_ref)==4 and source_ref[:2]==['refs','pull'] and source_ref[2].isdecimal()
                and source_ref[3]=='merge','Actual independently admitted PR merge ref is required')
            pr=api.request('/pulls/'+source_ref[2]);commit=api.request('/git/commits/'+policy['context_source_revision'])
            require(pr.get('state')=='open' and pr.get('head',{}).get('sha')==run.get('head_sha')
                and pr.get('head',{}).get('repo',{}).get('id')==identity and pr.get('base',{}).get('repo',{}).get('id')==identity
                and [row.get('sha') for row in commit.get('parents',[])]==[pr.get('base',{}).get('sha'),run.get('head_sha')],
                'Current PR attachment and actual tested merge relationship differ')
    current()
    name='iac-origin-'+str(run_id)+'-'+str(attempt)
    inventory=api.pages('/actions/runs/'+str(run_id)+'/artifacts','artifacts')['artifacts']
    rows=[row for row in inventory if row.get('name')==name];require(len(rows)==1,'Exact public origin artifact is missing or duplicated')
    meta,body=api.artifact(rows[0]['id'],run=run,name=name,observed_metadata=rows[0])
    members=artifacts.archive_members(body,allowed_members={'subject.json','source-inputs.json','attestation.sigstore.json'},reserve=api.reserve_expansion)
    directory=Path(root)/'artifacts/native-infrastructure/verification'/(str(run_id)+'-'+str(attempt))
    require(not any(path.is_symlink() for path in (directory,*directory.parents)),'Public proof storage must be ordinary')
    directory.mkdir(parents=True,exist_ok=True)
    for name in members['files']:
        path=directory/name
        require(not path.exists() or path.is_file() and path.stat().st_nlink==1,'Public proof storage has an alias')
        path.write_bytes(members['files'][name])
    baseline={key:initial[key] for key in ['run','jobs','checks']};calls=0
    def reobserve():
        nonlocal calls
        calls+=1
        if calls==1:return baseline
        current();fresh=api.snapshot(run_id)
        return {key:fresh[key] for key in baseline}
    trust=ordinary(profile['trusted_root'])
    origin=attestation.verify(directory/'subject.json',directory/'attestation.sigstore.json',policy,
        run=run,jobs=initial['jobs'],checks=initial['checks'],metadata=metadata,source_bytes=source_bytes,
        trusted_root=trust,reobserve=reobserve,parser=parser)
    subject=strict_json(members['files']['subject.json']);sidecar=members['files']['source-inputs.json']
    require(strict_json(sidecar)==subject.get('source_inputs')
        and hashlib.sha256(sidecar).hexdigest()==subject.get('source_inputs_sha256'),
        'Authenticated collector source inventory sidecar differs')
    result=completed(members['files']['subject.json'],initial,origin,config,population=family.population)
    return {**result,'artifact_id':meta['id'],'observation':api.observation()}
