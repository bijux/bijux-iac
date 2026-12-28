"""One owned main-branch policy for API observation and Terraform projection."""
from __future__ import annotations

import copy

RULESET_NAME = 'main-branch-protection'
STATUS_APP_ID = 15368
PULL_REQUEST = {
    'allowed_merge_methods': ['merge'],
    'dismiss_stale_reviews_on_push': True,
    'require_code_owner_review': False,
    'require_last_push_approval': False,
    'required_review_thread_resolution': True,
}
STATUS_CHECKS = {'strict_required_status_checks_policy': True, 'do_not_enforce_on_create': False}


def configuration(review_count: int = 0) -> dict:
    if type(review_count) is not int or not 0 <= review_count <= 6:
        raise ValueError('required approving review count must be an integer from zero through six')
    if type(STATUS_APP_ID) is not int or STATUS_APP_ID <= 0:
        raise ValueError('required checks need a positive integer integration identity')
    return {'name': RULESET_NAME, 'target': 'branch', 'enforcement': 'active',
            'bypass_actors': [], 'conditions': {'ref_name': {'include': ['~DEFAULT_BRANCH'], 'exclude': []}},
            'deletion': True, 'non_fast_forward': True,
            'pull_request': {**copy.deepcopy(PULL_REQUEST), 'required_approving_review_count': review_count},
            'required_status_checks': copy.deepcopy(STATUS_CHECKS), 'status_app_id': STATUS_APP_ID}
