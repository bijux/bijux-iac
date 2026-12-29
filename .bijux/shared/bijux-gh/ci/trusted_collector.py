"""Collect bounded public execution evidence without candidate checkout or imports."""
from __future__ import annotations
import hashlib
import json
import os
import re
from pathlib import Path
import sys

from bijux_ci.contracts.discovery import require
from bijux_ci.contracts import partitioning
from bijux_ci.reporting.artifacts import archive_members
from bijux_ci.reporting.browser import verify_inputs
from bijux_ci.reporting.family import population,report
from native import NativeAPI
import reviews

SOURCE=Path(__file__).resolve().parent
CONFIG=json.loads((SOURCE/'accepted-contract.json').read_bytes()) if (SOURCE/'accepted-contract.json').is_file() else None


def strict_json(body):
    def unique(pairs):
        value={}
        for key,item in pairs:
            require(key not in value,'Duplicate evidence JSON key');value[key]=item
        return value
    return json.loads(body,object_pairs_hook=unique,
        parse_constant=lambda value:(_ for _ in ()).throw(ValueError('Nonfinite evidence JSON')))


def without_signer(native,name):
    jobs=native['jobs']['jobs'];selected=[row for row in jobs if row.get('name')==name]
    require(len(selected)==1,'Exact separately scheduled native signer is missing or ambiguous')
    return {**native,'jobs':{'total_count':len(jobs)-1,'jobs':[row for row in jobs if row['name']!=name]}}


def accepted_owners(config,before,signer):
    """Select only complete owner populations explicitly admitted by the signer."""
    expected=config['owners']
    require(isinstance(expected,dict) and expected and signer not in expected
            and all(isinstance(row,dict) and type(row.get('frontend')) is bool for row in expected.values()),
            'Accepted native owner declaration is unavailable')
    jobs=before.get('jobs',{}).get('jobs')
    require(isinstance(jobs,list) and all(isinstance(row,dict) for row in jobs),
            'Complete native job population is unavailable')
    observed={row.get('name') for row in jobs}
    full=set(expected)|{signer}
    reduced={name for name,row in expected.items() if not row['frontend']}|{signer}
    if observed==full and any(row['frontend'] for row in expected.values()):
        return expected,False
    if config.get('standards_only_enabled') is True and observed==reduced:
        return {name:row for name,row in expected.items() if not row['frontend']},True
    raise ValueError('Native owners do not match an accepted complete family')


def standard(api,before,config,context_sha):
    partition_count=partitioning.configured_partitions()
    signer='std / origin / execution origin'
    expected,standards_only=accepted_owners(config,before,signer)
    all_owners={**expected,signer:dict(frontend=False,timeout_seconds=300)}
    population(all_owners,before,active_report=signer)
    plain=without_signer(before,signer)
    inventory=api.pages('/actions/runs/'+str(before['run']['id'])+'/artifacts','artifacts')['artifacts']
    run_id=before['run']['id'];attempt=before['run']['run_attempt'];suffix=str(run_id)+'-'+str(attempt)
    def receive(name,members):
        matches=[row for row in inventory if row.get('name')==name]
        require(len(matches)==1,'Exact current-attempt artifact is missing or duplicated')
        meta,data=api.artifact(matches[0]['id'],run=before['run'],name=name,observed_metadata=matches[0])
        return meta,archive_members(data,allowed_members=set(members),reserve=api.reserve_expansion)
    report_meta,report_archive=receive('native-producer-report-'+suffix,('family.json','inputs.json','discovery.json'))
    candidate_bytes=report_archive['files']['family.json'];candidate=strict_json(candidate_bytes)
    inputs=strict_json(report_archive['files']['inputs.json'])
    repeated=strict_json(report_archive['files']['discovery.json'])
    input_keys={'discovery','partitions','repeated_discovery'}
    if not standards_only:input_keys|={'frontend','frontend_inputs'}
    require(isinstance(inputs,dict) and set(inputs)==input_keys
            and inputs['repeated_discovery']==repeated,'Complete report input ownership differs')
    physical=[]
    def receipt(name,member,owner,extra=()):
        meta,archive=receive(name,(member,*extra));body=archive['files'][member]
        jobs=[row for row in plain['jobs']['jobs'] if row.get('name')==owner]
        require(len(jobs)==1,'Artifact source-owned physical executor is unavailable')
        physical.append(dict(owner=owner,job_id=jobs[0]['id'],check_run_url=jobs[0]['check_run_url'],
            artifact_id=meta['id'],archive_sha256=archive['archive_sha256'],member=member,
            member_sha256=hashlib.sha256(body).hexdigest()))
        return strict_json(body),archive
    discovery,_=receipt('contract-discovery-'+suffix,'discovery.json','std / contract discovery')
    partitions=[]
    for index in range(partition_count):
        owner='std / contracts'+(' / partition '+str(index+1) if index else '')
        value,_=receipt('contracts-'+suffix+'-'+str(index),'unit-results.json',owner)
        require(value.get('partition_index')==index,'Receipt differs from its exact physical partition owner')
        partitions.append(value)
    require(discovery==inputs['discovery'] and partitions==inputs['partitions'],
            'Report inputs differ from independently downloaded immutable owner artifacts')
    frontend=None
    if not standards_only:
        frontend,archive=receipt('frontend-coverage-'+suffix,'frontend-coverage.json','std / navigation',('frontend-inputs.json',))
        frontend_inputs=strict_json(archive['files']['frontend-inputs.json'])
        require(frontend==inputs['frontend'] and frontend_inputs==inputs['frontend_inputs'],
                'Report frontend inputs differ from independently downloaded immutable owner artifacts')
        evaluated=verify_inputs(frontend_inputs,reserve=api.reserve_expansion)
        controls=frontend.get('owned_controls')
        require(isinstance(controls,dict) and controls.get('_verification')=='producer-asserted-unverified',
                'Owned control outcomes require explicit unverified producer-assertion classification')
        require(evaluated=={key:value for key,value in frontend.items() if key!='owned_controls'},
                'Frontend aggregate differs from independently evaluated original case and JUnit evidence')
    result=report(expected,plain,source=context_sha,discovery=discovery,repeated_discovery=repeated,
                  partitions=partitions,frontend=frontend)
    require(isinstance(candidate,dict) and candidate.get('validation')=='passed'
            and candidate.get('report_completion')=='pending' and candidate.get('origin_verification')=='unavailable'
            and candidate.get('artifacts')==physical,'Candidate report did not retain exact immutable physical owner inputs')
    for key in ('tested_source','native_run_id','native_attempt','native_head_sha','unit_coverage','frontend_coverage'):
        require(candidate.get(key)==result[key],'Candidate report differs from independently requalified result')
    identity=lambda rows:{row['owner']:(row['job_id'],row['check_run_url']) for row in rows}
    require(identity(candidate['native_owners'])==identity(result['native_owners']),
            'Candidate report physical family changed')
    after=api.snapshot(run_id)
    population(all_owners,after,active_report=signer)
    require(after==before,'Actual native family changed during trusted artifact collection')
    result.update(role='standards',producer='trusted-native-collector',report_completion='verified-success',
        signer_completion='pending',candidate_report_sha256=hashlib.sha256(candidate_bytes).hexdigest(),
        candidate_report_artifact_id=report_meta['id'],artifacts=physical,runtime_contract=config['runtime_contract'],
        signer={'owner':signer,'job_id':next(row['id'] for row in before['jobs']['jobs'] if row['name']==signer)},
        observation=api.observation())
    return result


def review(api,before,config,event,context_sha):
    signer='policy / origin / execution origin'
    expected={'policy / pr approval':dict(frontend=False,timeout_seconds=600),
              signer:dict(frontend=False,timeout_seconds=300)}
    population(expected,before,active_report=signer)
    pr=event.get('pull_request')
    require(isinstance(pr,dict) and reviews.positive(pr.get('number')),'Current native review payload is unavailable')
    class ObservedReview(reviews.API):
        def request(self,path,query=None):
            api.reserve();previous=self.bytes
            value=super().request(path,query)
            api.reserve_expansion(self.bytes-previous)
            return value
    reader=ObservedReview(api.repository,api.token)
    decision=reviews.observe(reader,pr['number'],before['repository']['id'])
    require(pr.get('head',{}).get('sha')==decision['head_sha']==before['run']['head_sha'],
            'Fresh review decision differs from native current-head attachment')
    after=api.snapshot(before['run']['id'])
    require(after==before,'Actual native review family changed during trusted observation')
    require(reviews.pull_projection(reader.rest('/pulls/'+str(pr['number'])))==decision['pull_request'],
            'Fresh review head or self-signoff changed during final native observation')
    return dict(schema_version=1,role='review-decision',producer='trusted-native-collector',validation='passed',
        origin_verification='unavailable',signer_completion='pending',decision=decision,
        native_run_id=before['run']['id'],native_attempt=before['run']['run_attempt'],
        native_head_sha=before['run']['head_sha'],context_source=context_sha,
        signer={'owner':signer,'job_id':next(row['id'] for row in before['jobs']['jobs'] if row['name']==signer)},
        observation=api.observation(),publication_authorization=False)


def main():
    require(isinstance(CONFIG,dict),'Embedded accepted collector contract is unavailable')
    repository=os.environ['GITHUB_REPOSITORY'];admission=CONFIG['admissions'].get(repository)
    require(isinstance(admission,dict),'Caller repository is outside the explicit accepted collector contract')
    api=NativeAPI(repository,os.environ['GH_TOKEN'])
    before=api.snapshot(int(os.environ['GITHUB_RUN_ID']))
    require(before['repository'].get('id')==admission['repository_id']
            and before['repository'].get('owner',{}).get('id')==admission['owner_id']
            and before['run'].get('run_attempt')==int(os.environ['GITHUB_RUN_ATTEMPT']),
            'Current immutable caller repository owner or latest attempt differs')
    role=os.environ['PRODUCER_ROLE'];event_path=Path(os.environ['GITHUB_EVENT_PATH'])
    require(event_path.is_file() and not event_path.is_symlink() and 0<event_path.stat().st_size<=16*1024*1024,
            'Bounded native event payload is unavailable')
    event=strict_json(event_path.read_bytes())
    require(role in {'standards','review'},'Unqualified native producer role')
    roots=admission['roots'][role]
    require(before['run'].get('path') in roots,'Actual native root path is outside its explicit admission profile')
    allowed={'pull_request','workflow_dispatch','push','merge_group'} if role=='standards' else {'pull_request_target','pull_request_review'}
    require(before['run'].get('event') in allowed,'Native event does not have this exact producer duty')
    context_sha=os.environ['GITHUB_SHA']
    tested_source=os.environ.get('TESTED_SOURCE_REVISION','')
    if role=='standards':
        require(re.fullmatch(r'[a-f0-9]{40}',tested_source or context_sha),
                'Explicit immutable tested source revision is unavailable')
        tested_source=tested_source or context_sha
        require(repository!='bijux/bijux-std' or tested_source==context_sha,
                'Foundation tested checkout must bind its actual event source')
        require(repository=='bijux/bijux-std' or os.environ.get('TESTED_SOURCE_REVISION'),
                'Isolated validation requires its separate immutable Std source contract')
        result=standard(api,before,CONFIG,tested_source)
        result['tested_source_repository']='bijux/bijux-std'
        result['context_source_revision']=context_sha
    else:
        require(not tested_source,'Review decisions do not execute a candidate checkout')
        result=review(api,before,CONFIG,event,context_sha)
    result['qualification_scope']=admission['scope']
    output=Path('artifacts/native-origin/subject.json');output.parent.mkdir(parents=True,exist_ok=True)
    body=json.dumps(result,sort_keys=True,separators=(',',':')).encode()+b'\n'
    require(0<len(body)<=16*1024*1024,'Trusted public report exceeds its complete subject bound')
    with output.open('xb') as stream:stream.write(body)


if __name__=='__main__':
    try:main()
    except Exception:raise SystemExit('Trusted native evidence is unavailable or incomplete; no subject was admitted') from None
