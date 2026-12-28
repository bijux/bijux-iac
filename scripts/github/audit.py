#!/usr/bin/env python3
from __future__ import annotations

import subprocess

from scripts.inventory.roles import github_development_inventory
from scripts.inventory.repositories import validated_inventory, merged_repository_settings
from scripts.github.api import gh_api_json, list_rulesets
from scripts.github.identity import require_repository_identity, require_ruleset_identity

from scripts.github import protection
from scripts.github.protection import RULESET_NAME, STATUS_APP_ID


def compare_settings(repository: str, expected: dict, live: dict) -> list[str]:
    return [f"{repository}: repository setting {key} expected {value!r} but found {live.get(key)!r}"
            for key, value in expected.items()
            if type(live.get(key)) is not type(value) or live.get(key) != value]


def ruleset_mismatches(repository: str, expected_checks: list[str], ruleset: dict, *, review_count: int = 0) -> list[str]:
    mismatches = []
    policy = protection.configuration(review_count)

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


def compare_ruleset(repository: str, expected_checks: list[str], live_rulesets: list[dict], *, review_count: int = 0) -> list[str]:
    matching = [rule for rule in live_rulesets if rule.get("name") == RULESET_NAME]
    if len(matching) != 1:
        return [f"{repository}: expected one {RULESET_NAME} ruleset, found {len(matching)}"]
    identifier = matching[0].get("id")
    if type(identifier) is not int or identifier <= 0:
        return [f"{repository}: malformed ruleset id"]
    detail = gh_api_json(f"repos/bijux/{repository}/rulesets/{identifier}")
    try:
        require_ruleset_identity(repository, identifier, RULESET_NAME, detail)
    except ValueError as error:
        return [str(error)]
    return ruleset_mismatches(repository, expected_checks, detail, review_count=review_count)


def audit(inventory: dict, *, transition=None) -> list[str]:
    mismatches = []
    for repository in github_development_inventory(inventory, transition=transition)["repositories"]:
        name = repository["name"]
        try:
            live = gh_api_json(f"repos/bijux/{name}")
            require_repository_identity(name, live)
            mismatches.extend(compare_settings(name, merged_repository_settings(inventory, repository), live))
        except (ValueError, subprocess.CalledProcessError) as error:
            mismatches.append(f"{name}: repository audit unavailable: {error}")
        try:
            mismatches.extend(compare_ruleset(name, repository["governance"]["branch_protection"]["required_status_checks"], list_rulesets(name),
                review_count=repository["governance"]["branch_protection"]["required_approving_review_count"]))
        except (ValueError, subprocess.CalledProcessError) as error:
            mismatches.append(f"{name}: ruleset audit unavailable: {error}")
    return mismatches


def main() -> None:
    inventory = validated_inventory()
    mismatches = audit(inventory)
    if mismatches:
        raise SystemExit("\n".join(mismatches))
    print(f"live governance: OK ({len(github_development_inventory(inventory)['repositories'])} GitHub development repositories)")


if __name__ == "__main__":
    main()
