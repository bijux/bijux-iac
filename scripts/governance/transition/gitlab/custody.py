"""Preserve existing GitLab custody identities during reviewed freeze and recovery."""
import copy
import hashlib
import json

PROJECTS = {
    88948041: dict(path='bijux-oss/bijux-std', repository='bijux/bijux-std', kind='canonical',
                   branch=350950093, push=411531848, merge=382751821),
    88949531: dict(path='bijux/bijux-std', repository='bijux/bijux-std', kind='personal',
                   branch=350953185, push=411530836, merge=382788242, key=22049447),
    88949971: dict(path='bijux-oss/bijux-iac', repository='bijux/bijux-iac', kind='canonical',
                   branch=350954220, push=411531855, merge=382756190),
    88950131: dict(path='bijux/bijux-iac', repository='bijux/bijux-iac', kind='personal',
                   branch=350954613, push=411530852, merge=382788257, key=22049448),
}


def require(value, message):
    if not value:
        raise ValueError(message)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def branch_image(value, spec, merge_level):
    require(isinstance(value, dict) and type(value.get('id')) is int
            and value['id'] == spec['branch'] and value.get('name') == 'main'
            and value.get('allow_force_push') is False and value.get('inherited') is False
            and type(value.get('code_owner_approval_required')) is bool
            and value.get('unprotect_access_levels') == [], 'Complete retained main protection required')
    for field, identifier, level in [('push_access_levels', spec['push'],
                                      0 if spec['kind'] == 'canonical' else 40),
                                     ('merge_access_levels', spec['merge'], merge_level)]:
        rows = value.get(field)
        require(isinstance(rows, list) and len(rows) == 1 and isinstance(rows[0], dict),
                'Unexpected or hidden retained branch access')
        row = rows[0]
        require(type(row.get('id')) is int and row['id'] == identifier
                and type(row.get('access_level')) is int and row['access_level'] == level
                and isinstance(row.get('access_level_description'), str)
                and {'user_id', 'group_id'} <= set(row)
                and (spec['kind'] == 'personal' or 'member_role_id' in row)
                and all(row.get(key) is None for key in ('user_id', 'group_id', 'member_role_id')),
                'Retained access identity or permission differs')
        key = spec.get('key') if field == 'push_access_levels' else None
        require(row.get('deploy_key_id') == key
                and (key is None or type(row.get('deploy_key_id')) is int),
                'Retained publisher key binding differs')
    canonical(value)


def key_image(value, spec, writable):
    require(isinstance(value, dict) and type(value.get('id')) is int
            and value['id'] == spec['key'] and value.get('can_push') is writable
            and isinstance(value.get('title'), str) and value['title']
            and isinstance(value.get('created_at'), str) and value['created_at']
            and 'expires_at' in value, 'Complete surviving publisher key required')
    canonical(value)


def plan(project_id, before, *, protected_branch=None, restore=None):
    require(type(project_id) is int and project_id in PROJECTS, 'Unadmitted GitLab project')
    spec = PROJECTS[project_id]
    recovering = restore is not None
    prefix = 'projects/' + str(project_id)
    after = copy.deepcopy(before)
    if spec['kind'] == 'canonical':
        require(protected_branch is None, 'Canonical branch image must not be aliased')
        branch_image(before, spec, 0 if recovering else 40)
        level = 40 if recovering else 0
        if recovering:
            branch_image(restore, spec, 40)
        after['merge_access_levels'][0]['access_level'] = level
        after['merge_access_levels'][0]['access_level_description'] = (
            restore['merge_access_levels'][0]['access_level_description'] if recovering
            else before['push_access_levels'][0]['access_level_description'])
        method, endpoint = 'PATCH', prefix + '/protected_branches/main'
        body = {'allowed_to_merge': [{'id': spec['merge'], 'access_level': level}]}
    else:
        branch_image(protected_branch, spec, 0)
        key_image(before, spec, False if recovering else True)
        if recovering:
            key_image(restore, spec, True)
        after['can_push'] = True if recovering else False
        method, endpoint = 'PUT', prefix + '/deploy_keys/' + str(spec['key'])
        body = {'can_push': after['can_push']}
    if recovering:
        require(canonical(after) == canonical(restore), 'Recovery changes an unowned retained field')
    value = dict(provider='gitlab', operation='restore' if recovering else 'freeze', project_id=project_id,
                 repository=spec['repository'], before=copy.deepcopy(before), after=after,
                 protected_branch=copy.deepcopy(protected_branch), method=method,
                 endpoint=endpoint, body=body)
    value['sha256'] = hashlib.sha256(canonical(value)).hexdigest()
    return value


def execute(proposal, *, read, write, admit, claim, retain):
    """The caller owns independent review and durable repository-wide exclusion."""
    value = copy.deepcopy(proposal)
    digest = value.pop('sha256')
    require(digest == hashlib.sha256(canonical(value)).hexdigest(), 'Descriptor bytes changed')
    regenerated = plan(value['project_id'], value['before'], protected_branch=value['protected_branch'],
                       restore=value['after'] if value['operation'] == 'restore' else None)
    require(canonical(regenerated) == canonical(proposal), 'Descriptor exceeds the narrow operation')
    spec = PROJECTS[value['project_id']]
    prefix = 'projects/' + str(value['project_id'])
    branch_endpoint = prefix + '/protected_branches/main'

    def identity():
        observed = read(prefix)
        require(isinstance(observed, dict) and type(observed.get('id')) is int
                and observed['id'] == value['project_id']
                and observed.get('path_with_namespace') == spec['path']
                and observed.get('default_branch') == 'main', 'GitLab project identity changed')

    def unchanged():
        identity()
        require(canonical(read(value['endpoint'])) == canonical(value['before']),
                'GitLab before-image changed')
        if spec['kind'] == 'personal':
            require(canonical(read(branch_endpoint)) == canonical(value['protected_branch']),
                    'Retained mirror branch protection changed')

    unchanged()
    require(admit(copy.deepcopy(proposal)) is True, 'Independent operator admission unavailable')
    unchanged()
    require(claim(copy.deepcopy(proposal)) is True, 'Durable exclusive intent unavailable')
    retain({'state': 'intent', 'descriptor': copy.deepcopy(proposal)})
    try:
        write(value['method'], value['endpoint'], copy.deepcopy(value['body']))
        actual = read(value['endpoint'])
        require(canonical(actual) == canonical(value['after']), 'Complete GitLab readback differs')
        identity()
        if spec['kind'] == 'personal':
            require(canonical(read(branch_endpoint)) == canonical(value['protected_branch']),
                    'Mirror branch protection changed after key operation')
    except BaseException:
        retain({'state': 'unknown', 'sha256': digest, 'retry_allowed': False})
        raise
    retain({'state': 'observed', 'sha256': digest, 'after': copy.deepcopy(actual)})
    return actual
