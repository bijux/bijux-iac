"""Freeze and restore complete admission images after independent operator admission."""
import copy
import hashlib
import json

TARGETS = {'bijux/bijux-std': 1212849789, 'bijux/bijux-iac': 1223469411,
           'bijux/bijux-std-qualification': 1513781568,
           'bijux/bijux-iac-qualification': 1513781654}


def require(value, message):
    if not value:
        raise ValueError(message)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def equivalent(actual, expected):
    return isinstance(actual, dict) and set(actual) == set(expected) and canonical(
        {key: value for key, value in actual.items() if key != 'updated_at'}) == canonical(
        {key: value for key, value in expected.items() if key != 'updated_at'})


def image(value, repository):
    require(isinstance(value, dict) and type(value.get('id')) is int and value['id'] > 0
            and value.get('source') == repository and value.get('source_type') == 'Repository'
            and value.get('target') == 'branch' and value.get('enforcement') == 'active'
            and value.get('conditions') == {'ref_name': {'include': ['~DEFAULT_BRANCH'], 'exclude': []}}
            and isinstance(value.get('rules'), list) and isinstance(value.get('bypass_actors'), list),
            'Complete active default-branch repository image required')
    canonical(value)


def plan(repository, repository_id, before, history, *, restore=None):
    require(repository in TARGETS and type(repository_id) is int and TARGETS[repository] == repository_id,
            'Unadmitted transition repository')
    image(before, repository)
    image(history, repository)
    require(history['id'] != before['id'] and history['bypass_actors'] == []
            and history['rules'] == [{'type': 'deletion'}, {'type': 'non_fast_forward'}],
            'Separate immutable history custody required')
    if restore is None:
        require(len(before['rules']) == 3 and {row.get('type') for row in before['rules']} ==
                {'pull_request', 'required_status_checks', 'update'}, 'Only retained legacy admission may freeze')
        body = {'bypass_actors': [], 'rules': [{'type': 'update'}]}
        operation = 'freeze-admission'
    else:
        image(restore, repository)
        require(restore['id'] == before['id'] and before['bypass_actors'] == []
                and before['rules'] == [{'type': 'update'}], 'Recovery requires the surviving frozen identity')
        body = {key: copy.deepcopy(restore[key]) for key in ('bypass_actors', 'rules')}
        operation = 'restore-admission'
    after = copy.deepcopy(before)
    after.update(copy.deepcopy(body))
    if restore is not None:
        require(equivalent(after, restore), 'Recovery would change an unowned retained field')
    result = dict(provider='github', operation=operation, repository=repository, repository_id=repository_id,
                  before=copy.deepcopy(before), history=copy.deepcopy(history), after=after, body=body)
    result['sha256'] = hashlib.sha256(canonical(result)).hexdigest()
    return result


def execute(proposal, *, read, put, admit, claim, retain):
    """No credential acquisition, implicit approval, uncertain replay or history mutation."""
    value = copy.deepcopy(proposal)
    digest = value.pop('sha256')
    require(digest == hashlib.sha256(canonical(value)).hexdigest(), 'Transition descriptor bytes changed')
    regenerated = plan(value['repository'], value['repository_id'], value['before'], value['history'],
                       restore=value['after'] if value['operation'] == 'restore-admission' else None)
    require(canonical(regenerated) == canonical(proposal), 'Transition descriptor does not match its narrow operation')
    prefix = 'repos/' + value['repository']
    endpoint = prefix + '/rulesets/' + str(value['before']['id'])
    guard = prefix + '/rulesets/' + str(value['history']['id'])

    def unchanged():
        metadata = read(prefix)
        require(metadata.get('id') == value['repository_id'] and metadata.get('full_name') == value['repository']
                and metadata.get('default_branch') == 'main', 'Repository identity changed')
        require(canonical(read(guard)) == canonical(value['history']), 'Independent history guard changed')
        require(canonical(read(endpoint)) == canonical(value['before']), 'Admission before-image changed')

    unchanged()
    require(admit(copy.deepcopy(proposal)) is True, 'Independent operator admission unavailable')
    unchanged()
    # The trusted durable store must create this descriptor intent exclusively,
    # rejecting every prior intent, observed or unknown disposition across callers.
    require(claim(copy.deepcopy(proposal)) is True, 'Descriptor intent was already claimed or is unavailable')
    retain({'state': 'intent', 'descriptor': copy.deepcopy(proposal)})
    try:
        put(endpoint, copy.deepcopy(value['body']))
        actual = read(endpoint)
        require(equivalent(actual, value['after']), 'Complete admission readback differs')
        require(canonical(read(guard)) == canonical(value['history']), 'History guard changed after operation')
    except BaseException:
        retain({'state': 'unknown', 'sha256': digest, 'retry_allowed': False})
        raise
    retain({'state': 'observed', 'sha256': digest, 'after': copy.deepcopy(actual)})
    return actual
