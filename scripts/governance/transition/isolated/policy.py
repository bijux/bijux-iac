"""Own the exact non-main fixture rules without borrowing production admission."""
from __future__ import annotations
import copy

from scripts.governance.transition.github.admission import canonical, require
from scripts.governance.transition.isolated import contracts


def body(kind, *, frozen=False):
    require(kind in contracts.NAMES and type(frozen) is bool and not (kind == 'history' and frozen),
            'Explicit fixture policy kind is required')
    value = {'name': contracts.NAMES[kind], 'target': 'branch', 'enforcement': 'active',
             'conditions': copy.deepcopy(contracts.CONDITIONS), 'bypass_actors': []}
    if kind == 'history':
        value['rules'] = [{'type': 'deletion'}, {'type': 'non_fast_forward'}]
    elif frozen:
        value['rules'] = [{'type': 'update'}]
    else:
        context = contracts.LEGACY if kind == 'legacy' else contracts.NATIVE
        value['rules'] = [{'type': 'pull_request', 'parameters': {
            'dismiss_stale_reviews_on_push': True, 'require_code_owner_review': False,
            'require_last_push_approval': False, 'required_approving_review_count': 0,
            'required_review_thread_resolution': True, 'allowed_merge_methods': ['merge']}},
            {'type': 'required_status_checks', 'parameters': {
                'required_status_checks': [{'context': name, 'integration_id': 15368}
                                           for name in (contracts.ADMISSION, context)],
                'strict_required_status_checks_policy': True, 'do_not_enforce_on_create': False}}]
        if kind == 'legacy':
            value['rules'].insert(0, {'type': 'update'})
            value['bypass_actors'] = [{'actor_type': 'User', 'actor_id': contracts.OWNER, 'bypass_mode': 'always'}]
    return value


def image(value, repository, kind, *, frozen=False):
    contracts.image(value, repository, kind)
    require(all(canonical(value.get(key)) == canonical(wanted)
                for key, wanted in body(kind, frozen=frozen).items()),
            'Fixture policy differs from its closed isolated rule contract')
    return value


def selected(snapshot, kind, *, required=False):
    rows = [row for row in snapshot['rulesets'] if row.get('name') == contracts.NAMES[kind]]
    require(len(rows) <= 1 and (bool(rows) or not required), 'Owned fixture policy is missing or ambiguous')
    return rows[0] if rows else None


def effective(snapshot):
    """Reject other applicable rules instead of attributing their effects to this fixture."""
    repository = snapshot['repository']['name']; owned = []
    for kind in contracts.NAMES:
        value = selected(snapshot, kind)
        if value is not None:
            frozen = value.get('rules') == [{'type': 'update'}] and kind != 'history'
            image(value, repository, kind, frozen=frozen)
            for rule in value['rules']:
                owned.append({'ruleset_id': value['id'], 'ruleset_source': repository,
                              'ruleset_source_type': 'Repository', **copy.deepcopy(rule)})
    actual = []
    for row in snapshot['effective_rules']:
        require(type(row.get('ruleset_id')) is int and row['ruleset_id'] > 0
                and row.get('ruleset_source') == repository and row.get('ruleset_source_type') == 'Repository'
                and isinstance(row.get('type'), str), 'Effective fixture rule source identity differs')
        actual.append({key: copy.deepcopy(row[key]) for key in
                       ('ruleset_id', 'ruleset_source', 'ruleset_source_type', 'type', 'parameters') if key in row})
    require(sorted(actual, key=canonical) == sorted(owned, key=canonical),
            'Actual exact-branch effect differs or includes unowned applicable rules')
