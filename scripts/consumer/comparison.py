"""Compare sanitized observations; incomplete visibility never proves agreement."""
from __future__ import annotations

from scripts.consumer.contracts import timestamp
from scripts.consumer.policy import compare_settings, expected_ruleset, ruleset_mismatches


def missing_ruleset_fields(value):
    missing = []

    def require(path, expected_type):
        current = value
        for part in path.split("."):
            if not isinstance(current, dict):
                raise ValueError("ruleset parent must be an object: " + path)
            if part not in current:
                missing.append("ruleset." + path)
                return None
            current = current[part]
        if type(current) is not expected_type:
            raise ValueError("ruleset field has an invalid type: " + path)
        return current

    for field in ("name", "target", "enforcement"):
        require(field, str)
    if set(value) - {"name", "target", "enforcement", "bypass_actors", "conditions", "rules"}:
        raise ValueError("snapshot contains unsanitized ruleset fields")
    conditions = value.get("conditions")
    if isinstance(conditions, dict) and set(conditions) - {"ref_name"}:
        raise ValueError("unsanitized ruleset conditions")
    refs = conditions.get("ref_name") if isinstance(conditions, dict) else None
    if isinstance(refs, dict) and set(refs) - {"include", "exclude"}:
        raise ValueError("unsanitized ruleset ref conditions")
    require("bypass_actors", list)
    for field in ("conditions.ref_name.include", "conditions.ref_name.exclude"):
        refs = require(field, list)
        if refs is not None and any(not isinstance(ref, str) for ref in refs):
            raise ValueError("ruleset refs must be strings")
    rules = require("rules", list)
    if rules is None:
        return missing
    if any(not isinstance(row, dict) or not isinstance(row.get("type"), str) for row in rules):
        raise ValueError("ruleset rules must be typed objects")
    if len({row["type"] for row in rules}) != len(rules):
        raise ValueError("duplicate ruleset rule")
    by_type = {row["type"]: row for row in rules}
    if set(by_type) - {"deletion", "non_fast_forward", "pull_request", "required_status_checks"}:
        raise ValueError("unsupported rule in sanitized snapshot")
    for row in rules:
        if set(row) - {"type", "parameters"}:
            raise ValueError("unsanitized ruleset rule")
        if row["type"] in {"deletion", "non_fast_forward"} and "parameters" in row and row["parameters"] != {}:
            raise ValueError("unexpected parameters for structural ruleset protection")
    # An omitted rule in a complete rules array is verified absence (drift).
    # An existing rule with hidden parameter fields is incomplete observation.
    for kind, fields in {
        "pull_request": {"allowed_merge_methods": list, "required_approving_review_count": int,
                         "dismiss_stale_reviews_on_push": bool, "required_review_thread_resolution": bool,
                         "require_code_owner_review": bool, "require_last_push_approval": bool},
        "required_status_checks": {"strict_required_status_checks_policy": bool,
                                   "do_not_enforce_on_create": bool, "required_status_checks": list},
    }.items():
        if kind not in by_type:
            continue
        if "parameters" not in by_type[kind]:
            missing.append("ruleset.rules." + kind + ".parameters")
            continue
        parameters = by_type[kind]["parameters"]
        if not isinstance(parameters, dict):
            raise ValueError("ruleset parameters must be an object")
        if set(parameters) - set(fields):
            raise ValueError("unsanitized ruleset parameter")
        for name, expected in fields.items():
            if name not in parameters:
                missing.append("ruleset.rules." + kind + "." + name)
            elif type(parameters[name]) is not expected:
                raise ValueError("invalid ruleset parameter type")
        if kind == "required_status_checks" and "required_status_checks" in parameters:
            checks = parameters["required_status_checks"]
            if (not isinstance(checks, list) or any(not isinstance(row, dict)
                    or set(row) - {"context", "integration_id"}
                    or not isinstance(row.get("context"), str)
                    or ("integration_id" in row and row["integration_id"] is not None
                        and type(row["integration_id"]) is not int)
                    for row in checks)):
                raise ValueError("invalid status check producer binding")
            if len({row["context"] for row in checks}) != len(checks):
                raise ValueError("duplicate status check context")
            if any("integration_id" not in row for row in checks):
                missing.append("ruleset.rules.required_status_checks.integration_id")
    return missing


def visible_ruleset_differences(profile, ruleset):
    """Retain known mismatches even when other policy fields are hidden."""
    desired = expected_ruleset(profile["required_status_checks"], review_count=profile["required_approving_review_count"])
    differences = []

    def walk(expected, observed, path):
        if isinstance(expected, dict):
            for key, value in expected.items():
                if key in observed:
                    walk(value, observed[key], path + "." + key)
        elif path == "ruleset.rules.required_status_checks.required_status_checks":
            desired_checks = {row["context"]: row for row in expected}
            observed_checks = {row["context"]: row for row in observed}
            if set(desired_checks) != set(observed_checks):
                differences.append(path + " context membership differs from requested policy")
            for context in sorted(set(desired_checks) & set(observed_checks)):
                walk(desired_checks[context], observed_checks[context], path + "." + context)
        elif expected != observed or type(expected) is not type(observed):
            differences.append(path + " differs from requested policy")

    for key in ("name", "target", "enforcement", "bypass_actors", "conditions"):
        if key in ruleset:
            walk(desired[key], ruleset[key], "ruleset." + key)
    if "rules" in ruleset:
        observed = {row["type"]: row for row in ruleset["rules"]}
        for kind, parameters in desired["rules"].items():
            if kind not in observed:
                differences.append("ruleset.rules." + kind + " is absent")
            elif "parameters" in observed[kind]:
                walk(parameters, observed[kind]["parameters"], "ruleset.rules." + kind)
    return differences


def compare(profile, snapshot, revision, at):
    unavailable, differences = [], []
    age = (timestamp(at) - timestamp(snapshot["observed_at"])).total_seconds()
    if age < 0 or age > profile["max_age_seconds"]:
        unavailable.append("observation outside requested freshness interval")
    if snapshot["observed_revision"] != revision:
        unavailable.append("observation revision differs from requested revision")
    if not snapshot["complete"]:
        unavailable.append("snapshot observation is incomplete")
    live = snapshot["settings"]
    if live is None:
        unavailable.append("settings visibility unavailable")
    else:
        unavailable.extend("settings." + key for key in profile["settings"] if key not in live)
        visible_settings = {key: expected for key, expected in profile["settings"].items() if key in live}
        differences.extend(compare_settings(profile["repository"]["full_name"], visible_settings, live))
    ruleset = snapshot["ruleset"]
    if ruleset is not None:
        missing = missing_ruleset_fields(ruleset)
        unavailable.extend(missing)
        if missing:
            differences.extend(visible_ruleset_differences(profile, ruleset))
        else:
            differences.extend(ruleset_mismatches(profile["repository"]["full_name"],
                                                 profile["required_status_checks"], ruleset,
                                                 review_count=profile["required_approving_review_count"]))
    elif snapshot["complete"]:
        differences.append("required main governance ruleset is authoritatively absent")
    if unavailable:
        return "unavailable", differences, sorted(unavailable), 3
    return ("drifted", differences, [], 2) if differences else ("matched", [], [], 0)
