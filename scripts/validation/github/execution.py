"""Bind common and review producers to their actual native execution namespace."""
from __future__ import annotations

import copy
import hashlib
import json
import re

from scripts.standards.source import commit_id, require
from scripts.validation.github.contracts import SOURCE

PUBLIC_READ_AUTHENTICATION = 'native-job-token-public-read'
MODES = {
    'production-qualification-only': (SOURCE['repository'], SOURCE['repository_id']),
    'isolated-qualification-only': ('bijux/bijux-iac-qualification', 1513781654),
}


def same(actual, expected):
    return json.dumps(actual, sort_keys=True, allow_nan=False) == json.dumps(expected, sort_keys=True, allow_nan=False)


def profile(repository, repository_id, owner_id, *, mode):
    require(isinstance(mode, str) and mode in MODES and isinstance(repository, str)
            and type(repository_id) is int and type(owner_id) is int
            and (repository, repository_id) == MODES[mode] and owner_id == SOURCE['owner_id'],
            'Actual execution namespace does not match the explicit qualification mode')
    return {'mode': mode, 'repository': repository, 'repository_id': repository_id,
            'owner_id': owner_id, 'application_ready': False, 'writer_grants': False}


def positive(value):
    require(isinstance(value, str) and re.fullmatch(r'[1-9][0-9]{0,19}', value),
            'Actual positive native identity is required')
    return int(value)


def event_document(environment):
    from scripts.io.json import strict_json
    from scripts.standards.source import ordinary
    path = ordinary(environment.get('GITHUB_EVENT_PATH', ''))
    require(0 < path.stat().st_size <= 4 * 1024 * 1024, 'Native event payload exceeds its bound')
    value = strict_json(path.read_bytes())
    require(isinstance(value, dict), 'Native event payload must be an object')
    return value


def observe(environment, api, event, config):
    expected = config['execution']
    require(same(expected, profile(expected['repository'], expected['repository_id'],
                                  expected['owner_id'], mode=expected['mode'])),
            'Execution profile differs from its closed source contract')
    require(environment.get('GITHUB_ACTIONS') == 'true' and not environment.get('GITLAB_CI')
            and environment.get('GITHUB_REPOSITORY') == expected['repository']
            and positive(environment.get('GITHUB_REPOSITORY_ID', '')) == expected['repository_id']
            and positive(environment.get('GITHUB_REPOSITORY_OWNER_ID', '')) == expected['owner_id'],
            'Actual native execution cannot substitute a tested source namespace')
    require(getattr(api, 'repository', None) == expected['repository'],
            'Native reader belongs to another execution repository')
    event_name = environment.get('GITHUB_EVENT_NAME')
    require(event_name in config['events'] and isinstance(event, dict), 'Unadmitted producer event')
    metadata = event.get('repository', {})
    require(type(metadata.get('id')) is int and metadata['id'] == expected['repository_id']
            and metadata.get('full_name') == expected['repository']
            and metadata.get('owner', {}).get('id') == expected['owner_id'],
            'Native event repository ownership differs')
    run_id = positive(environment.get('GITHUB_RUN_ID', ''))
    attempt = positive(environment.get('GITHUB_RUN_ATTEMPT', ''))
    actor = positive(environment.get('GITHUB_ACTOR_ID', ''))
    context = commit_id(environment.get('GITHUB_SHA'))
    reference = environment.get('GITHUB_REF')
    require(environment.get('GITHUB_WORKFLOW_REF') ==
            expected['repository'] + '/' + config['root_path'] + '@' + str(reference),
            'Actual workflow source path or event ref differs')
    frame = api.snapshot(run_id)
    run = frame['run']; repository = frame['repository']
    require(repository.get('id') == expected['repository_id']
            and repository.get('full_name') == expected['repository']
            and repository.get('owner', {}).get('id') == expected['owner_id']
            and repository.get('default_branch') == 'main'
            and run.get('id') == run_id and run.get('run_attempt') == attempt
            and run.get('repository', {}).get('id') == expected['repository_id']
            and run.get('path') == config['root_path'] and run.get('event') == event_name
            and run.get('actor', {}).get('id') == event.get('sender', {}).get('id') == actor,
            'Current native run, highest attempt, source path or actor differs')
    relation = {'context_source_revision': context, 'native_head_sha': run.get('head_sha')}
    if event_name == 'workflow_dispatch':
        require(config['role'] == 'common' and reference == 'refs/heads/main'
                and run.get('head_branch') == 'main' and run.get('head_sha') == context
                and api.request('/commits/main').get('sha') == context and actor == SOURCE['owner_id'],
                'Manual common qualification requires actual current owner-run main')
        relation['relationship'] = 'current-main'
    else:
        original = event.get('pull_request', {})
        number = original.get('number', event.get('number'))
        require(type(number) is int and number > 0, 'Actual current pull request is required')
        pull = api.request('/pulls/' + str(number))
        require(pull.get('number') == number and pull.get('state') == 'open'
                and pull.get('base', {}).get('ref') == 'main'
                and pull.get('base', {}).get('repo', {}).get('id') == expected['repository_id']
                and pull.get('head', {}).get('repo', {}).get('id') == expected['repository_id']
                and pull.get('head', {}).get('sha') == original.get('head', {}).get('sha') == run.get('head_sha')
                and pull.get('base', {}).get('sha') == original.get('base', {}).get('sha'),
                'Current pull request source, head or base differs from the native event')
        base = commit_id(pull['base']['sha']); head = commit_id(pull['head']['sha'])
        if reference == 'refs/pull/' + str(number) + '/merge':
            merge = api.request('/git/commits/' + context)
            require(merge.get('sha') == context
                    and [row.get('sha') for row in merge.get('parents', [])] == [base, head],
                    'Actual tested context is not the current pull request synthetic merge')
            relationship = 'independently-read-test-merge'
        else:
            require(config['role'] == 'review' and event_name == 'pull_request_target'
                    and reference == 'refs/heads/main' and context == base
                    and api.request('/commits/main').get('sha') == context,
                    'Review target must use its actual current trusted main context')
            relationship = 'current-trusted-review-base'
        relation.update(pull_request=number, head=head, base=base, relationship=relationship)
    tested = config['tested_revision']
    if config['role'] == 'common':
        requested = commit_id(environment.get('TESTED_SOURCE_REVISION'))
        require(requested == (tested or context), 'Tested checkout differs from its explicit source contract')
        tested = {**SOURCE, 'revision': requested}
    else:
        require(tested is None and not environment.get('TESTED_SOURCE_REVISION'),
                'Review observation cannot execute or substitute a candidate checkout')
    return {'schema': 1, 'role': config['role'], 'scope': expected['mode'],
            'execution_repository': expected['repository'], 'execution_repository_id': expected['repository_id'],
            'owner_id': expected['owner_id'], 'run_id': run_id, 'attempt': attempt,
            'workflow_id': run['workflow_id'], 'check_suite_id': run['check_suite_id'],
            'event': event_name, 'root_path': config['root_path'], 'source': relation,
            'tested_source': copy.deepcopy(tested), 'standard': config['standard'],
            'public_read_authentication': config['public_read_authentication'],
            'application_ready': False, 'writer_grants': False}, frame


def authenticated(body, value, native, origin, config, observed):
    """Reconcile independently verified origin with the final physical family."""
    require(isinstance(value, dict) and isinstance(origin, dict)
            and isinstance(origin.get('closure'), dict) and isinstance(origin.get('signer'), dict)
            and isinstance(origin.get('execution'), dict) and isinstance(origin.get('context_source'), dict)
            and origin.get('status') == 'verified'
            and origin.get('closure', {}).get('status') == 'verified'
            and origin.get('subject_sha256') == hashlib.sha256(body).hexdigest(),
            'Fresh maintained origin and complete accepted source closure are required')
    require(type(value.get('schema_version')) is int and value['schema_version'] == 1
            and value.get('role') == 'infrastructure-' + config['role']
            and value.get('producer') == 'trusted-native-collector'
            and value.get('validation') == 'passed' and value.get('report_completion') == 'verified-success'
            and value.get('signer_completion') == 'pending' and value.get('origin_verification') == 'unavailable'
            and all(value.get(key) is False for key in ('application_ready', 'remote_writes',
                                                      'writer_grants', 'publication_authorization')),
            'Signed qualification lifecycle cannot grant authority')
    declared = value.get('native', {}); expected = config['execution']; run = native['run']
    require(declared.get('scope') == expected['mode']
            and declared.get('execution_repository') == expected['repository']
            and declared.get('execution_repository_id') == native['repository'].get('id') == expected['repository_id']
            and declared.get('owner_id') == expected['owner_id']
            and native['repository'].get('full_name') == expected['repository']
            and native['repository'].get('owner', {}).get('id') == expected['owner_id']
            and declared.get('standard') == config['standard'] and declared.get('root_path') == config['root_path']
            and declared.get('public_read_authentication') == config['public_read_authentication']
            and origin.get('repository_id') == expected['repository_id'] and origin.get('owner_id') == expected['owner_id'],
            'Authenticated execution cannot substitute production, isolated or tested identities')
    execution = origin.get('execution', {})
    require(execution.get('run_id') == declared.get('run_id') == run.get('id')
            and execution.get('attempt') == declared.get('attempt') == run.get('run_attempt')
            and execution.get('native_head_sha') == declared.get('source', {}).get('native_head_sha') == run.get('head_sha')
            and origin.get('context_source', {}).get('revision') == declared.get('source', {}).get('context_source_revision')
            and declared.get('workflow_id') == run.get('workflow_id')
            and declared.get('check_suite_id') == run.get('check_suite_id')
            and declared.get('event') == run.get('event') in config['events'] and run.get('path') == config['root_path'],
            'Authenticated source, run, attempt or workflow differs from current execution')
    if config['role'] == 'common':
        tested = declared.get('tested_source', {})
        requested = config['tested_revision'] or declared['source']['context_source_revision']
        require(same(tested, {**SOURCE, 'revision': requested})
                and {key: origin.get('tested_source', {}).get(key) for key in tested} == tested
                and origin.get('tested_source', {}).get('relationship') == 'accepted-executed-root-checkout-contract',
                'Authenticated tested checkout differs from the independently expected source')
    else:
        require(declared.get('tested_source') is None, 'Review cannot claim candidate execution')
    signer = next(row for row in observed if row['owner'] == config['signer'])
    retained = value.get('signer', {})
    require(retained.get('owner') == config['signer']
            and signer['job_id'] == retained.get('job_id') == origin.get('signer', {}).get('job_id')
            and signer['check_run_url'] == retained.get('check_run_url') == origin.get('signer', {}).get('check_run_url')
            and same(value.get('native_owners'), [row for row in observed if row['owner'] != config['signer']]),
            'Final signer or complete prerequisite population changed')
    return {'status': 'verified', 'scope': expected['mode'], 'native_owners': observed,
            'source': declared['source'], 'tested_source': declared['tested_source'],
            'origin': origin, 'report_sha256': hashlib.sha256(body).hexdigest(),
            'application_ready': False, 'remote_writes': False, 'writer_grants': False,
            'publication_authorization': False}
