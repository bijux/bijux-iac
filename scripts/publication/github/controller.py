"""Admit a qualified manual controller on protected accepted GitHub main."""
import hashlib
import re
from pathlib import Path

from scripts.publication.authority import require_controller
from scripts.publication.credentials import require
from scripts.publication.github.source import owning_modules
from scripts.publication.native import clean_checkout, commit_id, positive


def admit_controller(root, environment, *, api=None, policy=None, retirement=None):
    policy = policy or require_controller(root, 'github')
    require(policy.get('current_provider') == 'github' and isinstance(policy.get('github_policy'), dict)
            and policy['github_policy'].get('admission') == 'independently-qualified-production',
            'GitHub controller policy is unqualified or retired')
    owned = policy['github_policy']
    require(not any(environment.get(key) for key in ('GITLAB_CI', 'CI_PIPELINE_ID', 'CI_JOB_ID')),
            'GitHub controller cannot borrow GitLab execution context')
    require(all(environment.get(key) == value for key, value in {'GITHUB_ACTIONS': 'true',
        'GITHUB_REPOSITORY': 'bijux/bijux-iac', 'GITHUB_REPOSITORY_ID': '1223469411',
        'GITHUB_REPOSITORY_OWNER_ID': '222414480', 'GITHUB_EVENT_NAME': 'workflow_dispatch',
        'GITHUB_REF': 'refs/heads/main', 'GITHUB_JOB': 'execution'}.items()),
        'GitHub control requires its actual manual accepted-main execution')
    commit = commit_id(environment.get('GITHUB_SHA'))
    checkout = clean_checkout(root, commit)
    require(environment.get('GITHUB_WORKSPACE') == str(checkout), 'GitHub controller checkout identity differs')
    values = [environment.get(key, '') for key in ('GITHUB_RUN_ID', 'GITHUB_RUN_ATTEMPT')]
    require(all(isinstance(value, str) and value.isascii() and value.isdecimal() and int(value) > 0 for value in values),
            'Actual GitHub controller run and attempt are required')
    run_id, attempt = map(int, values)
    if api is None:
        token = environment.get('BIJUX_PUBLICATION_READ_TOKEN', '')
        require(bool(token), 'Explicit read-only controller credential is unavailable')
        api = owning_modules(root)[-1].NativeAPI('bijux/bijux-iac', token)
    initial = api.snapshot(run_id);run = initial['run'];repo = initial['repository']
    require(repo.get('id') == 1223469411 and repo.get('full_name') == 'bijux/bijux-iac'
            and repo.get('owner', {}).get('id') == 222414480 and repo.get('default_branch') == 'main',
            'Current controller repository numeric ownership differs')
    require(run.get('run_attempt') == attempt and run.get('head_sha') == commit and run.get('head_branch') == 'main'
            and run.get('event') == 'workflow_dispatch' and run.get('path') == '.github/workflows/publication-control.yml'
            and run.get('workflow_id') == owned.get('workflow_id') and positive(run.get('workflow_id'))
            and run.get('actor', {}).get('id') == 222414480 and run.get('triggering_actor', {}).get('id') == 222414480,
            'Actual controller workflow, owner, source or highest attempt differs')
    return complete_controller(root, api, policy, initial, commit, run_id, attempt, retirement)


def complete_controller(root, api, policy, initial, commit, run_id, attempt, retirement):
    require(api.request('/commits/main').get('sha') == commit and api.request('/branches/main').get('protected') is True,
            'Controller source is not current protected accepted main')
    expected = policy['github_policy'].get('required_contexts')
    require(isinstance(expected, list) and expected and all(isinstance(name, str) and name for name in expected)
            and len(set(expected)) == len(expected), 'Qualified controller protection contexts are unavailable')
    rules = api.request('/rules/branches/main')
    require(isinstance(rules, list), 'Actual controller protection readback is unavailable')
    checks = [check for rule in rules if rule.get('type') == 'required_status_checks'
              for check in rule.get('parameters', {}).get('required_status_checks', [])]
    require({check.get('context') for check in checks} == set(expected)
            and all(check.get('integration_id') == 15368 for check in checks),
            'Actual native protection bindings differ or retain the old publisher')
    require(hashlib.sha256((Path(root) / '.github/workflows/publication-control.yml').read_bytes()).hexdigest()
            == policy['github_policy'].get('root_sha256'), 'Controller root differs from independently qualified source')
    jobs = initial['jobs'];checks = initial['checks'];run = initial['run']
    require(isinstance(checks.get('check_runs'), list) and checks.get('total_count') == len(checks['check_runs'])
            and all(positive(row.get('id')) for row in checks['check_runs'])
            and len({row['id'] for row in checks['check_runs']}) == len(checks['check_runs']),
            'Complete independent controller check population is unavailable')
    require(jobs.get('total_count') == 2 and len(jobs.get('jobs', [])) == 2
            and {row.get('name') for row in jobs['jobs']} == {'publication / admission', 'publication / control'},
            'Complete controller physical job population differs')
    selected = [row for row in jobs['jobs'] if row['name'] == 'publication / control']
    require(len(selected) == 1, 'Actual publication caller is ambiguous')
    caller = selected[0]
    for job in jobs['jobs']:
        physical = [row for row in checks['check_runs'] if row.get('url') == job.get('check_run_url')]
        prefix = 'https://api.github.com/repos/bijux/bijux-iac/check-runs/'
        url = job.get('check_run_url', '')
        require(len(physical) == 1 and positive(job.get('id')) and job.get('run_id') == run_id
                and job.get('run_attempt') == attempt and job.get('head_sha') == commit
                and isinstance(url, str) and re.fullmatch(re.escape(prefix) + r'[1-9][0-9]*', url)
                and physical[0]['id'] == int(url[len(prefix):])
                and physical[0].get('app', {}).get('id') == 15368
                and physical[0].get('app', {}).get('slug') == 'github-actions'
                and physical[0].get('check_suite', {}).get('id') == run.get('check_suite_id')
                and physical[0].get('head_sha') == commit and physical[0].get('name') == job['name']
                and physical[0].get('status') == job.get('status') and physical[0].get('conclusion') == job.get('conclusion'),
                'Controller physical job/check App suite or attempt differs')
        require((job is caller and job.get('status') == 'in_progress' and job.get('conclusion') is None)
                or (job is not caller and job.get('status') == 'completed' and job.get('conclusion') == 'success'),
                'Controller admission or active caller lifecycle differs')
    retired = {'status': 'not-read', 'legacy_history': 'unavailable'}
    if retirement is not None:
        retired = retirement()
        require(retired.get('status') == 'observed-nonexecuting', 'Old controller ownership has not retired')
    require(api.snapshot(run_id) == initial and api.request('/commits/main').get('sha') == commit,
            'Controller ownership or current source changed during admission')
    return {'status': 'admitted', 'scope': 'controller', 'provider': 'github', 'commit_sha': commit,
            'run_id': run_id, 'attempt': attempt, 'job_id': caller['id'],
            'generation': policy['generation'], 'retirement': retired}
