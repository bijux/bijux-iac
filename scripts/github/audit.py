#!/usr/bin/env python3
from __future__ import annotations

import subprocess

from scripts.inventory.roles import github_development_inventory
from scripts.inventory.repositories import validated_inventory, merged_repository_settings
from scripts.github.api import gh_api_json, list_rulesets
from scripts.github.identity import require_repository_identity, require_ruleset_identity

from scripts.github.protection import RULESET_NAME, STATUS_APP_ID, compare_settings, ruleset_mismatches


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
