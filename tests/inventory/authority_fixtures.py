"""Historical publisher routes kept separate from current GitHub authority."""
import copy
from scripts.inventory.authority import load_authority, GITHUB_IDENTITIES, GITLAB_PROJECTS, PERSONAL_MIRRORS


def legacy_authority():
    value = copy.deepcopy(load_authority())
    for row in value['repositories']:
        name = row['name']
        if name not in GITLAB_PROJECTS:
            continue
        identity = {'host': 'gitlab.com', 'path': 'bijux-oss/' + name,
                    'id': GITLAB_PROJECTS[name], 'execution_provider': 'gitlab-ci'}
        row['authority'] = {'current': identity, 'target': copy.deepcopy(identity), 'status': 'active',
            'mirrors': [{'host': host, 'path': 'bijux/' + name, 'id': identifier, 'execution_enabled': False}
                        for host, identifier in [('github.com', GITHUB_IDENTITIES[name]),
                                                 ('gitlab.com', PERSONAL_MIRRORS[name])]],
            'mirror_publication': {'enabled': True, 'writer': 'protected-publisher',
                                   'branches': ['main'], 'tags': 'approved-immutable'}}
    return value
