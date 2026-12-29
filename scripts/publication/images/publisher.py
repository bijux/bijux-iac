"""Bind claim use to the actual current source-owned native publisher stage."""
from __future__ import annotations

from datetime import datetime
import re

from scripts.publication.credentials import ACTOR, ACTOR_ID, require
from scripts.publication.images import claims

JOBS = ('image / prepare', 'image / build / linux-amd64', 'image / build / linux-arm64',
        'image / assemble', 'image / candidate origin', 'image / promote', 'image / release origin')


def current_run(api, subject, run_id):
    """Bind an acknowledged new dispatch without waiting for claim-consuming jobs."""
    require(claims.positive(run_id), 'Exact acknowledged publisher run required')
    run = api.request('/actions/runs/' + str(run_id))
    workflow = api.request('/actions/workflows/release-foundation-image.yml')
    require(run.get('id') == run_id and type(run.get('id')) is int
            and type(run.get('run_attempt')) is int and run['run_attempt'] == 1
            and run.get('repository', {}).get('id') == subject['repository_id']
            and run.get('head_sha') == subject['source_revision'] and run.get('head_branch') == 'main'
            and run.get('event') == 'workflow_dispatch' and run.get('path') == workflow.get('path')
            == '.github/workflows/release-foundation-image.yml'
            and run.get('workflow_id') == workflow.get('id') and claims.positive(workflow.get('id'))
            and workflow.get('state') == 'active'
            and run.get('status') in {'queued', 'in_progress', 'waiting', 'pending', 'requested'}
            and run.get('conclusion') is None
            and all(run.get(key, {}).get('id') == ACTOR_ID for key in ('actor', 'triggering_actor'))
            and run.get('actor', {}).get('login') == ACTOR,
            'Acknowledged target differs from its exact new App-dispatched native invocation')
    require(api.request('/commits/main').get('sha') == subject['source_revision']
            and api.request('/branches/main').get('protected') is True,
            'Acknowledged publisher source advanced or lost its protected main custody')
    return {**{key: subject[key] for key in ('repository', 'repository_id', 'owner_id', 'source_revision')},
            'workflow': workflow['path'], 'run_id': run_id, 'attempt': 1}


def timestamp(value):
    require(isinstance(value, str), 'Publisher actual native lifecycle timestamp required')
    value = datetime.fromisoformat(value.replace('Z', '+00:00'))
    require(value.tzinfo is not None, 'Publisher lifecycle must retain its timezone')
    return value


def observe(frame, subject, *, contract, run_id, attempt, purpose):
    """Only the known strict downstream owner may await native scheduling.

    Candidate-only owners must be positively skipped in the promotion event.
    This does not replace independent candidate origin verification or admit a
    missing dependency as success. All physical observations remain current.
    """
    require(purpose in {'copy', 'release-receipt'} and claims.positive(run_id)
            and claims.positive(attempt), 'Exact publisher stage, run and attempt required')
    require(isinstance(frame, dict) and all(isinstance(frame.get(key), dict)
            for key in ('repository', 'run', 'attempt', 'jobs', 'checks')), 'Complete current target frame required')
    owned = contract.profile(subject['repository'], subject['repository_id'], subject['owner_id'])
    repo = frame['repository']; run = frame['run']; native_attempt = frame['attempt']
    require(repo.get('full_name') == subject['repository'] and type(repo.get('id')) is int
            and repo['id'] == subject['repository_id'] and type(repo.get('owner', {}).get('id')) is int
            and repo['owner']['id'] == subject['owner_id'] and repo.get('default_branch') == 'main'
            and repo.get('private') is False and repo.get('archived') is False and repo.get('disabled') is False,
            'Publisher actual numeric ownership or active public source differs')
    require(type(run.get('id')) is int and run['id'] == run_id
            and type(run.get('run_attempt')) is int and run['run_attempt'] == attempt
            and run.get('repository', {}).get('id') == subject['repository_id']
            and run.get('head_sha') == subject['source_revision'] and run.get('head_branch') == 'main'
            and run.get('event') == 'workflow_dispatch' and run.get('path') == owned['workflow']
            and claims.positive(run.get('workflow_id')) and claims.positive(run.get('check_suite_id'))
            and run.get('status') == 'in_progress' and run.get('conclusion') is None
            and all(run.get(key, {}).get('id') == ACTOR_ID for key in ('actor', 'triggering_actor'))
            and run.get('actor', {}).get('login') == ACTOR
            and all(native_attempt.get(key) == run.get(key) for key in
                    ('id', 'run_attempt', 'head_sha', 'workflow_id', 'check_suite_id', 'event', 'path', 'status', 'conclusion')),
            'Current publisher source, App dispatch, workflow or highest native attempt differs')
    jobs = frame['jobs']; checks = frame['checks']; rows = jobs.get('jobs')
    require(isinstance(rows, list) and type(jobs.get('total_count')) is int and jobs['total_count'] == len(rows)
            and all(isinstance(row, dict) and claims.positive(row.get('id')) for row in rows)
            and len({row['id'] for row in rows}) == len(rows)
            and len({row.get('name') for row in rows}) == len(rows)
            and {row.get('name') for row in rows} in (
                set(JOBS), set(JOBS[:-1]) if purpose == 'copy' else set(JOBS)),
            'Publisher physical job population differs; only unscheduled strict downstream receipt may be absent')
    values = checks.get('check_runs')
    require(isinstance(values, list) and type(checks.get('total_count')) is int
            and checks['total_count'] == len(values)
            and all(isinstance(row, dict) and claims.positive(row.get('id')) for row in values)
            and len({row['id'] for row in values}) == len(values), 'Complete publisher check population unavailable')
    prefix = 'https://api.github.com/repos/' + subject['repository'] + '/check-runs/'
    by_url = {}
    for row in values:
        url = row.get('url')
        require(isinstance(url, str) and re.fullmatch(re.escape(prefix) + r'[1-9][0-9]*', url)
                and int(url[len(prefix):]) == row['id'] and url not in by_url
                and row.get('head_sha') == subject['source_revision']
                and row.get('check_suite', {}).get('id') == run['check_suite_id']
                and row.get('name') in JOBS
                and row.get('app', {}).get('id') == 15368 and row.get('app', {}).get('slug') == 'github-actions',
                'Publisher independent check numeric URL, App, suite or head differs')
        by_url[url] = row
    for row in rows:
        name = row['name']
        require(type(row.get('run_id')) is int and row['run_id'] == run_id
                and type(row.get('run_attempt')) is int and row['run_attempt'] == attempt
                and row.get('head_sha') == subject['source_revision'], 'Publisher physical owner differs from current attempt')
        downstream = purpose == 'copy' and name == JOBS[-1]
        if downstream:
            require(row.get('status') == 'queued' and row.get('conclusion') is None
                    and row.get('started_at') is None and row.get('completed_at') is None,
                    'Release receipt cannot start or have effects before promotion completes')
            if row.get('check_run_url') is None:
                require(not any(value.get('name') == name for value in values),
                        'Queued receipt check must be correlated when independently present')
                continue
        check = by_url.get(row.get('check_run_url'))
        require(isinstance(check, dict) and check.get('name') == name
                and check.get('status') == row.get('status') and check.get('conclusion') == row.get('conclusion'),
                'Publisher exact physical job/check lifecycle differs')
        if downstream:
            continue
        if name in JOBS[1:5]:
            require(row.get('status') == 'completed' and row.get('conclusion') == 'skipped',
                    'Candidate-only publisher owner must be positively skipped, never omitted or executed')
        elif name == JOBS[0] or purpose == 'release-receipt' and name == JOBS[5]:
            require(row.get('status') == 'completed' and row.get('conclusion') == 'success',
                    'Publisher causal prerequisite has not successfully completed')
            require(timestamp(row.get('created_at')) <= timestamp(row.get('started_at'))
                    <= timestamp(row.get('completed_at'))
                    and timestamp(native_attempt.get('run_started_at')) <= timestamp(row.get('started_at')),
                    'Successful publisher owner was projected from an earlier native attempt')
        else:
            require(row.get('status') == 'in_progress' and row.get('conclusion') is None
                    and row.get('started_at') is not None and row.get('completed_at') is None,
                    'Claim use requires its unique actual current publisher stage')
            require(timestamp(row.get('created_at')) <= timestamp(row.get('started_at'))
                    and timestamp(native_attempt.get('run_started_at')) <= timestamp(row.get('started_at')),
                    'Active publisher owner was projected from an earlier native attempt')
    return claims.publisher({'repository': subject['repository'], 'repository_id': subject['repository_id'],
        'owner_id': subject['owner_id'], 'workflow': owned['workflow'], 'source_revision': subject['source_revision'],
        'run_id': run_id, 'attempt': attempt}, subject, contract)
