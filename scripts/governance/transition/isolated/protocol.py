"""Seal individual branch-only rehearsal mutations behind trusted external custody."""
from __future__ import annotations
import copy

from scripts.governance.transition.github.admission import canonical, equivalent, require
from scripts.governance.transition.isolated import contracts, policy
from scripts.governance.transition.requests import digest

OPERATIONS = {'install-rehearsal-history', 'install-rehearsal-legacy', 'freeze-rehearsal-legacy',
              'restore-rehearsal-legacy', 'install-rehearsal-native', 'remove-rehearsal-native',
              'retire-rehearsal-legacy', 'freeze-rehearsal-native'}


def plan(repository, before, operation, *, retained=None, retired_legacy_id=None):
    """Produce source-owned descriptors, never an operator decision or production grant."""
    identity = contracts.identity(repository); contracts.validate(before, repository); policy.effective(before)
    require(isinstance(operation, str) and operation in OPERATIONS, 'Unadmitted isolated operation')
    require(retained is None or operation in {'restore-rehearsal-legacy', 'freeze-rehearsal-native'},
            'Retained custody is not an implicit operation override')
    require(retired_legacy_id is None or operation == 'freeze-rehearsal-native',
            'Retired fixture identity belongs only to retained native freeze')
    history = policy.selected(before, 'history'); legacy = policy.selected(before, 'legacy')
    native = policy.selected(before, 'native'); target = None; kind = None; after = None
    method = 'POST'; endpoint = 'repos/' + repository + '/rulesets'
    if operation == 'install-rehearsal-history':
        require(history is None and legacy is None and native is None, 'History must be installed before fixture admission')
        kind = 'history'; body = policy.body(kind)
    else:
        policy.image(history, repository, 'history')
        if operation == 'install-rehearsal-legacy':
            require(legacy is None and native is None, 'Legacy fixture creation cannot be repeated')
            kind = 'legacy'; body = policy.body(kind)
        elif operation == 'freeze-rehearsal-legacy':
            require(native is None, 'Legacy freeze cannot replace a native owner')
            policy.image(legacy, repository, 'legacy'); target = legacy; kind = 'legacy'
            body = {'rules': [{'type': 'update'}], 'bypass_actors': []}; method = 'PUT'
        elif operation == 'restore-rehearsal-legacy':
            require(native is None and retained is not None, 'Remove prospective policy before legacy recovery')
            contracts.validate(retained, repository); policy.effective(retained)
            original = policy.selected(retained, 'legacy', required=True)
            policy.image(original, repository, 'legacy'); policy.image(legacy, repository, 'legacy', frozen=True)
            require(legacy['id'] == original['id'] and before['main_sha'] == retained['main_sha']
                    and before['branch_sha'] == retained['branch_sha']
                    and history == policy.selected(retained, 'history'),
                    'Recovery cannot resume a legacy writer over changed or GitHub-only history')
            target = legacy; kind = 'legacy'; method = 'PUT'
            body = {key: copy.deepcopy(original[key]) for key in ('rules', 'bypass_actors')}
        elif operation == 'install-rehearsal-native':
            policy.image(legacy, repository, 'legacy', frozen=True)
            require(native is None, 'Prospective native fixture creation cannot be repeated')
            kind = 'native'; body = policy.body(kind)
        elif operation == 'remove-rehearsal-native':
            policy.image(legacy, repository, 'legacy', frozen=True); policy.image(native, repository, 'native')
            target = native; kind = 'native'; body = {}; method = 'DELETE'
        elif operation == 'retire-rehearsal-legacy':
            policy.image(legacy, repository, 'legacy', frozen=True); policy.image(native, repository, 'native')
            target = legacy; kind = 'legacy'; body = {}; method = 'DELETE'
        else:
            require(legacy is None and retained is not None, 'Native freeze must retain post-retirement custody')
            policy.image(native, repository, 'native'); contracts.validate(retained, repository); policy.effective(retained)
            previous = policy.selected(retained, 'native', required=True)
            policy.image(previous, repository, 'native')
            require(type(retired_legacy_id) is int and retired_legacy_id > 0
                    and retired_legacy_id not in {row['id'] for row in before['rulesets']}
                    and retired_legacy_id not in {row['id'] for row in retained['rulesets']}
                    and policy.selected(retained, 'legacy') is None
                    and native == previous and history == policy.selected(retained, 'history')
                    and before['main_sha'] == retained['main_sha'],
                    'Native freeze cannot recreate retired legacy admission or replace retained identity')
            target = native; kind = 'native'; method = 'PUT'
            body = {'rules': [{'type': 'update'}], 'bypass_actors': []}
    if target is not None:
        endpoint += '/' + str(target['id'])
        if method == 'PUT': after = {**copy.deepcopy(target), **copy.deepcopy(body)}
    value = {'provider': 'github', 'scope': 'isolated-rehearsal', 'operation': operation,
             'repository': repository, 'repository_id': identity['id'], 'ref': contracts.REF,
             'source_revision': before['branch_sha'], 'main_revision': before['main_sha'],
             'before': copy.deepcopy(before), 'retained': copy.deepcopy(retained),
             'retired_legacy_id': retired_legacy_id, 'kind': kind,
             'target': copy.deepcopy(target), 'after': after, 'method': method, 'endpoint': endpoint,
             'body': copy.deepcopy(body), 'production_authority': False, 'native_writer_resume': False}
    return {**value, 'sha256': digest(value)}


def execute(proposal, *, read, write, observe_current, admit, claim, retain):
    """The caller owns authentic decisions, persistent intent, source custody and locking."""
    require(all(callable(value) for value in (read, write, observe_current, admit, claim, retain)),
            'Trusted observation and durable external custody callbacks required')
    value = copy.deepcopy(proposal); claimed = value.pop('sha256', None)
    require(claimed == digest(value) and plan(value['repository'], value['before'], value['operation'],
            retained=value['retained'], retired_legacy_id=value['retired_legacy_id']) == proposal,
            'Isolated descriptor differs from the exact source-owned operation')

    def unchanged():
        actual = observe_current(value['repository']); contracts.validate(actual, value['repository'])
        require(canonical(actual) == canonical(value['before']),
                'Rehearsal source, main, rules or workflow/settings changed before mutation')

    unchanged(); require(admit(copy.deepcopy(proposal)) is True, 'Independent exact-request admission unavailable')
    unchanged(); require(claim(copy.deepcopy(proposal)) is True, 'Exclusive durable fixture intent unavailable')
    retain({'state': 'intent', 'descriptor': copy.deepcopy(proposal)})
    try:
        response = write(value['method'], value['endpoint'], copy.deepcopy(value['body']))
        expected = copy.deepcopy(value['before']); resource = None
        if value['method'] == 'POST':
            require(isinstance(response, dict) and type(response.get('id')) is int and response['id'] > 0
                    and response['id'] not in {row['id'] for row in expected['rulesets']},
                    'Created fixture identity is uncertain; creation must never be replayed')
            resource = read(value['endpoint'] + '/' + str(response['id']))
            policy.image(resource, value['repository'], value['kind'])
            expected['rulesets'].append(copy.deepcopy(resource))
        elif value['method'] == 'PUT':
            resource = read(value['endpoint'])
            require(equivalent(resource, value['after']), 'Exact retained fixture update readback differs')
            expected['rulesets'] = [copy.deepcopy(resource) if row['id'] == resource['id'] else row
                                    for row in expected['rulesets']]
        else:
            expected['rulesets'] = [row for row in expected['rulesets'] if row['id'] != value['target']['id']]
            resource = {'removed_id': value['target']['id']}
        expected['rulesets'] = contracts.catalogue(expected['rulesets'])
        after = observe_current(value['repository']); contracts.validate(after, value['repository']); policy.effective(after)
        expected['effective_rules'] = copy.deepcopy(after['effective_rules'])
        require(canonical(after) == canonical(expected),
                'Rehearsal changed main, another rule, settings, workflows or protected history')
    except BaseException:
        retain({'state': 'unknown', 'sha256': claimed, 'retry_allowed': False}); raise
    retain({'state': 'observed', 'sha256': claimed, 'after': copy.deepcopy(after)})
    return {'scope': 'isolated-rehearsal', 'operation': value['operation'], 'resource': resource,
            'observation': after, 'production_authority': False, 'native_writer_resume': False}
