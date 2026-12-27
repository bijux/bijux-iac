"""Scope Actions producers to accepted workflow declarations and immutable blobs."""
from __future__ import annotations

import re

from scripts.github.workflow_producers import WORKFLOW_PATH, positive_id
from scripts.inventory.authority import GITHUB_IDENTITIES


def accepted_workflow_scope(entry, directory, *, existing_events):
    allowlist, wrappers = entry.get('workflow_allowlist'), entry.get('workflow_wrappers')
    if (not isinstance(allowlist, list) or not isinstance(wrappers, dict)
            or not all(isinstance(name, str) and re.fullmatch(r'[a-z0-9][a-z0-9-]*', name)
                       for name in [*allowlist, *wrappers])
            or len(set(allowlist)) != len(allowlist)
            or not all(isinstance(value, dict) for value in wrappers.values())):
        raise ValueError('accepted workflow path declarations are unavailable')
    declared = {f'.github/workflows/{name}.yml' for name in {*allowlist, *wrappers, 'bijux-std', 'automerge-pr'}}
    if not isinstance(directory, list) or len(directory) >= 1000:
        raise ValueError('accepted workflow directory is incomplete or exceeds its bound')
    paths, seen = {}, set()
    for row in directory:
        if (not isinstance(row, dict) or not isinstance(row.get('path'), str)
                or not re.fullmatch(r'\.github/workflows/[^/]+', row['path'])
                or row.get('type') not in {'file', 'dir', 'symlink', 'submodule'}
                or not isinstance(row.get('sha'), str) or not re.fullmatch(r'[0-9a-f]{40}', row['sha'])
                or row['path'] in seen):
            raise ValueError('malformed accepted workflow directory identity')
        seen.add(row['path'])
        if row['type'] == 'file' and WORKFLOW_PATH.fullmatch(row['path']) and (existing_events or row['path'] in declared):
            paths[row['path']] = row['sha']
    selectors = {}
    declarations = entry.get('additional_required_status_checks', [])
    if not isinstance(declarations, list):
        raise ValueError('malformed accepted required workflow selectors')
    for declaration in declarations:
        if (not isinstance(declaration, dict)
                or not all(isinstance(declaration.get(key), str) and declaration[key] for key in ('context', 'workflow'))
                or declaration['context'] in selectors):
            raise ValueError('malformed accepted required workflow selector')
        selectors[declaration['context']] = declaration['workflow']
    return {'paths': paths, 'selectors': selectors}


def require_accepted_producer_source(repository, check, scope, accepted_pr, *, main_source):
    producer = check.get('producer')
    if (not isinstance(producer, dict)
            or not all(positive_id(producer.get(key)) for key in ('workflow_id', 'run_id', 'run_attempt', 'job_id', 'repository_id'))
            or producer['repository_id'] != GITHUB_IDENTITIES[repository]
            or not isinstance(producer.get('workflow_path'), str)
            or producer['workflow_path'] not in scope['paths']
            or producer.get('workflow_blob_sha') != scope['paths'][producer['workflow_path']]
            or not isinstance(producer.get('workflow_name'), str) or not producer['workflow_name']):
        raise ValueError('accepted workflow source identity is unavailable')
    expected_workflow = scope['selectors'].get(check['name'])
    if expected_workflow is not None and producer['workflow_name'] != expected_workflow:
        raise ValueError('check does not match its declared required workflow')
    if main_source:
        if producer.get('head_branch') != 'main' or producer.get('event') not in {'push', 'schedule', 'workflow_dispatch'}:
            raise ValueError('existing-event evidence must belong to the exact current main branch')
    elif (producer.get('event') != 'pull_request'
          or not positive_id(accepted_pr.get('number'))
          or not isinstance(accepted_pr['head'].get('repo'), dict)
          or not positive_id(accepted_pr['head']['repo'].get('id'))
          or accepted_pr['head']['repo']['id'] != GITHUB_IDENTITIES[repository]
          or accepted_pr['head']['repo'].get('full_name') != 'bijux/' + repository
          or not isinstance(producer.get('pull_requests'), list)
          or not all(positive_id(number) for number in producer['pull_requests'])
          or not isinstance(accepted_pr['head'].get('ref'), str) or not accepted_pr['head']['ref']
          or producer.get('head_branch') != accepted_pr['head']['ref']
          or producer.get('pull_requests') != [accepted_pr['number']]):
        raise ValueError('pull request evidence must identify its exact accepted event and source branch')
    if not main_source:
        sources = producer.get('pull_request_sources')
        expected = {'number': accepted_pr['number'], **{
            side: {'sha': accepted_pr[side]['sha'], 'ref': accepted_pr[side]['ref'],
                   'repo': {'id': accepted_pr[side]['repo']['id']}}
            for side in ('head', 'base')}}
        if not isinstance(sources, list) or len(sources) != 1:
            raise ValueError('recorded pull request source is unavailable')
        source = sources[0]
        if (not isinstance(source, dict) or not positive_id(source.get('number'))
                or source['number'] != expected['number']):
            raise ValueError('recorded pull request association is unavailable')
        for side in ('head', 'base'):
            observed = source.get(side)
            if (not isinstance(observed, dict) or not isinstance(observed.get('repo'), dict)
                    or not positive_id(observed['repo'].get('id'))
                    or any(observed.get(key) != expected[side][key] for key in ('sha', 'ref'))
                    or observed['repo']['id'] != expected[side]['repo']['id']):
                raise ValueError('recorded pull request source differs from the accepted merge')
