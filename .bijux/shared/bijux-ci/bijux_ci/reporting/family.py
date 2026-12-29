"""Reconcile source-owned physical jobs, independent discovery and report completion."""
from __future__ import annotations
from datetime import datetime
import hashlib
import json
import re

from ..contracts.coverage import verify_coverage,validate_discovery
from ..contracts.discovery import require
from ..execution.graph import owners

OWNING_SHORT_JOB_TIMEOUT_SECONDS = 600


def native_owners(root,*,include_github_policy=False,standards_only=False):
    require(type(standards_only) is bool,'Explicit standards ownership selection required')
    require(type(include_github_policy) is bool,'Explicit native policy family selection required')
    result={name:dict(row) for name,row in owners(root,standards_only=standards_only).items() if row['operation']!='policy'}
    result['std / contract discovery']=dict(operation='discovery',stage='planning',frontend=False,args=[],paths=[],needs=[],timeout_seconds=1800)
    if include_github_policy:
        for row in result.values():
            if row['timeout_seconds'] == 180 or row['operation'] == 'plan':
                row['timeout_seconds'] = OWNING_SHORT_JOB_TIMEOUT_SECONDS
        result['policy / github']=dict(operation='github-policy',stage='validation',frontend=False,
            args=[],paths=[],needs=[],timeout_seconds=600)
    if standards_only:
        result={name:row for name,row in result.items() if not row['frontend']}
    return result


def stamp(value):
    require(isinstance(value,str),'Actual native lifecycle timestamp is required')
    result=datetime.fromisoformat(value.replace('Z','+00:00'))
    require(result.tzinfo is not None,'Native lifecycle timestamp requires a timezone')
    return result


def population(expected,native,*,active_report=None):
    require(isinstance(native,dict) and isinstance(native.get('run'),dict)
            and isinstance(native.get('attempt'),dict),'Current native run and actual attempt frame are unavailable')
    run,frame=native['run'],native['attempt']
    require(type(run.get('id')) is int and run['id']>0 and type(run.get('run_attempt')) is int and run['run_attempt']>0
            and frame.get('id')==run['id'] and frame.get('run_attempt')==run['run_attempt']
            and frame.get('head_sha')==run.get('head_sha') and frame.get('workflow_id')==run.get('workflow_id')
            and frame.get('check_suite_id')==run.get('check_suite_id'),
            'Latest native run attempt workflow or suite differs')
    repository=native.get('repository')
    require(isinstance(repository,dict) and type(repository.get('id')) is int and repository['id']>0
            and run.get('repository',{}).get('id')==repository['id']
            and isinstance(repository.get('full_name'),str),'Native numeric repository identity is unavailable')
    jobs=native.get('jobs');checks=native.get('checks')
    require(isinstance(jobs,dict) and isinstance(jobs.get('jobs'),list) and type(jobs.get('total_count')) is int
            and jobs['total_count']==len(jobs['jobs']) and all(isinstance(row,dict) for row in jobs['jobs'])
            and len({row.get('id') for row in jobs['jobs']})==len(jobs['jobs'])
            and len({row.get('name') for row in jobs['jobs']})==len(jobs['jobs'])
            and {row.get('name') for row in jobs['jobs']}==set(expected),
            'Complete physical owner census is missing duplicated or unexpected')
    require(isinstance(checks,dict) and isinstance(checks.get('check_runs'),list)
            and type(checks.get('total_count')) is int and checks['total_count']==len(checks['check_runs'])
            and all(isinstance(row,dict) and type(row.get('id')) is int and row['id']>0 for row in checks['check_runs'])
            and len({row['id'] for row in checks['check_runs']})==len(checks['check_runs']),
            'Complete independent filter-all check population is unavailable')
    require(all(isinstance(row.get('url'),str) and row['url'] for row in checks['check_runs'])
            and len({row['url'] for row in checks['check_runs']})==len(checks['check_runs']),
            'Conflicting or missing physical check URLs in the independent population')
    by_url={row.get('url'):row for row in checks['check_runs']};seen_checks=set();observed=[]
    prefix='https://api.github.com/repos/'+repository['full_name']+'/check-runs/'
    started=stamp(frame.get('run_started_at'))
    for row in jobs['jobs']:
        name=row['name'];url=row.get('check_run_url')
        require(type(row.get('id')) is int and row['id']>0 and row.get('run_id')==run['id']
                and row.get('run_attempt')==run['run_attempt'] and row.get('head_sha')==run['head_sha']
                and isinstance(url,str) and re.fullmatch(re.escape(prefix)+r'[1-9][0-9]*',url),
                'Native job source attempt or physical check URL differs')
        check=by_url.get(url)
        require(isinstance(check,dict) and check['id']==int(url[len(prefix):]) and check['id'] not in seen_checks
                and check.get('name')==name and check.get('head_sha')==run['head_sha']
                and check.get('check_suite',{}).get('id')==run['check_suite_id']
                and check.get('app',{}).get('id')==15368 and check.get('app',{}).get('slug')=='github-actions'
                and check.get('status')==row.get('status') and check.get('conclusion')==row.get('conclusion'),
                'Native App suite or exact physical job/check member differs')
        seen_checks.add(check['id'])
        created,began=stamp(row.get('created_at')),stamp(row.get('started_at'))
        require(created<=began and started<=began,'A projected earlier job is not fresh execution in this attempt')
        pending=name==active_report and row.get('status')=='in_progress' and row.get('conclusion') is None
        if pending:
            require(row.get('completed_at') is None,'Active report has contradictory completion metadata');seconds=None
        else:
            require(row.get('status')=='completed' and row.get('conclusion')=='success',
                    'Failed cancelled skipped missing or nonterminal prerequisite cannot qualify')
            ended=stamp(row.get('completed_at'));require(began<=ended,'Native job lifecycle order differs')
            seconds=(ended-began).total_seconds();limit=expected[name]['timeout_seconds']
            require(seconds<limit if expected[name]['frontend'] else seconds<=limit,
                    'Actual whole job exceeded its unchanged source-owned hard limit')
        observed.append({'owner':name,'job_id':row['id'],'check_run_url':url,'run_id':run['id'],
            'attempt':run['run_attempt'],'head_sha':run['head_sha'],'status':'pending' if pending else 'passed',
            'seconds':seconds,'queue_seconds':(began-created).total_seconds()})
    return sorted(observed,key=lambda row:row['owner'])


def report(expected,native,*,source,discovery,repeated_discovery,partitions,frontend):
    require('std / report' in expected and 'std / contract discovery' in expected,
            'Report and independent discovery owners are mandatory')
    observed=population(expected,native,active_report='std / report')
    units=verify_coverage(partitions,source,discovery=discovery)
    validate_discovery(repeated_discovery,source,
                       compact=all(row['schema_version']==2 for row in partitions))
    require(discovery==repeated_discovery,'Report discovery differs from the independently retained owner')
    require(all(type(row.get('frontend')) is bool for row in expected.values()),
            'Each accepted native owner must declare its frontend responsibility')
    if any(row['frontend'] for row in expected.values()):
        require(isinstance(frontend,dict) and frontend.get('status')=='passed'
                and frontend.get('source_identity',{}).get('head')==source
                and type(frontend.get('executed_cases')) is int and frontend['executed_cases']>0
                and isinstance(frontend.get('expected_case_ids'),list)
                and frontend['expected_case_ids']==frontend.get('executed_case_ids')
                and len(frontend['expected_case_ids'])==frontend['executed_cases'],
                'Complete source-bound independently inventoried frontend cases are required')
    else:
        require(frontend is None, 'Standards-only reports cannot claim frontend evidence')
        frontend={'status':'not-owned'}
    return {'schema_version':1,'validation':'passed','report_completion':'pending','origin_verification':'unavailable',
            'tested_source':source,'native_run_id':native['run']['id'],'native_attempt':native['run']['run_attempt'],
            'native_head_sha':native['run']['head_sha'],'unit_coverage':units,'frontend_coverage':frontend,
            'native_owners':observed,'publication_authorization':False}


def completed(report_body,expected,native,*,verified_origin):
    require(isinstance(report_body,bytes) and 0<len(report_body)<=16*1024*1024,'Actual bounded signed report bytes are required')
    value=json.loads(report_body)
    require(isinstance(value,dict) and value.get('schema_version')==1 and value.get('validation')=='passed'
            and value.get('report_completion')=='verified-success' and value.get('signer_completion')=='pending'
            and value.get('producer')=='trusted-native-collector' and value.get('role')=='standards',
            'Signed report does not have the accepted trusted collector lifecycle')
    require(isinstance(verified_origin,dict) and verified_origin.get('status')=='verified'
            and verified_origin.get('subject_sha256')==hashlib.sha256(report_body).hexdigest()
            and verified_origin.get('closure',{}).get('status')=='verified',
            'Report requires fresh maintained verification and its complete source closure')
    execution=verified_origin.get('execution',{})
    require(verified_origin.get('context_source',{}).get('revision')==value.get('context_source_revision')
            and verified_origin.get('tested_source',{}).get('revision')==value.get('tested_source')
            and verified_origin.get('tested_source',{}).get('repository')==value.get('tested_source_repository')
            and verified_origin.get('tested_source',{}).get('relationship')=='accepted-executed-root-checkout-contract',
            'Authenticated context or accepted root checkout differs from the actual tested source')
    require(execution.get('run_id')==value['native_run_id']==native['run']['id']
            and execution.get('attempt')==value['native_attempt']==native['run']['run_attempt']
            and execution.get('native_head_sha')==value['native_head_sha']==native['run']['head_sha'],
            'Report signed invocation differs from the current native family')
    signer=verified_origin.get('signer',{});declared=value.get('signer',{})
    require(type(signer.get('job_id')) is int and signer['job_id']==declared.get('job_id')
            and declared.get('owner') not in expected,'Signed report must separate its accepted signer from case owners')
    signers=[row for row in native['jobs']['jobs'] if row.get('id')==signer['job_id']]
    require(len(signers)==1 and signers[0].get('name')==declared.get('owner')
            and signers[0].get('check_run_url')==signer.get('check_run_url')
            and signers[0].get('status')=='completed' and signers[0].get('conclusion')=='success',
            'The separately scheduled actual signer has not completed successfully')
    remaining=[row for row in native['jobs']['jobs'] if row['id']!=signer['job_id']]
    require(native['jobs'].get('total_count')==len(remaining)+1,'Complete final signer and workload census is required')
    observed=population(expected,{**native,'jobs':{'total_count':len(remaining),'jobs':remaining}})
    previous={row['owner']:(row['job_id'],row['check_run_url']) for row in value['native_owners']}
    require(previous=={row['owner']:(row['job_id'],row['check_run_url']) for row in observed},
            'Physical family changed after report production')
    return {'schema_version':1,'validation':'passed','report_completion':'verified-success',
            'report_sha256':hashlib.sha256(report_body).hexdigest(),'native_owners':observed,'signer_completion':'verified-success',
            'origin':verified_origin,'publication_authorization':False}
