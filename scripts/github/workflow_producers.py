"""Resolve check identities through current Actions runs and attempt-specific jobs."""
from __future__ import annotations

import re

from scripts.inventory.authority import GITHUB_IDENTITIES

WORKFLOW_PATH = re.compile(r'\.github/workflows/[A-Za-z0-9][A-Za-z0-9_.-]*\.ya?ml')
STATUSES = {'queued', 'in_progress', 'completed', 'waiting', 'pending', 'requested'}
CONCLUSIONS = {'success', 'failure', 'neutral', 'cancelled', 'skipped', 'timed_out',
               'action_required', 'stale', 'startup_failure'}


def outcome_identity(row):
    outcome = {}
    for key, allowed in (('status', STATUSES), ('conclusion', CONCLUSIONS)):
        if key in row:
            value = row[key]
            outcome[key] = value if ((isinstance(value, str) and value in allowed)
                                     or (key == 'conclusion' and value is None)) else 'unknown'
    return outcome


def positive_id(value):
    return type(value) is int and value > 0


def pull_request_sources(run):
    return [{'number': pr['number'], **{side: {'sha': pr[side]['sha'], 'ref': pr[side]['ref'],
                      'repo': {'id': pr[side]['repo']['id']}} for side in ('head', 'base')}}
            for pr in run['pull_requests']]


def require_recorded_pull_request_source(repository, sources, accepted_pr):
    if not isinstance(accepted_pr, dict) or not positive_id(accepted_pr.get('number')):
        raise ValueError('accepted pull request source is unavailable')
    for side in ('head', 'base'):
        expected = accepted_pr.get(side)
        if (not isinstance(expected, dict) or not isinstance(expected.get('sha'), str)
                or not re.fullmatch(r'[0-9a-f]{40}', expected['sha'])
                or not isinstance(expected.get('ref'), str) or not expected['ref']
                or not isinstance(expected.get('repo'), dict)
                or not positive_id(expected['repo'].get('id'))
                or expected['repo']['id'] != GITHUB_IDENTITIES[repository]
                or expected['repo'].get('full_name') != 'bijux/' + repository):
            raise ValueError('accepted pull request source identity is unavailable')
    if not isinstance(sources, list) or len(sources) != 1:
        raise ValueError('recorded pull request source is unavailable')
    source = sources[0]
    if (not isinstance(source, dict) or not positive_id(source.get('number'))
            or source['number'] != accepted_pr['number']):
        raise ValueError('recorded pull request association is unavailable')
    for side in ('head', 'base'):
        observed = source.get(side)
        if (not isinstance(observed, dict) or not isinstance(observed.get('repo'), dict)
                or not positive_id(observed['repo'].get('id'))
                or any(observed.get(key) != accepted_pr[side][key] for key in ('sha', 'ref'))
                or observed['repo']['id'] != accepted_pr[side]['repo']['id']):
            raise ValueError('recorded pull request source differs from the accepted merge')


class WorkflowExecutionUnavailable(ValueError):
    """Retain only validated source identity when executed revision is unavailable."""
    def __init__(self, message, run):
        super().__init__(message)
        self.source_evidence = {**{key: run[key] for key in (
            'workflow_id', 'check_suite_id', 'run_attempt', 'head_sha', 'head_branch', 'event')},
            **outcome_identity(run),
            'run_id': run['id'], 'workflow_path': run['path'],
            'repository_id': run['repository']['id'], 'pull_request_sources': pull_request_sources(run),
            'execution_status': 'unavailable', 'reusable_closure': 'unverified'}


def run_signature(run):
    keys = ('id', 'workflow_id', 'check_suite_id', 'run_attempt', 'run_number', 'name', 'path',
            'head_sha', 'head_branch', 'event', 'status', 'conclusion')
    return ({key: run.get(key) for key in keys},
            [(run[key].get('id'), run[key].get('full_name')) for key in ('repository', 'head_repository')],
            sorted(pull_request_sources(run), key=lambda pr: pr['number']))


def workflow_run_identity(repository, commit, suite, run):
    if (not isinstance(run, dict)
            or not all(positive_id(run.get(key)) for key in ('id', 'workflow_id', 'check_suite_id', 'run_attempt', 'run_number'))
            or run['check_suite_id'] != suite or run.get('head_sha') != commit
            or not all(isinstance(run.get(key), str) and run[key] for key in ('name', 'head_branch', 'event', 'path'))
            or not WORKFLOW_PATH.fullmatch(run['path'])
            or not isinstance(run.get('pull_requests'), list)):
        raise ValueError('malformed Actions workflow run identity')
    for key in ('repository', 'head_repository'):
        observed = run.get(key)
        if (not isinstance(observed, dict) or not positive_id(observed.get('id'))
                or observed['id'] != GITHUB_IDENTITIES[repository]
                or observed.get('full_name') != 'bijux/' + repository):
            raise ValueError('Actions workflow run repository identity is unavailable')
    for pr in run['pull_requests']:
        if not isinstance(pr, dict) or not positive_id(pr.get('number')):
            raise ValueError('malformed Actions workflow pull request identity')
        for side in ('head', 'base'):
            source = pr.get(side)
            if (not isinstance(source, dict) or not isinstance(source.get('sha'), str)
                    or not re.fullmatch(r'[0-9a-f]{40}', source['sha'])
                    or not isinstance(source.get('ref'), str) or not source['ref']
                    or not isinstance(source.get('repo'), dict)
                    or not positive_id(source['repo'].get('id'))
                    or source['repo']['id'] != GITHUB_IDENTITIES[repository]
                    or source['repo'].get('name') != repository
                    or source['repo'].get('url') != 'https://api.github.com/repos/bijux/' + repository):
                raise ValueError('malformed Actions workflow recorded pull request source')
    if len({pr['number'] for pr in run['pull_requests']}) != len(run['pull_requests']):
        raise ValueError('ambiguous Actions workflow pull request identity')


def qualify_workflow_producers(observation, runs, suites, required_contexts, accepted_pr):
    """Keep every check diagnostic, qualifying only the latest context candidates."""
    latest = {}
    for check in runs:
        if required_contexts is not None and check['name'] not in required_contexts:
            continue
        if check['id'] > latest.get(check['name'], {}).get('id', -1):
            latest[check['name']] = check
    base = f'repos/bijux/{observation.repository}'
    resolved, details, catalogue, numbers = {}, {}, {}, {}
    for suite in suites if latest else []:
        suite_id = suite['id']
        listed = observation.collection(
            f'{base}/actions/runs?check_suite_id={suite_id}&head_sha={observation.commit}', 'workflow_runs')
        if len(listed) != 1:
            raise ValueError('check suite must identify exactly one Actions workflow run')
        candidate = listed[0]
        workflow_run_identity(observation.repository, observation.commit, suite_id, candidate)
        run = observation.read(f"{base}/actions/runs/{candidate['id']}")
        workflow_run_identity(observation.repository, observation.commit, suite_id, run)
        if run_signature(run) != run_signature(candidate):
            raise ValueError('Actions workflow run changed since discovery')
        if run['id'] in details:
            raise ValueError('duplicate Actions workflow run across suites')
        key = run['workflow_id'], run['event'], run['head_branch']
        rank = key, run['run_number']
        if rank in numbers:
            raise ValueError('ambiguous Actions workflow run number')
        numbers[rank] = run['id']
        catalogue[key] = max(catalogue.get(key, 0), run['run_number'])
        details[run['id']] = run
        resolved[suite_id] = run, None, None
    for check in latest.values():
        suite = check['check_suite']['id']
        run, jobs, blob = resolved[suite]
        if run['run_number'] != catalogue[run['workflow_id'], run['event'], run['head_branch']]:
            raise ValueError('check belongs to a superseded Actions workflow run')
        if run['event'] == 'pull_request':
            try:
                require_recorded_pull_request_source(observation.repository, pull_request_sources(run), accepted_pr)
            except ValueError as error:
                raise WorkflowExecutionUnavailable(str(error), run) from error
        if run.get('status') != 'completed' or run.get('conclusion') != 'success':
            raise ValueError('current Actions workflow attempt is not successful')
        if jobs is None:
            workflow = observation.read(f"{base}/actions/workflows/{run['workflow_id']}")
            if (not isinstance(workflow, dict) or not positive_id(workflow.get('id'))
                    or workflow['id'] != run['workflow_id'] or workflow.get('path') != run['path']
                    or workflow.get('name') != run['name'] or workflow.get('state') != 'active'):
                raise ValueError('Actions workflow identity is unavailable or conflicting')
            jobs = observation.collection(
                f"{base}/actions/runs/{run['id']}/attempts/{run['run_attempt']}/jobs", 'jobs')
            job_checks = {}
            for job in jobs:
                if (not positive_id(job.get('run_id')) or job['run_id'] != run['id']
                        or not positive_id(job.get('run_attempt')) or job['run_attempt'] != run['run_attempt']
                        or job.get('head_sha') != observation.commit
                        or not isinstance(job.get('name'), str) or not job['name']
                        or not isinstance(job.get('check_run_url'), str)):
                    raise ValueError('malformed current Actions job identity')
                match = re.fullmatch(r'https://api\.github\.com/' + re.escape(base) + r'/check-runs/([1-9][0-9]*)', job['check_run_url'])
                if not match or int(match[1]) in job_checks:
                    raise ValueError('ambiguous or foreign Actions job check identity')
                job_checks[int(match[1])] = job
            resolved[suite] = run, job_checks, None
        run, jobs, blob = resolved[suite]
        job = jobs.get(check['id'])
        if (job is None or job['name'] != check['name'] or job.get('status') != check.get('status')
                or job.get('conclusion') != check.get('conclusion')):
            raise ValueError('check does not match a current Actions attempt job')
        if run['event'] == 'pull_request':
            raise WorkflowExecutionUnavailable('immutable executed pull request workflow revision is unavailable', run)
        if run['event'] not in {'push', 'schedule', 'workflow_dispatch'}:
            raise WorkflowExecutionUnavailable('immutable executed workflow revision is unavailable for this event', run)
        if blob is None:
            source = observation.read(f"{base}/contents/{run['path']}?ref={observation.commit}")
            if (not isinstance(source, dict) or source.get('type') != 'file'
                    or source.get('path') != run['path'] or not isinstance(source.get('sha'), str)
                    or not re.fullmatch(r'[0-9a-f]{40}', source['sha'])):
                raise ValueError('Actions workflow source blob identity is unavailable')
            blob = source['sha']
            resolved[suite] = run, jobs, blob
        check['producer'] = {'workflow_id': run['workflow_id'], 'workflow_path': run['path'],
                             'execution_revision': observation.commit, 'reusable_closure': 'unverified',
                             'workflow_blob_sha': blob,
                             'workflow_name': run['name'], 'run_id': run['id'], 'run_attempt': run['run_attempt'],
                             'job_id': job['id'], 'event': run['event'], 'head_branch': run['head_branch'],
                             'pull_requests': [pr['number'] for pr in run['pull_requests']],
                             'pull_request_sources': pull_request_sources(run),
                             'repository_id': run['repository']['id']}
    return details


def recheck_workflow_runs(observation, details):
    for identifier, expected in details.items():
        current = observation.read(f'repos/bijux/{observation.repository}/actions/runs/{identifier}')
        if current != expected:
            raise ValueError('current Actions attempt changed during check observation')
