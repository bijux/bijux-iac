"""Admit only the actual source-owned manual GitHub foundation controller."""
from __future__ import annotations

from pathlib import Path
import re

from scripts.governance.transition.github.native_policy import contract as native_contract
from scripts.publication.credentials import require
from scripts.publication.github.claim_reads import accepted_inputs
from scripts.publication.images.claims import CONTROLLER, positive
from scripts.standards.source import clean_checkout, commit_id, git


def admit_request(root, environment, *, contract, api, signer_revision=None):
    """Reject a foreign request in the actual dependency job before private keys."""
    from scripts.publication.images.control import ControlRequest
    request = ControlRequest.from_environment(environment, contract=contract, signer_revision=signer_revision)
    require(all(environment.get(key) == value for key, value in {
        'GITHUB_ACTIONS': 'true', 'GITHUB_REPOSITORY': CONTROLLER['repository'],
        'GITHUB_REPOSITORY_ID': str(CONTROLLER['repository_id']),
        'GITHUB_REPOSITORY_OWNER_ID': str(CONTROLLER['owner_id']), 'GITHUB_EVENT_NAME': 'workflow_dispatch',
        'GITHUB_REF': 'refs/heads/main', 'GITHUB_JOB': 'admission',
        'GITHUB_ACTOR_ID': str(CONTROLLER['owner_id']), 'GITHUB_TRIGGERING_ACTOR': 'bijux'}.items()),
        'Foundation admission requires its actual owner-run native dependency job')
    revision = commit_id(environment.get('GITHUB_SHA')); root = clean_checkout(root, revision)
    require(environment.get('GITHUB_WORKSPACE') == str(root)
            and git(root, 'remote', 'get-url', 'origin') in {
                'https://github.com/bijux/bijux-iac', 'https://github.com/bijux/bijux-iac.git'},
            'Foundation dependency checkout differs from its exact official source')
    accepted_inputs(root, revision)
    run_id = _native_number(environment.get('GITHUB_RUN_ID'))
    attempt = _native_number(environment.get('GITHUB_RUN_ATTEMPT'))
    declared = native_contract(CONTROLLER['repository'])
    require(declared.get('app_id') == 15368 and isinstance(declared.get('contexts'), list)
            and len(declared['contexts']) == len(set(declared['contexts'])) == 10,
            'Complete current owning native dependency contract required')
    _main(api, revision, declared['contexts'])
    frame = api.snapshot(run_id); run = frame['run']; repository = frame['repository']
    workflow = api.request('/actions/workflows/publication-control.yml')
    require(repository.get('full_name') == CONTROLLER['repository']
            and type(repository.get('id')) is int and repository['id'] == CONTROLLER['repository_id']
            and repository.get('owner', {}).get('id') == CONTROLLER['owner_id']
            and run.get('id') == run_id and run.get('run_attempt') == attempt
            and run.get('head_sha') == revision and run.get('head_branch') == 'main'
            and run.get('event') == 'workflow_dispatch' and run.get('path') == CONTROLLER['workflow']
            and run.get('workflow_id') == workflow.get('id') and positive(workflow.get('id'))
            and workflow.get('state') == 'active'
            and all(run.get(key, {}).get('id') == CONTROLLER['owner_id'] for key in ('actor', 'triggering_actor'))
            and run.get('status') == 'in_progress' and run.get('conclusion') is None,
            'Foundation dependency native source, workflow, actor or highest attempt differs')
    jobs = frame['jobs']; checks = frame['checks']
    require(isinstance(jobs.get('jobs'), list) and jobs.get('total_count') == len(jobs['jobs'])
            and {row.get('name') for row in jobs['jobs']} <= {'publication / admission', 'publication / control'},
            'Foundation dependency population is incomplete or has an unexpected owner')
    selected = [row for row in jobs['jobs'] if row.get('name') == 'publication / admission']
    require(len(selected) == 1, 'Exact native admission owner is missing or ambiguous')
    job = selected[0]
    matches = [row for row in checks.get('check_runs', []) if row.get('url') == job.get('check_run_url')]
    prefix = 'https://api.github.com/repos/bijux/bijux-iac/check-runs/'
    url = job.get('check_run_url', '')
    require(positive(job.get('id')) and job.get('run_id') == run_id and job.get('run_attempt') == attempt
            and job.get('head_sha') == revision and job.get('status') == 'in_progress' and job.get('conclusion') is None
            and isinstance(url, str) and re.fullmatch(re.escape(prefix) + r'[1-9][0-9]*', url)
            and len(matches) == 1 and matches[0].get('id') == int(url[len(prefix):])
            and matches[0].get('app', {}).get('id') == 15368
            and matches[0].get('app', {}).get('slug') == 'github-actions'
            and matches[0].get('check_suite', {}).get('id') == run.get('check_suite_id')
            and matches[0].get('head_sha') == revision and matches[0].get('name') == job['name']
            and matches[0].get('status') == 'in_progress' and matches[0].get('conclusion') is None,
            'Foundation dependency physical job/check differs from its current native attempt')
    require(api.request('/commits/main').get('sha') == revision,
            'Foundation dependency source advanced before credential admission')
    return request


def _native_number(value):
    require(isinstance(value, str) and re.fullmatch(r'[1-9][0-9]{0,19}', value),
            'Actual controller run and attempt must be canonical positive native identities')
    return int(value)


def _main(api, revision, contexts):
    head = api.request('/commits/main')
    require(head.get('sha') == revision and isinstance(head.get('parents'), list) and len(head['parents']) == 2
            and api.request('/branches/main').get('protected') is True,
            'Foundation controller source is not current protected normal-merge main')
    rules = api.request('/rules/branches/main')
    require(isinstance(rules, list), 'Current foundation controller protection is unavailable')
    groups = [row.get('parameters') for row in rules if row.get('type') == 'required_status_checks']
    require(groups and all(isinstance(row, dict) and row.get('strict_required_status_checks_policy') is True
                and row.get('do_not_enforce_on_create') is False
                and isinstance(row.get('required_status_checks'), list) for row in groups),
            'Current controller must retain strict source-owned native status admission')
    checks = [item for row in groups for item in row['required_status_checks']]
    require(len(checks) == len(contexts) and {row.get('context') for row in checks} == set(contexts)
            and all(row.get('integration_id') == 15368 for row in checks),
            'Current controller protection retains another writer or differs from its owning native checks')


def admit(root, environment, *, api, population):
    """Current native/source facts supply admission; no JSON qualification flag does.

    This checks controller identity before App credentials are used. Retired
    runtime custody, source producer verification and package exclusion remain
    independent live stages and must all succeed before any target dispatch.
    """
    require(all(environment.get(key) == value for key, value in {
        'GITHUB_ACTIONS': 'true', 'GITHUB_REPOSITORY': CONTROLLER['repository'],
        'GITHUB_REPOSITORY_ID': str(CONTROLLER['repository_id']),
        'GITHUB_REPOSITORY_OWNER_ID': str(CONTROLLER['owner_id']), 'GITHUB_EVENT_NAME': 'workflow_dispatch',
        'GITHUB_REF': 'refs/heads/main', 'GITHUB_JOB': 'execution', 'GITHUB_ACTOR_ID': str(CONTROLLER['owner_id']),
        'GITHUB_TRIGGERING_ACTOR': 'bijux'}.items())
        and not any(environment.get(key) for key in ('GITLAB_CI', 'CI_PIPELINE_ID', 'CI_JOB_ID')),
        'Foundation control requires the actual owner-run accepted-main GitHub execution')
    revision = commit_id(environment.get('GITHUB_SHA')); root = clean_checkout(root, revision)
    require(environment.get('GITHUB_WORKSPACE') == str(root)
            and git(root, 'remote', 'get-url', 'origin') in {
                'https://github.com/bijux/bijux-iac', 'https://github.com/bijux/bijux-iac.git'},
            'Foundation controller must execute its exact ordinary official checkout')
    inputs = accepted_inputs(root, revision)
    require(CONTROLLER['workflow'] in inputs, 'Source-owned controller workflow is absent from accepted input bytes')
    run_id = _native_number(environment.get('GITHUB_RUN_ID'))
    attempt = _native_number(environment.get('GITHUB_RUN_ATTEMPT'))
    declared = native_contract(CONTROLLER['repository'])
    contexts = declared['contexts']
    require(declared.get('app_id') == 15368 and isinstance(contexts, list) and len(contexts) == 10
            and len(set(contexts)) == 10, 'Complete owning ten-context native controller declaration required')
    _main(api, revision, contexts)
    workflow = api.request('/actions/workflows/publication-control.yml')
    require(workflow.get('path') == CONTROLLER['workflow'] and positive(workflow.get('id'))
            and workflow.get('state') == 'active', 'Exact active native controller workflow required')
    frame = api.snapshot(run_id); repo = frame['repository']; run = frame['run']
    require(repo.get('full_name') == CONTROLLER['repository'] and type(repo.get('id')) is int
            and repo['id'] == CONTROLLER['repository_id'] and repo.get('owner', {}).get('id') == CONTROLLER['owner_id']
            and repo.get('default_branch') == 'main' and repo.get('private') is False
            and repo.get('archived') is False and repo.get('disabled') is False,
            'Current native controller repository identity or public runtime custody differs')
    require(type(run.get('id')) is int and run['id'] == run_id
            and type(run.get('run_attempt')) is int and run['run_attempt'] == attempt
            and run.get('head_sha') == revision and run.get('head_branch') == 'main'
            and run.get('event') == 'workflow_dispatch' and run.get('path') == CONTROLLER['workflow']
            and run.get('workflow_id') == workflow['id'] and run.get('status') == 'in_progress'
            and run.get('conclusion') is None
            and all(run.get(key, {}).get('id') == CONTROLLER['owner_id'] for key in ('actor', 'triggering_actor')),
            'Controller actual manual source, owner, workflow or highest attempt differs')
    observed = population({name: {'frontend': False, 'timeout_seconds': 600}
        for name in ('publication / admission', 'publication / control')}, frame, active_report='publication / control')
    caller = next(row for row in observed if row['owner'] == 'publication / control')
    require(caller['status'] == 'pending' and all(row['status'] == 'passed' for row in observed if row is not caller),
            'Controller admission dependency or unique actual running caller differs')
    require(api.snapshot(run_id) == frame, 'Complete native controller frame changed during admission')
    _main(api, revision, contexts)
    require(accepted_inputs(root, revision) == inputs, 'Accepted controller source bytes changed during admission')
    return {'status': 'admitted', 'scope': 'controller', 'provider': 'github', 'commit_sha': revision,
        'run_id': run_id, 'attempt': attempt, 'job_id': caller['job_id'],
        'admission': 'current-source-owned-manual', 'workflow_id': workflow['id']}
