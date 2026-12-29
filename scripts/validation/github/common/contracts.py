"""Closed common producer obligations; qualification grants no writer."""
import copy
from scripts.standards.source import commit_id, require
from scripts.validation.github import execution
from scripts.validation.github.contracts import SCOPE_TRANSITIONS
from scripts.validation.github.common import identity

ROOT_PATH = '.github/workflows/infrastructure-common.yml'
CALLEE_PATH = '.github/workflows/common-origin.yml'
SIGNER = 'common / origin / execution origin'
OWNERS = {name: {'frontend': False, 'timeout_seconds': 1200}
          for name in ('policy / github', 'std / standard', 'std / report')}


def configuration(standard_revision, *, mode, tested_revision=None):
    commit_id(standard_revision)
    require(isinstance(mode, str) and mode in execution.MODES, 'Explicit common execution mode required')
    repository, identifier = execution.MODES[mode]
    if mode == 'isolated-qualification-only':
        commit_id(tested_revision)
    else:
        require(tested_revision is None, 'Production common must test its actual event context')
    return {'schema': 1, 'role': 'common', 'standard': standard_revision,
            'execution': execution.profile(repository, identifier, 222414480, mode=mode),
            'tested_revision': tested_revision, 'root_path': ROOT_PATH, 'callee_path': CALLEE_PATH,
            'events': ['pull_request', 'workflow_dispatch'], 'owners': copy.deepcopy(OWNERS), 'signer': SIGNER,
            'public_read_authentication': execution.PUBLIC_READ_AUTHENTICATION,
            'policy_identity': identity.binding()}


def validate(value):
    if isinstance(value, dict) and value.get('schema') == 2:
        require(isinstance(value.get('execution'), dict), 'Common signer execution is unavailable')
        require(execution.same(value, signer_configuration(
            value.get('standard'), mode=value.get('execution', {}).get('mode'),
            tested_revision=value.get('tested_revision'))),
            'Common signer contract differs from its exact source-owned obligations')
        return value
    require(isinstance(value, dict) and isinstance(value.get('execution'), dict)
            and execution.same(value, configuration(value.get('standard'),
            mode=value['execution'].get('mode'), tested_revision=value.get('tested_revision'))),
            'Common producer contract differs from its exact source-owned obligations')
    return value


def signer_configuration(standard_revision, *, mode, tested_revision=None):
    """Bind the two reviewed standard pins to independently observed source bytes."""
    value = configuration(standard_revision, mode=mode, tested_revision=tested_revision)
    require(standard_revision in {row['standard'] for row in SCOPE_TRANSITIONS},
            'Common signer must originate from an explicitly accepted standard')
    value['schema'] = 2
    value['standard_transitions'] = [
        {'standard': row['standard'], 'standard_pin_sha256': row['standard_pin_sha256'],
         'inventory_sha256': row['inventory_sha256']}
        for row in SCOPE_TRANSITIONS
    ]
    return value
