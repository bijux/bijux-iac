"""Bind isolated branch protocol effects to authenticated historical request custody."""
from __future__ import annotations
import copy

from scripts.governance.transition import requests
from scripts.governance.transition.github.admission import require
from scripts.governance.transition.isolated import contracts, policy, protocol
from scripts.governance.transition.recovery_custody import read_history


def facts(repository, completed, prior=None):
    contracts.identity(repository)
    value = copy.deepcopy(prior) if prior is not None else {
        'legacy_before_freeze': None, 'native_after_retirement': None, 'retired_legacy_id': None}
    require(set(value) == {'legacy_before_freeze', 'native_after_retirement', 'retired_legacy_id'},
            'Exact historical rehearsal facts required')
    for row in completed:
        descriptor = row['descriptor']; operation = descriptor['operation']
        require(descriptor['repository'] == repository and operation in protocol.OPERATIONS,
                'Historical operation belongs to another rehearsal')
        contracts.validate(row['after'], repository)
        if operation == 'freeze-rehearsal-legacy':
            value['legacy_before_freeze'] = copy.deepcopy(descriptor['before'])
        elif operation == 'retire-rehearsal-legacy':
            value['native_after_retirement'] = copy.deepcopy(row['after'])
            value['retired_legacy_id'] = descriptor['target']['id']
    if value['legacy_before_freeze'] is not None:
        original = contracts.validate(value['legacy_before_freeze'], repository)
        policy.image(policy.selected(original, 'legacy', required=True), repository, 'legacy')
    if value['native_after_retirement'] is not None:
        original = contracts.validate(value['native_after_retirement'], repository)
        policy.image(policy.selected(original, 'native', required=True), repository, 'native')
        require(policy.selected(original, 'legacy') is None
            and type(value['retired_legacy_id']) is int and value['retired_legacy_id'] > 0
            and value['retired_legacy_id'] not in {row['id'] for row in original['rulesets']},
            'Historical native custody must positively retain retired legacy identity')
    return value


def retained(operator_root, request_sha256, repository, *, operator):
    old, decision, completed = read_history(operator_root, request_sha256, repository, operator=operator)
    require(old['scope'] == 'isolated-rehearsal', 'Historical foundation custody cannot authorize a fixture')
    value = facts(repository, completed)
    require(value['legacy_before_freeze'] is not None or value['native_after_retirement'] is not None,
            'No positively observed rehearsal recovery custody exists')
    result = {'schema': 1, 'repository': repository, 'source_request_sha256': request_sha256,
        'facts': value, 'completed_operations_sha256': requests.digest(completed),
        'prior_decision': decision, 'claim': 'historical isolated custody; no renewed consent',
        'application_ready': False, 'writer_grants': False}
    return {**result, 'sha256': requests.digest(result)}


def proposal(request, current, operation, completed):
    repository = request['repository']['name']; contracts.identity(repository)
    require(request['scope'] == 'isolated-rehearsal' and request['repository'] == contracts.identity(repository),
            'Rehearsal cannot change its exact approved branch or numeric namespace')
    historical = request['before'].get('retained_custody')
    if historical is not None:
        require(historical.get('repository') == repository and historical.get('application_ready') is False
            and historical.get('writer_grants') is False, 'Exact authenticated historical rehearsal custody required')
    observed = facts(repository, completed, historical['facts'] if historical is not None else None)
    original = observed['legacy_before_freeze'] if operation == 'restore-rehearsal-legacy' else (
        observed['native_after_retirement'] if operation == 'freeze-rehearsal-native' else None)
    return protocol.plan(repository, current['isolated'], operation, retained=original,
        retired_legacy_id=observed['retired_legacy_id'] if operation == 'freeze-rehearsal-native' else None)
