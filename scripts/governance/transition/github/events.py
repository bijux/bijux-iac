"""Admit only owner-triggered review events behind the retained writer fences."""
from __future__ import annotations
import copy

from scripts.governance.transition.github.admission import TARGETS, canonical, require
from scripts.governance.transition.github.native_policy import contract
from scripts.governance.transition.requests import digest, revision

NAME = 'read-only foundation review events'
OPERATIONS = {'install-validation-event-policy', 'remove-validation-event-policy'}


def catalogue(rows, repository):
    require(isinstance(rows, list) and len(rows) <= 1000 and all(isinstance(row, dict)
        and type(row.get('id')) is int and row['id'] > 0 and row.get('source') == repository
        and row.get('source_type') == 'Repository' and row.get('target') == 'actions' for row in rows)
        and len({row['id'] for row in rows}) == len(rows),
        'Complete source-owned Actions policy population required')
    return sorted(copy.deepcopy(rows), key=lambda row: row['id'])


def observe(census, repository):
    prefix = 'repos/' + repository + '/actions/policies'
    summaries = census.pages('github', prefix + '?includes_parents=true', member='policies')
    rows = []
    for summary in catalogue(summaries, repository):
        value = census.read('github', prefix + '/' + str(summary['id']))
        require(isinstance(value, dict) and all(value.get(key) == summary[key] for key in
            ('id', 'source', 'source_type', 'target', 'name', 'enforcement') if key in summary),
            'Actions policy detail differs from its independent census')
        rows.append(value)
    return catalogue(rows, repository)


def body(repository):
    declaration = contract(repository)
    reviews = [row for row in declaration['declaration']['workflows'].values()
               if set(row['events']) == {'pull_request_target', 'pull_request_review'}]
    require(len(reviews) == 1, 'Exactly one accepted current-review root is required')
    return {'name': NAME, 'enforcement': 'active',
        'conditions': {'workflow_path': {'include': [reviews[0]['path']], 'exclude': []}},
        'rules': [{'type': 'restrict_actions_actors',
                   'parameters': {'allowed_actors': [{'id': 222414480, 'type': 'User'}]}},
                  {'type': 'restrict_action_events',
                   'parameters': {'allowed_events': ['pull_request_target', 'pull_request_review']}}]}


def image(value, repository, expected):
    catalogue([value], repository)
    require(all(canonical(value.get(key)) == canonical(wanted) for key, wanted in expected.items()),
            'Retained review event policy changed its exact owner, events or root scope')


def plan(repository, repository_id, source_revision, rows, *, remove=None):
    require(repository in TARGETS and repository in {'bijux/bijux-std', 'bijux/bijux-iac'}
        and type(repository_id) is int and TARGETS[repository] == repository_id,
        'Review event qualification is restricted to the two foundations')
    revision(source_revision); before = catalogue(rows, repository); expected = body(repository)
    existing = [row for row in before if row.get('name') == NAME]
    if remove is None:
        require(not existing, 'Review event policy already exists; creation must never be replayed')
        operation, method, suffix = 'install-validation-event-policy', 'POST', ''
    else:
        require(existing == [remove], 'Exact retained review event policy identity required')
        image(remove, repository, expected)
        operation, method, suffix = 'remove-validation-event-policy', 'DELETE', '/' + str(remove['id'])
    value = {'provider': 'github', 'operation': operation, 'repository': repository,
        'repository_id': repository_id, 'source_revision': source_revision,
        'catalogue': before, 'removed': copy.deepcopy(remove), 'expected': expected,
        'method': method, 'endpoint': 'repos/' + repository + '/actions/policies' + suffix,
        'body': expected if remove is None else {}}
    return {**value, 'sha256': digest(value)}


def execute(proposal, *, read, write, observe_current, admit, claim, retain):
    value = copy.deepcopy(proposal); claimed = value.pop('sha256', None)
    require(claimed == digest(value) and plan(value['repository'], value['repository_id'],
        value['source_revision'], value['catalogue'], remove=value['removed']) == proposal,
        'Review event policy descriptor differs from the accepted owning source')
    prefix = 'repos/' + value['repository']
    def boundary():
        require(read(prefix + '/actions/permissions').get('enabled') is False
            and read(prefix + '/git/ref/heads/main').get('object', {}).get('sha') == value['source_revision'],
            'Review event policy requires execution disabled at the unchanged accepted source')
    def unchanged():
        boundary()
        require(catalogue(observe_current(value['repository']), value['repository']) == value['catalogue'],
                'Complete Actions policy population changed before operation')
    unchanged(); require(admit(copy.deepcopy(proposal)) is True, 'Independent operator decision unavailable')
    unchanged(); require(claim(copy.deepcopy(proposal)) is True, 'Exclusive review event policy intent unavailable')
    retain({'state': 'intent', 'descriptor': copy.deepcopy(proposal)})
    try:
        response = write(value['method'], value['endpoint'], copy.deepcopy(value['body']))
        if value['removed'] is None:
            require(isinstance(response, dict) and type(response.get('id')) is int
                and response['id'] > 0 and response['id'] not in {row['id'] for row in value['catalogue']},
                'New event policy identity is uncertain; creation must not be replayed')
            after = read(value['endpoint'] + '/' + str(response['id'])); image(after, value['repository'], value['expected'])
            expected = catalogue([*value['catalogue'], after], value['repository'])
        else:
            after = {'removed_id': value['removed']['id']}
            expected = [row for row in value['catalogue'] if row['id'] != value['removed']['id']]
        require(catalogue(observe_current(value['repository']), value['repository']) == expected,
                'Complete event policy readback changed unrelated policy custody')
        boundary()
    except BaseException:
        retain({'state': 'unknown', 'sha256': claimed, 'retry_allowed': False}); raise
    retain({'state': 'observed', 'sha256': claimed, 'after': copy.deepcopy(after)})
    return after
