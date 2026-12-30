"""Validate complete source-bound duty records independently of claimed success."""
from __future__ import annotations
import re
from pathlib import PurePosixPath
from scripts.standards.source import require
from scripts.validation.github.contracts import DUTIES, COMMANDS, PUBLIC_READ_AUTHENTICATION, ORIGINAL_PLAN_SCOPE, STANDALONE_PLAN_SCOPE


def validate(value,duty,identity,*,terraform=None,plan_scope=None,authentication='anonymous'):
    expected={'schema','duty','status','native','input_digests','commands','application_ready','remote_writes'}
    if duty in {'terraform-format','terraform-validate','plan'}:expected.add('terraform')
    if duty=='plan':expected.add('plan')
    require(isinstance(value,dict) and value.get('schema')==1 and type(value['schema']) is int
        and set(value)==expected
        and value.get('duty')==duty and value.get('status')=='passed'
        and value.get('application_ready') is False and value.get('remote_writes') is False,
        'Required infrastructure duty did not pass without application authority')
    native=value.get('native');require(isinstance(native,dict) and native.get('job_name')==DUTIES[duty], 'Duty physical owner differs')
    for key in ('execution_repository','execution_repository_id','owner_id','run_id','attempt','workflow_id','check_suite_id','event','root_path','source','tested_source','standard'):
        require(native.get(key)==identity.get(key),'Duty source event revision or attempt differs')
    inputs=value.get('input_digests')
    require(isinstance(inputs,dict) and inputs and all(isinstance(name,str) and name and not PurePosixPath(name).is_absolute()
        and '..' not in PurePosixPath(name).parts and '\\' not in name and PurePosixPath(name).as_posix()==name and isinstance(digest,str)
        and re.fullmatch(r'[a-f0-9]{64}',digest) for name,digest in inputs.items()), 'Complete nonempty duty input digests are required')
    commands=value.get('commands')
    require(isinstance(commands,list) and commands and all(isinstance(row,dict) and type(row.get('returncode')) is int and row['returncode']==0
        and isinstance(row.get('argv'),list) and row['argv'] and all(isinstance(arg,str) for arg in row['argv'])
        and all(isinstance(row.get(key),str) and re.fullmatch(r'[a-f0-9]{64}',row[key]) for key in ('stdout_sha256','stderr_sha256'))
        for row in commands), 'Complete successful duty command observations are required')
    require([row['argv'] for row in commands]==COMMANDS[duty], 'Duty command population differs from its owned recipe')
    if duty in {'terraform-format','terraform-validate','plan'} and terraform is not None:
        require(value['terraform']==terraform,'Terraform installation differs from independently admitted supply')
    if duty=='plan':validate_plan(value,identity,plan_scope=plan_scope,authentication=authentication)
    return value


def validate_plan(value,identity,*,plan_scope=None,authentication='anonymous'):
    require(authentication in {'anonymous',PUBLIC_READ_AUTHENTICATION},'Unadmitted expected plan authentication')
    plan=value.get('plan',{});require(plan.get('github_authentication')==authentication and plan.get('application_ready') is False
        and plan.get('remote_writes') is False and isinstance(plan.get('scope'),list)
        and tuple(plan['scope']) in (ORIGINAL_PLAN_SCOPE, STANDALONE_PLAN_SCOPE)
        and not set(plan['scope'])&{'bijux-std','bijux-iac'} and plan.get('public_reads',{}).get('failures')==0
        and ('complete' not in plan.get('public_reads',{}) or plan['public_reads']['complete'] is True),
        'Plan scope or anonymous read-only boundary differs')
    if authentication != 'anonymous':
        require(plan['public_reads'].get('version')==2
                and plan['public_reads'].get('authentication')==authentication
                and plan['public_reads'].get('remote_writes') is False,
                'Plan did not retain the independently admitted public read mode')
    receipt=plan.get('plan',{})
    require(receipt.get('status')=='planned' and receipt.get('privileged') is False and receipt.get('remote_writes') is False
        and receipt.get('commit')==identity['tested_source']['revision'] and receipt.get('input_digests')==value['input_digests'],
        'Plan receipt lacks exact successful nonprivileged inputs')
    roles=receipt.get('authority_roles',{})
    require(isinstance(roles.get('github_development'),list)
        and len(roles['github_development'])==len(plan['scope'])
        and set(roles['github_development'])==set(plan['scope'])
        and roles.get('gitlab_development')==['bijux-iac','bijux-std'], 'Complete plan authority accounting differs')
    if plan_scope is not None:require(plan['scope']==sorted(plan_scope),'Plan borrowed another admitted inventory')
