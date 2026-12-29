"""Select one controller owner without treating a prospective profile as activation."""
from pathlib import Path

from scripts.io.json import strict_json
from scripts.publication.credentials import require
from scripts.publication.native import ordinary


def controller_policy(root):
    document = strict_json(ordinary(Path(root) / 'inventory/publication-controller.json').read_bytes())
    require(isinstance(document, dict) and set(document) == {'schema', 'generation', 'current_provider', 'github_policy'}
            and document['schema'] == 1 and type(document['generation']) is int and document['generation'] > 0
            and document['current_provider'] in {'gitlab', 'frozen', 'github'},
            'Exclusive controller ownership policy is malformed')
    if document['current_provider'] == 'github':
        require(isinstance(document['github_policy'], dict)
                and document['github_policy'].get('admission') in {
                    'independently-qualified-production', 'current-source-owned-manual'},
                'GitHub controller policy requires an accepted native admission')
    return document


def require_controller(root, provider):
    policy = controller_policy(root)
    require(policy['current_provider'] == provider,
            'Controller provider is frozen or retired; another owner cannot execute this request')
    return policy
