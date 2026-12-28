"""Keep saved ruleset plans inside the authored protection surface."""
from __future__ import annotations

import json

from scripts.inventory.roles import GITLAB_DEVELOPMENT_REPOSITORIES, github_development_inventory
from scripts.io.json import strict_json
from scripts.terraform.plan_envelope import (COMPUTED_FIELDS, canonical, contains_unknown,
    export_status, protection_values, require_policy, unknown_metadata)

OWNED_RULES = {"deletion", "non_fast_forward", "pull_request", "required_status_checks"}
OWNED_PARAMETERS = {
    "pull_request": {"allowed_merge_methods", "dismiss_stale_reviews_on_push", "require_code_owner_review",
                     "require_last_push_approval", "required_approving_review_count", "required_review_thread_resolution"},
    "required_status_checks": {"strict_required_status_checks_policy", "do_not_enforce_on_create", "required_check"},
}


def require_representable_rulesets(snapshots: dict, schema: dict) -> None:
    """Reject API protections that the actual locked provider cannot retain."""
    try:
        resource = schema["provider_schemas"]["registry.terraform.io/integrations/github"]["resource_schemas"]["github_repository_ruleset"]
        rules = resource["block"]["block_types"]["rules"]["block"]
        attributes, blocks = rules["attributes"], rules["block_types"]
        if not isinstance(attributes, dict) or not isinstance(blocks, dict):
            raise ValueError("malformed rule schema")
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("locked provider ruleset schema could not be verified") from error
    unsupported = []
    for name, detail in snapshots.items():
        if detail is None:
            continue
        for rule in detail["rules"]:
            if not isinstance(rule, dict) or not isinstance(rule.get("type"), str):
                raise ValueError("live ruleset has malformed protection identity")
            kind = rule["type"]
            if kind not in attributes and kind not in blocks:
                unsupported.append(f"{name}: {kind}")
                continue
            parameters = rule.get("parameters", {})
            if not isinstance(parameters, dict):
                raise ValueError("live ruleset has malformed protection parameters")
            block = blocks.get(kind, {}).get("block", {})
            represented = set(block.get("attributes", {})) | set(block.get("block_types", {}))
            if kind == "required_status_checks" and "required_check" in represented:
                represented.add("required_status_checks")
            if kind == "update" and "update_allows_fetch_and_merge" in attributes:
                represented.add("update_allows_fetch_and_merge")
            unsupported.extend(f"{name}: {kind}.{key}" for key in parameters if key not in represented)
    if unsupported:
        raise ValueError("locked provider cannot preserve API protections; review provider support before application: "
                         + "; ".join(unsupported))


def populated(values: dict, excluded: set[str]) -> dict:
    return {key: value for key, value in values.items() if key not in excluded
            and value is not None and value is not False and value != [] and value != {}}


def unowned_rules(values: dict | None) -> dict:
    blocks = (values or {}).get("rules", [])
    if not isinstance(blocks, list) or len(blocks) > 1 or any(not isinstance(block, dict) for block in blocks):
        raise ValueError("plan has malformed ruleset rule blocks")
    # Terraform represents absent optional protections as null, false or empty
    # blocks. Those representations all mean no additional active protection.
    result = {}
    for block in blocks:
        result.update(populated(block, OWNED_RULES))
        for rule, owned in OWNED_PARAMETERS.items():
            parameters = block.get(rule) or []
            if (not isinstance(parameters, list) or len(parameters) > 1
                    or any(not isinstance(parameter, dict) for parameter in parameters)):
                raise ValueError("plan has malformed protection parameters")
            unrelated = [populated(parameter, owned) for parameter in parameters]
            if any(unrelated):
                result[rule] = unrelated
    return result


def expected_ruleset_repositories(inventory: dict, *, transition=None) -> dict[str, str]:
    """Derive resource custody from the accepted authority projection."""
    repositories = github_development_inventory(inventory, transition=transition)["repositories"]
    result = {f'github_repository_ruleset.main[{json.dumps(row["name"])}]': row["name"]
              for row in repositories}
    if not result or len(result) != len(repositories):
        raise ValueError("saved plan requires a nonempty, unique managed repository roster")
    return result


def ruleset_census(values: dict, expected: dict[str, str], *, complete: bool) -> dict[str, dict]:
    """Independently enumerate managed planned or prior-state resources."""
    if not isinstance(values, dict) or not isinstance(values.get("root_module"), dict):
        raise ValueError("plan has no authoritative resource census")
    result = {}

    def visit(module: dict) -> None:
        if not isinstance(module, dict):
            raise ValueError("plan has a malformed module census")
        resources, children = module.get("resources", []), module.get("child_modules", [])
        if not isinstance(resources, list) or not isinstance(children, list):
            raise ValueError("plan has malformed resource or module membership")
        for resource in resources:
            if not isinstance(resource, dict) or resource.get("mode") not in {"managed", "data"}:
                raise ValueError("plan has malformed census resource identity")
            if resource["mode"] == "data":
                continue
            address, content = resource.get("address"), resource.get("values")
            if (not isinstance(address, str) or address not in expected or address in result
                    or resource.get("type") != "github_repository_ruleset"
                    or resource.get("name") != "main" or not isinstance(content, dict)
                    or content.get("repository") != expected[address]):
                raise ValueError("plan census has a missing, duplicate, unowned or mismatched repository identity")
            result[address] = content
        for child in children:
            visit(child)

    visit(values["root_module"])
    if complete and set(result) != set(expected):
        raise ValueError("plan census omits expected managed repositories")
    return result


def validate_ruleset_plan(plan: dict, inventory: dict, *, transition=None) -> None:
    """Reconcile the full plan census with inventory and explicit operations."""
    if not isinstance(plan, dict):
        raise ValueError("saved plan must be an object")
    export_status(plan)
    expected = expected_ruleset_repositories(inventory, transition=transition)
    census = ruleset_census(plan.get("planned_values"), expected, complete=True)
    changes = plan.get("resource_changes", [])
    validate_ruleset_changes(changes, expected, transition=transition)
    managed = {change["address"]: change["change"] for change in changes if change["mode"] == "managed"}
    for address, change in managed.items():
        unknown_ids = unknown_metadata(change.get("after_unknown", {}))
        after = {key: value for key, value in change["after"].items() if key not in unknown_ids}
        planned = {key: value for key, value in census[address].items() if key not in unknown_ids}
        if canonical(after) != canonical(planned):
            raise ValueError("planned values disagree with the resource operation")
    omitted = set(expected) - set(managed)
    if omitted:
        prior = plan.get("prior_state")
        if not isinstance(prior, dict):
            raise ValueError("omitted operations require an authoritative unchanged prior state")
        previous = ruleset_census(prior.get("values"), expected, complete=False)
        if any(address not in previous or canonical(protection_values(previous[address])) != canonical(protection_values(census[address])) for address in omitted):
            raise ValueError("omitted resource operation is missing or changed from prior state")
    repositories = {row['name']: row for row in github_development_inventory(inventory, transition=transition)['repositories']}
    for address, values in census.items():
        require_policy(values, repositories[expected[address]])
    if plan['applyable'] is False and any(change['actions'] != ['no-op'] for change in managed.values()):
        raise ValueError('unapplyable export contradicts its mutating resource operations')


def load_ruleset_plan(body: bytes | str, inventory: dict, *, transition=None) -> dict:
    """Decode the bounded export before exposing any admitted plan summaries."""
    value = strict_json(body, max_bytes=16 * 1024 * 1024)
    validate_ruleset_plan(value, inventory, transition=transition)
    return value


def contains_unknown_values(value) -> bool:
    """Frozen custody cannot rely on fields whose eventual values are unknown."""
    return contains_unknown(value)


def validate_ruleset_changes(changes: list, allowed: dict[str, str], *, transition=None) -> None:
    """Preserve explicit custody and the legacy writer boundary for every operation."""
    excluded = GITLAB_DEVELOPMENT_REPOSITORIES
    if transition is not None:
        from scripts.inventory.foundation_transition import require_view
        from scripts.inventory.repositories import load_inventory
        selected = require_view(transition).repositories(load_inventory())
        expected = {f'github_repository_ruleset.main[{json.dumps(name)}]': name for name in selected}
        if allowed != expected:
            raise ValueError("staged saved plan allowlist differs from the independent authority roster")
        excluded = GITLAB_DEVELOPMENT_REPOSITORIES - selected
    if not isinstance(changes, list):
        raise ValueError("plan resource changes must be an array")
    seen = set()
    for resource in changes:
        if not isinstance(resource, dict) or resource.get("mode") not in {"managed", "data"}:
            raise ValueError("plan has malformed resource identity")
        if resource["mode"] == "data":
            continue
        address = resource.get("address")
        if isinstance(address, str) and any('["' + name + '"]' in address for name in excluded):
            raise ValueError("GitLab-owned mirror cannot reenter a legacy Terraform plan")
        change = resource.get("change")
        if transition is not None and isinstance(change, dict):
            for name in GITLAB_DEVELOPMENT_REPOSITORIES:
                if (address == f'github_repository_ruleset.main[{json.dumps(name)}]'
                        and transition.profile(name)['integration_writer'] == 'none'
                        and (change.get('actions') != ['no-op']
                             or json.dumps(change.get('before'), sort_keys=True, allow_nan=False)
                             != json.dumps(change.get('after'), sort_keys=True, allow_nan=False)
                             or contains_unknown_values(change.get('after_unknown', {})))):
                    raise ValueError('frozen foundation cannot plan a writer operation')
        if isinstance(change, dict) and any(
            isinstance(value, dict) and isinstance(value.get("repository"), str)
            and value["repository"] in excluded
            for value in (change.get("before"), change.get("after"))
        ):
            raise ValueError("GitLab-owned mirror cannot reenter a legacy Terraform plan")
        if (not isinstance(allowed, dict) or not isinstance(address, str) or address not in allowed
                or address in seen or not isinstance(change, dict)
                or resource.get("type") != "github_repository_ruleset" or resource.get("name") != "main"
                or change.get("actions") not in [["no-op"], ["create"], ["update"]]):
            raise ValueError("plan contains an unowned or destructive resource operation")
        seen.add(address)
        before, after = change.get("before"), change.get("after")
        if ((before is not None and not isinstance(before, dict)) or not isinstance(after, dict)
                or canonical(unowned_rules(before)) != canonical(unowned_rules(after))):
            raise ValueError("plan changes rules outside the authored protection surface")
        if (after.get("repository") != allowed[address]
                or before is not None and before.get("repository") != allowed[address]
                or (change["actions"] == ["create"]) != (before is None)):
            raise ValueError("plan operation has a missing or changed repository identity")
        unknown_metadata(change.get("after_unknown", {}))
        if before is not None:
            if change['actions'] == ['no-op'] and canonical(protection_values(before)) != canonical(protection_values(after)):
                raise ValueError('no-op plan changes its complete protection envelope')
            def unowned_top(value):
                result = {key: member for key, member in value.items() if key not in
                          COMPUTED_FIELDS | {'name', 'target', 'enforcement', 'conditions', 'rules'}}
                if result.get('bypass_actors') is None:
                    result['bypass_actors'] = []
                return result
            if canonical(unowned_top(before)) != canonical(unowned_top(after)):
                raise ValueError('plan changes top-level fields outside the authored protection surface')
