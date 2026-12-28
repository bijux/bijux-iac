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


def compare_settings(repository: str, expected: dict, live: dict) -> list[str]:
    return [f"{repository}: repository setting {key} expected {value!r} but found {live.get(key)!r}"
            for key, value in expected.items()
            if type(live.get(key)) is not type(value) or live.get(key) != value]


def ruleset_mismatches(repository: str, expected_checks: list[str], ruleset: dict, *, review_count: int = 0) -> list[str]:
    mismatches = []
    policy = configuration(review_count)

    def require(condition: bool, message: str) -> None:
        if not condition:
            mismatches.append(f"{repository}: {RULESET_NAME} {message}")

    require(ruleset.get("name") == RULESET_NAME, "has an unexpected name")
    require(ruleset.get("target") == policy["target"], "must target branches")
    require(ruleset.get("enforcement") == policy["enforcement"], "must be active")
    # GitHub omits bypass actors for readers without ruleset write access. Unknown
    # bypass configuration cannot prove the no-bypass invariant.
    require(ruleset.get("bypass_actors") == policy["bypass_actors"], "must expose an empty bypass_actors array")
    conditions = ruleset.get("conditions")
    conditions = conditions if isinstance(conditions, dict) else {}
    ref = conditions.get("ref_name")
    ref = ref if isinstance(ref, dict) else {}
    require(set(conditions) == {"ref_name"}, "must have only ref_name conditions")
    require(ref.get("include") == policy["conditions"]["ref_name"]["include"], f"include must be ['~DEFAULT_BRANCH'], found {ref.get('include')!r}")
    require(ref.get("exclude") == policy["conditions"]["ref_name"]["exclude"], "must have no excluded refs")
    raw_rules = ruleset.get("rules")
    if not isinstance(raw_rules, list) or not all(isinstance(rule, dict) and isinstance(rule.get("type"), str) for rule in raw_rules):
        require(False, "rules must be an array of typed objects")
        raw_rules = []
    require(len({r['type'] for r in raw_rules}) == len(raw_rules), "has duplicate rule types")
    rules = {rule["type"]: rule.get("parameters", {}) for rule in raw_rules}
    for rule in ("deletion", "non_fast_forward"):
        require((rule in rules) is policy[rule], f"{rule} must be {policy[rule]!r}")
    pr = rules.get("pull_request")
    pr = pr if isinstance(pr, dict) else {}
    for key, value in policy["pull_request"].items():
        require(type(pr.get(key)) is type(value) and pr.get(key) == value, f"pull_request.{key} must be {value!r}")
    status = rules.get("required_status_checks")
    status = status if isinstance(status, dict) else {}
    require(status.get("strict_required_status_checks_policy") is policy["required_status_checks"]["strict_required_status_checks_policy"], "must use strict required checks")
    require(status.get("do_not_enforce_on_create") is policy["required_status_checks"]["do_not_enforce_on_create"], "must enforce checks on creation")
    checks = status.get("required_status_checks")
    if not isinstance(checks, list) or not all(isinstance(check, dict) and isinstance(check.get("context"), str) for check in checks):
        require(False, "required status checks must be an array of context objects")
        checks = []
    contexts = sorted(check["context"] for check in checks)
    require(contexts == sorted(expected_checks), f"required contexts expected {sorted(expected_checks)!r} but found {contexts!r}")
    for check in checks:
        require(type(check.get("integration_id")) is int and check["integration_id"] == policy["status_app_id"],
                f"check {check['context']!r} must be bound to GitHub Actions app {policy['status_app_id']}")
    return mismatches


