"""Trusted isolated common producer census; no workload or test imports."""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path
from scripts.io.json import strict_json
from scripts.standards.source import commit_id,require
from scripts.validation.github import collector,identity,source_inputs
from scripts.validation.github.contracts import SOURCE, PUBLIC_READ_AUTHENTICATION

PATH='.github/workflows/infrastructure-common.yml'
SIGNER='common / origin / execution origin'
OWNERS={'policy / github':{'frontend':False,'timeout_seconds':1200},
        'std / standard':{'frontend':False,'timeout_seconds':1200},
        'std / report':{'frontend':False,'timeout_seconds':1200}}


def population(native,family,*,active_report=SIGNER):
    expected={**OWNERS,SIGNER:{'frontend':False,'timeout_seconds':300}}
    if native['run']['event']=='workflow_dispatch':
        skipped=[row for row in native['jobs']['jobs'] if row.get('name')=='policy / github']
        require(len(skipped)==1 and skipped[0].get('status')=='completed' and skipped[0].get('conclusion')=='skipped',
            'Manual common qualification must explicitly retain inapplicable PR policy')
        jobs=[row for row in native['jobs']['jobs'] if row.get('name')!='policy / github']
        native={**native,'jobs':{'total_count':len(jobs),'jobs':jobs}}
        expected.pop('policy / github')
    return family(expected,native,active_report=active_report)


def completed(body,native,verified_origin,*,family,authentication='anonymous'):
    value=strict_json(body)
    require(authentication in {'anonymous',PUBLIC_READ_AUTHENTICATION},
            'Independent expected common public read mode is unavailable')
    require(type(value.get('schema')) is int and (
        authentication=='anonymous' and value['schema']==1 and 'public_read_authentication' not in value
        or authentication==PUBLIC_READ_AUTHENTICATION and value['schema']==2
            and value.get('public_read_authentication')==authentication),
        'Common source read mode differs from independent admission')
    require(verified_origin.get('status')=='verified' and verified_origin.get('closure',{}).get('status')=='verified'
        and verified_origin.get('subject_sha256')==hashlib.sha256(body).hexdigest()
        and value.get('role')=='infrastructure-common-qualification' and value.get('scope')=='isolated-qualification-only'
        and value.get('validation')=='passed' and value.get('production_admission') is False,
        'Common rehearsal requires fresh maintained verification and complete isolated closure')
    execution=verified_origin.get('execution',{});observed=population(native,family,active_report=None)
    require(verified_origin.get('repository_id')==native['repository'].get('id')==1513781654
        and verified_origin.get('owner_id')==222414480
        and value['native']['execution_repository']=='bijux/bijux-iac-qualification'
        and execution.get('run_id')==value['native']['run_id']==native['run']['id']
        and execution.get('attempt')==value['native']['attempt']==native['run']['run_attempt']
        and execution.get('native_head_sha')==value['native']['source']['native_head_sha']==native['run']['head_sha']
        and verified_origin.get('context_source',{}).get('revision')==value['native']['source']['context_source_revision']
        and verified_origin.get('tested_source',{}).get('relationship')=='accepted-executed-root-checkout-contract'
        and {key:verified_origin.get('tested_source',{}).get(key) for key in value['tested_source']}==value['tested_source'],
        'Common tested source and actual execution differ from authenticated origin')
    signer=next(row for row in observed if row['owner']==SIGNER)
    require(signer['job_id']==value['signer']['job_id']==verified_origin.get('signer',{}).get('job_id')
        and signer['check_run_url']==value['signer']['check_run_url']==verified_origin.get('signer',{}).get('check_run_url')
        and [row for row in observed if row['owner']!=SIGNER]==value['native_owners'],
        'Common actual final owner or signer census changed')
    return {'status':'verified','scope':'isolated-qualification-only','native_owners':observed,
        'production_admission':False,'application_ready':False,'remote_writes':False}


def collect(api,environment,config,*,modules,event=None):
    require(environment.get('GITHUB_REPOSITORY')=='bijux/bijux-iac-qualification'
        and environment.get('GITHUB_JOB')=='origin','Common rehearsal is isolated-only')
    collector.contract(config);tested=commit_id(environment.get('TESTED_SOURCE_REVISION'))
    event=identity.event_document(environment) if event is None else event
    observed,before=identity.execution(environment,api,config,event,root_path=PATH)
    owners=population(before,modules[0])
    require(next(row for row in owners if row['owner']==SIGNER)['status']=='pending',
        'Common signer is not its actual current running execution')
    inputs=source_inputs.observe(api,tested,authentication=config.get('public_read_authentication','anonymous'))
    refreshed,after=identity.execution(environment,api,config,event,root_path=PATH)
    require(refreshed==observed and before==after and population(after,modules[0])==owners,
        'Common producer execution changed during collection')
    signer=next(row for row in owners if row['owner']==SIGNER)
    result={'schema':1,'role':'infrastructure-common-qualification','scope':'isolated-qualification-only',
        'validation':'passed','native':observed,'tested_source':{**SOURCE,'revision':tested},
        'native_owners':[row for row in owners if row['owner']!=SIGNER], 'input_digests':inputs,
        'signer':signer,'observation':api.observation(),'application_ready':False,'remote_writes':False,
        'production_admission':False}
    if config['schema']==2:
        result.update(schema=2,public_read_authentication=config['public_read_authentication'])
    return result


def signed_main():
    import native
    from bijux_ci.reporting.family import population as family
    from bijux_ci.reporting.artifacts import archive_members
    output=collector.OUTPUT;root=Path(__file__).resolve().parent
    hashes,digest=collector.source_inputs(root,output/'source-inputs.json')
    config=json.loads((root/'accepted-contract.json').read_bytes())
    api=native.NativeAPI(os.environ['GITHUB_REPOSITORY'],os.environ['GH_TOKEN'])
    value=collect(api,dict(os.environ),config,modules=(family,archive_members,native.NativeAPI))
    value.update(source_inputs=hashes,source_inputs_sha256=digest)
    with (output/'subject.json').open('x') as stream:json.dump(value,stream,sort_keys=True)



if __name__=='__main__':
    try:signed_main()
    except Exception:raise SystemExit('Isolated common producer evidence is unavailable; no subject admitted') from None
