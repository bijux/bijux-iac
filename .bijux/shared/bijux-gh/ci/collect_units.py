"""Build a pending native family report from explicit current-attempt artifacts and fresh discovery."""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'bijux-ci'))
from bijux_ci.contracts.discovery import source_head,require
from bijux_ci.contracts import partitioning
from bijux_ci.reporting.artifacts import archive_members
from bijux_ci.reporting.family import native_owners,report
from native import NativeAPI


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--include-github-policy',action='store_true')
    parser.add_argument('--standards-only',action='store_true')
    arguments=parser.parse_args(argv)
    root=Path.cwd().resolve();source=source_head(root)
    api=NativeAPI(os.environ['GITHUB_REPOSITORY'],os.environ['GH_TOKEN'])
    run_id=int(os.environ['GITHUB_RUN_ID']);attempt=int(os.environ['GITHUB_RUN_ATTEMPT'])
    before=api.snapshot(run_id)
    require(before['repository'].get('id')==int(os.environ['GITHUB_REPOSITORY_ID'])
            and before['run']['run_attempt']==attempt,'Native repository or latest attempt changed')
    inventory=api.pages('/actions/runs/'+str(run_id)+'/artifacts','artifacts')['artifacts']
    by_name={}
    for row in inventory:by_name.setdefault(row.get('name'),[]).append(row)
    artifacts=[];extras={}
    def receive(name,member,owner,*,additional=()):
        matches=by_name.get(name,[]);require(len(matches)==1,'Current attempt artifact is missing or duplicated')
        meta,data=api.artifact(matches[0]['id'],run=before['run'],name=name,observed_metadata=matches[0])
        archive=archive_members(data,allowed_members={member,*additional},reserve=api.reserve_expansion)
        for extra in additional:extras[extra]=json.loads(archive['files'][extra])
        job=[row for row in before['jobs']['jobs'] if row.get('name')==owner]
        require(len(job)==1,'Artifact source-owned native executor is unavailable')
        body=archive['files'][member]
        artifacts.append({'owner':owner,'job_id':job[0]['id'],'check_run_url':job[0]['check_run_url'],
                          'artifact_id':meta['id'],'archive_sha256':archive['archive_sha256'],
                          'member':member,'member_sha256':hashlib.sha256(body).hexdigest()})
        return json.loads(body)
    discovery=receive('contract-discovery-'+str(run_id)+'-'+str(attempt),'discovery.json','std / contract discovery')
    partition_count=partitioning.configured_partitions()
    partitions=[]
    for index in range(partition_count):
        owner='std / contracts'+(' / partition '+str(index+1) if index else '')
        value=receive('contracts-'+str(run_id)+'-'+str(attempt)+'-'+str(index),'unit-results.json',owner)
        require(value.get('partition_index')==index,'Partition receipt differs from its actual native matrix owner');partitions.append(value)
    frontend=None
    if not arguments.standards_only:
        frontend=receive('frontend-coverage-'+str(run_id)+'-'+str(attempt),'frontend-coverage.json','std / navigation',additional=('frontend-inputs.json',))
        from bijux_ci.reporting.browser import verify_inputs
        evaluated_frontend=verify_inputs(extras['frontend-inputs.json'],reserve=api.reserve_expansion)
        controls=frontend.get('owned_controls')
        require(isinstance(controls,dict) and controls.get('_verification')=='producer-asserted-unverified',
                'Owned control outcomes require explicit unverified producer-assertion classification')
        require(evaluated_frontend=={key:value for key,value in frontend.items() if key!='owned_controls'},
                'Frontend aggregate differs from independently re-evaluated physical case data')
    output=root/'artifacts/ci/report';output.mkdir(parents=True)
    repeated=output/'discovery.json'
    environment={key:value for key,value in os.environ.items() if key not in {'GH_TOKEN','GITHUB_TOKEN','ACTIONS_RUNTIME_TOKEN','ACTIONS_ID_TOKEN_REQUEST_TOKEN','GITLAB_CI'} and not key.startswith(('CI_','GITHUB_'))}
    environment['PYTHONPATH']=str(root/'shared/bijux-ci')
    subprocess.run(['python3','-B','-m','bijux_ci.contracts.cli','discover','--root',str(root),
                    *(['--compact'] if all(row.get('schema_version')==2 for row in partitions) else []),
                    '--output',str(repeated)],env=environment,check=True)
    after=api.snapshot(run_id)
    keys=('id','run_attempt','head_sha','event','path','workflow_id','check_suite_id')
    require(all(after['run'].get(key)==before['run'].get(key) for key in keys)
            and {row['id'] for row in after['jobs']['jobs']}=={row['id'] for row in before['jobs']['jobs']},
            'Native family changed during artifact collection and independent discovery')
    result=report(native_owners(root,include_github_policy=arguments.include_github_policy,standards_only=arguments.standards_only),after,source=source,discovery=discovery,
                  repeated_discovery=json.loads(repeated.read_bytes()),partitions=partitions,frontend=frontend)
    result['artifacts']=artifacts;result['observation']=api.observation()
    result['limits']=['Report completion and executed-root proof require a later independent observer.',
                      'Current source contracts do not activate a provider or admit an unsigned report.']
    with (output/'family.json').open('x') as stream:stream.write(json.dumps(result,separators=(',',':'))+'\n')
    inputs={'discovery':discovery,'partitions':partitions,'repeated_discovery':json.loads(repeated.read_bytes())}
    if not arguments.standards_only:inputs.update(frontend=frontend,frontend_inputs=extras['frontend-inputs.json'])
    with (output/'inputs.json').open('x') as stream:stream.write(json.dumps(inputs,separators=(',',':'))+'\n')


if __name__=='__main__':
    try:main()
    except Exception:
        raise SystemExit('Native family report is unavailable; required complete evidence did not qualify') from None
