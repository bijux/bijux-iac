"""Bind native execution, tested checkout and PR merge source independently."""
from __future__ import annotations
from pathlib import Path
import re
from scripts.io.json import strict_json
from scripts.standards.source import git, ordinary, commit_id, clean_checkout, require
from scripts.validation.github.contracts import ADMISSIONS, SOURCE, ROOT_PATH, DUTIES, GOVERNANCE, profile


def positive(value):
    require(isinstance(value,str) and re.fullmatch(r'[1-9][0-9]{0,19}',value), 'Actual positive native identity is required')
    return int(value)


def event_document(environment):
    path=ordinary(Path(environment.get('GITHUB_EVENT_PATH','')))
    require(path.stat().st_size<=4*1024*1024,'Native event payload exceeds its limit')
    value=strict_json(path.read_bytes());require(isinstance(value,dict),'Native event payload is unavailable')
    return value


def execution(environment,api,declared,event,*,root_path=ROOT_PATH):
    require(environment.get('GITHUB_ACTIONS')=='true' and not environment.get('GITLAB_CI'),
            'Infrastructure validation requires actual GitHub execution')
    repository=environment.get('GITHUB_REPOSITORY');admission=ADMISSIONS.get(repository)
    require(admission is not None,'Infrastructure execution namespace is unadmitted')
    require(root_path==ROOT_PATH or repository=='bijux/bijux-iac-qualification'
        and root_path=='.github/workflows/infrastructure-common.yml',
        'A qualification-only common root cannot replace production workflow ownership')
    repository_id=positive(environment.get('GITHUB_REPOSITORY_ID',''));owner_id=positive(environment.get('GITHUB_REPOSITORY_OWNER_ID',''))
    require(repository_id==admission[0] and owner_id==SOURCE['owner_id'], 'Native numeric execution ownership differs')
    run_id=positive(environment.get('GITHUB_RUN_ID',''));attempt=positive(environment.get('GITHUB_RUN_ATTEMPT',''))
    context_sha=commit_id(environment.get('GITHUB_SHA'))
    event_name=environment.get('GITHUB_EVENT_NAME')
    require(event_name in declared['events'] and event_name in {'pull_request','workflow_dispatch'}, 'Unadmitted infrastructure event')
    require(isinstance(event.get('repository'),dict) and event['repository'].get('id')==repository_id
            and event['repository'].get('full_name')==repository and event['repository'].get('owner',{}).get('id')==owner_id,
            'Native event repository differs from actual execution')
    native=api.snapshot(run_id);run=native['run'];metadata=native['repository']
    require(metadata.get('id')==repository_id and metadata.get('full_name')==repository
        and metadata.get('owner',{}).get('id')==owner_id and metadata.get('default_branch')=='main'
        and run.get('id')==run_id and run.get('run_attempt')==attempt and run.get('event')==event_name
        and run.get('path')==root_path and run.get('repository',{}).get('id')==repository_id,
        'Current native workflow, highest attempt or repository differs')
    actor=positive(environment.get('GITHUB_ACTOR_ID',''))
    require(run.get('actor',{}).get('id')==actor and event.get('sender',{}).get('id')==actor,
            'Actual triggering actor differs from native event')
    relation={'context_source_revision':context_sha,'native_head_sha':run.get('head_sha')}
    if event_name=='pull_request':
        number=event.get('number');require(type(number) is int and number>0,'Actual pull request number is required')
        pr=api.request('/pulls/'+str(number));original=event.get('pull_request',{})
        require(pr.get('number')==number and pr.get('state')=='open' and pr.get('base',{}).get('ref')=='main'
            and pr.get('head',{}).get('repo',{}).get('id')==repository_id and pr.get('base',{}).get('repo',{}).get('id')==repository_id
            and pr.get('head',{}).get('sha')==original.get('head',{}).get('sha')==run.get('head_sha')
            and pr.get('base',{}).get('sha')==original.get('base',{}).get('sha'), 'Current PR head, base or source ownership changed')
        base=commit_id(pr['base']['sha']);head=commit_id(pr['head']['sha']);merge=api.request('/git/commits/'+context_sha)
        require(merge.get('sha')==context_sha and [row.get('sha') for row in merge.get('parents',[])]==[base,head]
            and environment.get('GITHUB_REF')=='refs/pull/'+str(number)+'/merge', 'Tested context is not the actual PR synthetic merge')
        relation.update(pull_request=number,head=head,base=base,relationship='independently-read-test-merge')
    else:
        require(environment.get('GITHUB_REF')=='refs/heads/main' and run.get('head_branch')=='main'
            and run.get('head_sha')==context_sha and api.request('/commits/main').get('sha')==context_sha
            and actor==SOURCE['owner_id'], 'Manual infrastructure validation requires actual current owner-run main')
        relation['relationship']='current-main'
    return {'schema':1,'authority':'validation-only','scope':admission[1],'execution_repository':repository,
        'execution_repository_id':repository_id,'owner_id':owner_id,'run_id':run_id,'attempt':attempt,
        'workflow_id':run['workflow_id'],'check_suite_id':run['check_suite_id'],'event':event_name,'root_path':root_path,
        'source':relation,'standard':declared['standard'],'application_ready':False,'remote_writes':False},native


def observe(root,environment,job_name,*,api=None,declared=None,event=None,modules=None,with_frame=False):
    from scripts.standards.ci import load_ci
    callers={**DUTIES,'governance':GOVERNANCE}
    require(environment.get('GITHUB_JOB') in callers and callers[environment['GITHUB_JOB']]==job_name,
            'Actual native logical caller differs from its owned duty')
    tested=commit_id(environment.get('BIJUX_TESTED_SOURCE_REVISION'));root=clean_checkout(root,tested)
    require(git(root,'remote','get-url','origin') in {'https://github.com/bijux/bijux-iac','https://github.com/bijux/bijux-iac.git','git@github.com:bijux/bijux-iac','git@github.com:bijux/bijux-iac.git'}, 'Tested infrastructure checkout requires its actual official origin')
    if environment.get('GITHUB_REPOSITORY')==SOURCE['repository']:
        require(tested==environment.get('GITHUB_SHA'),'Foundation execution must test its actual context source')
    declared=profile() if declared is None else declared;event=event_document(environment) if event is None else event
    modules=modules or load_ci(root);api=api or modules[-1].NativeAPI(environment.get('GITHUB_REPOSITORY'),environment.get('BIJUX_NATIVE_READ_TOKEN',''))
    result,native=execution(environment,api,declared,event)
    jobs=[row for row in native['jobs']['jobs'] if row.get('name')==job_name]
    require(len(jobs)==1,'Actual physical validation caller is missing or ambiguous')
    population=modules[2].population({job_name:{'frontend':False,'timeout_seconds':1200}},
        {**native,'jobs':{'total_count':1,'jobs':jobs}},active_report=job_name)
    require(population[0]['status']=='pending','Native caller is not its actual running execution')
    observed={**result,'tested_source':{**SOURCE,'revision':tested},'job_name':job_name,
            'job_id':jobs[0]['id'],'check_run_url':jobs[0]['check_run_url']}
    return (observed,native) if with_frame else observed
