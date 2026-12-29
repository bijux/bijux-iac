"""Requalify infrastructure evidence without candidate checkout or execution."""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re

from scripts.io.json import strict_json
from scripts.standards.source import commit_id, ordinary, require
from scripts.validation.github import evidence, identity
from scripts.validation.github import source_inputs as immutable_inputs
from scripts.validation.github.contracts import (GOVERNANCE, OWNERS, SIGNER, SOURCE, PUBLIC_READ_AUTHENTICATION,
                                                  SCOPE_TRANSITIONS)

OUTPUT = Path('artifacts/native-infrastructure/origin')


def embedded():
    from bijux_ci.reporting.family import population
    from bijux_ci.reporting.artifacts import archive_members
    from native import NativeAPI
    return population, archive_members, NativeAPI


def contract(config):
    keys={'schema','standard','events','owners','source','signer','plan_scope','terraform',
          'runtime_contract','required_contexts'}
    if isinstance(config,dict) and type(config.get('schema')) is int and config['schema'] in {2,3}:
        keys.add('public_read_authentication')
        require(config.get('public_read_authentication')==PUBLIC_READ_AUTHENTICATION,
                'Embedded public read authentication differs')
        if config['schema'] == 3:
            keys.add('scope_transitions')
            require(config.get('scope_transitions') == list(SCOPE_TRANSITIONS),
                    'Embedded source-bound scope transitions differ')
    require(isinstance(config,dict) and set(config)==keys and type(config['schema']) is int
        and config['schema'] in {1,2,3} and config['owners']==OWNERS and config['source']==SOURCE
        and config['signer']==SIGNER and config['events']==['pull_request','workflow_dispatch'],
        'Embedded infrastructure source and owner contract differs')
    commit_id(config['standard'])
    require(isinstance(config['plan_scope'],list)
        and config['plan_scope']==sorted(set(config['plan_scope']))
        and not set(config['plan_scope'])&{'bijux-std','bijux-iac'}
        and (len(config['plan_scope'])==12 if config['schema'] in {1,2} else
             any(config['standard']==row['standard'] and config['plan_scope']==row['plan_scope']
                 for row in SCOPE_TRANSITIONS)),
        'Embedded anonymous infrastructure scope differs')
    require(isinstance(config['runtime_contract'],dict) and config['runtime_contract']
        and isinstance(config['terraform'],dict) and config['terraform'],
        'Reviewed runtime and executable supply contracts are unavailable')
    return config


def select_transition(config, inputs):
    """Select only an explicitly reviewed contract from immutable source hashes."""
    require(isinstance(inputs, dict), 'Independently observed source inputs are unavailable')
    matches=[row for row in config['scope_transitions']
             if inputs.get('inventory/repositories.json') == row['inventory_sha256']
             and inputs.get('.github/standards/bijux-std.sha') == row['standard_pin_sha256']]
    require(len(matches)==1, 'Immutable source inventory and Std pin do not match a reviewed transition')
    return {**config, 'standard':matches[0]['standard'], 'plan_scope':list(matches[0]['plan_scope'])}


def collect(api,environment,config,*,event=None,modules=None):
    config=contract(config);population,archive_members,_=embedded() if modules is None else modules
    require(environment.get('GITHUB_JOB')=='origin','Only the actual origin job may collect infrastructure evidence')
    tested=commit_id(environment.get('TESTED_SOURCE_REVISION'))
    if environment.get('GITHUB_REPOSITORY')==SOURCE['repository']:
        require(tested==environment.get('GITHUB_SHA'),'Foundation tested source differs from its actual context')
    expected_inputs = None
    if config['schema'] == 3:
        expected_inputs=immutable_inputs.observe(api,tested,authentication=config['public_read_authentication'])
        config=select_transition(config,expected_inputs)
    event=identity.event_document(environment) if event is None else event
    observed,before=identity.execution(environment,api,config,event)
    observed['tested_source']={**SOURCE,'revision':tested}
    owners={**config['owners'],SIGNER:{'frontend':False,'timeout_seconds':300}}
    complete=population(owners,before,active_report=SIGNER)
    signer=next(row for row in complete if row['owner']==SIGNER)
    require(signer['status']=='pending','Trusted signer is not its current running execution')
    completed=[row for row in complete if row['owner']!=SIGNER]
    run=before['run'];inventory=api.pages('/actions/runs/'+str(run['id'])+'/artifacts','artifacts')['artifacts']
    name='iac-governance-'+str(run['id'])+'-'+str(run['run_attempt'])
    metadata,body,digest=evidence.receive(api,before,inventory,name,'governance.json',archive_members=archive_members)
    candidate=strict_json(body)
    required={'schema','validation','report_completion','origin_verification','native','native_owners',
              'artifacts','input_digests','plan_summary'}
    require(isinstance(candidate,dict) and set(candidate)==required and type(candidate['schema']) is int
        and candidate['schema']==1 and candidate['validation']=='passed'
        and candidate['report_completion']=='pending' and candidate['origin_verification']=='unavailable',
        'Candidate governance did not retain its unverified origin lifecycle')
    governor=next(row for row in completed if row['owner']==GOVERNANCE)
    expected={**observed,'job_name':GOVERNANCE,'job_id':governor['job_id'],
              'check_run_url':governor['check_run_url']}
    require(candidate['native']==expected,'Governance source or physical native owner differs')
    reporting=[{**row,'status':'pending','seconds':None} if row['owner']==GOVERNANCE else row for row in completed]
    require(candidate['native_owners']==reporting,'Governance prerequisite population differs from independent native ownership')
    originals=evidence.collect(api,before,observed,config,archive_members=archive_members,inventory=inventory,
                               expected_inputs=expected_inputs)
    require(all(candidate[key]==value for key,value in originals.items()),
            'Governance inputs differ from independently retrieved original duty artifacts')
    refreshed,after=identity.execution(environment,api,config,event)
    refreshed['tested_source']={**SOURCE,'revision':tested}
    population(owners,after,active_report=SIGNER)
    require(refreshed==observed and after==before,'Native execution or source changed during trusted collection')
    return {'schema_version':1,'role':'infrastructure','producer':'trusted-native-collector',
        'validation':'passed','report_completion':'verified-success','origin_verification':'unavailable',
        'signer_completion':'pending','native':observed,'tested_source':observed['tested_source'],
        'context_source_revision':observed['source']['context_source_revision'],
        'native_head_sha':observed['source']['native_head_sha'],'native_run_id':observed['run_id'],
        'native_attempt':observed['attempt'],'qualification_scope':observed['scope'],
        'native_owners':completed,**originals,'runtime_contract':config['runtime_contract'],
        'candidate_report_sha256':hashlib.sha256(body).hexdigest(),
        'candidate_report_artifact_id':metadata['id'],'candidate_archive_sha256':digest,
        'signer':{'owner':SIGNER,'job_id':signer['job_id'],'check_run_url':signer['check_run_url']},
        'observation':api.observation(),'application_ready':False,'remote_writes':False,
        'publication_authorization':False}


def source_inputs(root,path):
    root=Path(root).absolute();body=ordinary(path).read_bytes();values=strict_json(body)
    require(isinstance(values,dict) and values and len(values)<=1000,'Reviewed source inventory is unavailable')
    for name,digest in values.items():
        require(isinstance(name,str) and name and not PurePosixPath(name).is_absolute()
            and PurePosixPath(name).as_posix()==name and all(part not in {'','.','..'} for part in name.split('/'))
            and re.fullmatch(r'[A-Za-z0-9_./-]+',name) and isinstance(digest,str)
            and re.fullmatch(r'[a-f0-9]{64}',digest),'Reviewed source member identity differs')
        require(hashlib.sha256(ordinary(root/name).read_bytes()).hexdigest()==digest,
                'Reviewed collector source bytes differ from their transport inventory')
    entries=list(root.rglob('*'))
    require(all(not path.is_symlink() and (path.is_file() or path.is_dir()) for path in entries),
            'Reviewed source inventory contains links or special members')
    actual={path.relative_to(root).as_posix() for path in entries if path.is_file()}
    require(actual==set(values),'Reviewed collector source membership is incomplete or unexpected')
    require('accepted-contract.json' in values and 'scripts/validation/github/collector.py' in values,
            'Reviewed source inventory omits its collector or fixed contract')
    return values,hashlib.sha256(body).hexdigest()


def main(environment=None,*,root=None,output=OUTPUT,api=None,modules=None):
    environment=dict(os.environ) if environment is None else environment
    root=Path(__file__).resolve().parents[3] if root is None else Path(root)
    output=Path(output)
    require(not any(path.is_symlink() for path in (output,*output.parents)),
            'Infrastructure origin output must not follow symbolic links')
    if (output/'subject.json').exists():
        raise FileExistsError('An existing infrastructure subject cannot be replaced')
    hashes,digest=source_inputs(root,output/'source-inputs.json')
    config=strict_json(ordinary(root/'accepted-contract.json').read_bytes())
    modules=embedded() if modules is None else modules
    api=modules[2](environment.get('GITHUB_REPOSITORY'),environment.get('GH_TOKEN')) if api is None else api
    value=collect(api,environment,config,modules=modules)
    value.update(source_inputs=hashes,source_inputs_sha256=digest)
    body=(json.dumps(value,sort_keys=True,separators=(',',':'))+'\n').encode()
    require(0<len(body)<=16*1024*1024,'Trusted infrastructure subject exceeds its byte limit')
    with (output/'subject.json').open('xb') as stream:stream.write(body)
    return value


if __name__=='__main__':
    try:main()
    except Exception:raise SystemExit('Trusted infrastructure evidence is unavailable or incomplete; no subject was admitted') from None
