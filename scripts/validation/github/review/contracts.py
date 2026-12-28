"""Closed current-review obligations; qualification grants no writer."""
import copy
from scripts.standards.source import commit_id, require
from scripts.validation.github import execution

ROOT_PATH = '.github/workflows/review-decision.yml'
CALLEE_PATH = '.github/workflows/review-origin.yml'
SIGNER = 'review / origin / execution origin'
OWNERS = {'policy / pr approval': {'frontend': False, 'timeout_seconds': 600}}


def configuration(standard_revision, *, mode, tested_revision=None):
    commit_id(standard_revision)
    require(isinstance(mode, str) and mode in execution.MODES and tested_revision is None,
            'Review requires an explicit execution mode and no tested checkout')
    repository, identifier = execution.MODES[mode]
    return {'schema': 1, 'role': 'review', 'standard': standard_revision,
            'execution': execution.profile(repository, identifier, 222414480, mode=mode),
            'tested_revision': None, 'root_path': ROOT_PATH, 'callee_path': CALLEE_PATH,
            'events': ['pull_request_target', 'pull_request_review'], 'owners': copy.deepcopy(OWNERS), 'signer': SIGNER,
            'public_read_authentication': execution.PUBLIC_READ_AUTHENTICATION}


def validate(value):
    require(isinstance(value, dict) and isinstance(value.get('execution'), dict)
            and execution.same(value, configuration(value.get('standard'),
            mode=value['execution'].get('mode'), tested_revision=value.get('tested_revision'))),
            'Review producer contract differs from its exact source-owned obligations')
    return value
