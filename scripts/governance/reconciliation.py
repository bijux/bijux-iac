"""Compare role-specific provider observations; hidden data never becomes proof."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from scripts.inventory.authority_governance import load_governance, validate_governance
from scripts.inventory.repositories import ROOT
from scripts.io.json import strict_json

MISSING = object()


def reconcile(name: str, observed: dict, *, policy: dict | None = None, transition=None) -> dict:
    if transition is not None:
        return reconcile_transition(name, observed, transition)
    policy = load_governance() if policy is None else policy
    validate_governance(policy, require_standard=False)
    profile = next((row for row in policy["repositories"] if row["name"] == name), None)
    if profile is None or not isinstance(observed, dict):
        raise ValueError(
            "Only a declared GitLab authority can have mirror observations"
        )
    differences, unavailable = [], []

    def value(path):
        current = observed
        for key in path.split("."):
            if not isinstance(current, dict) or key not in current:
                return MISSING
            current = current[key]
        return current

    def check(path, expected, actual=MISSING):
        actual = value(path) if actual is MISSING else actual
        if actual is MISSING:
            unavailable.append(path)
        elif json.dumps(actual, sort_keys=True) != json.dumps(expected, sort_keys=True):
            differences.append({"field": path, "expected": expected, "actual": actual})

    def levels(path, key, *, deploy=None):
        rows = value(path)
        if rows is MISSING:
            return MISSING
        if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
            return {"invalid_access_levels": True}
        if deploy is not None:
            if any("deploy_key_id" not in row for row in rows):
                return MISSING
            rows = [row for row in rows if bool(row["deploy_key_id"]) is deploy]
        if any(key not in row for row in rows):
            return MISSING
        return [row[key] for row in rows]

    github, canonical, personal = (
        profile[key] for key in ("github_mirror", "canonical", "personal_mirror")
    )
    for prefix, identity in [
        ("github.repository", github),
        ("canonical.project", canonical),
        ("personal.project", personal),
    ]:
        check(prefix + ".id", identity["id"])
        check(
            prefix
            + (".full_name" if prefix.startswith("github") else ".path_with_namespace"),
            identity["path"],
        )
        check(prefix + ".default_branch", "main")
    check("github.actions.enabled", False)
    check("canonical.project.builds_access_level", "enabled")
    check("personal.project.builds_access_level", "disabled")
    for key in (
        "jobs_enabled",
        "shared_runners_enabled",
        "group_runners_enabled",
        "auto_devops_enabled",
    ):
        check("personal.project." + key, False)
    selector = {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}}
    for owner, identifier, bypass in [
        ("history_guard", github["history_ruleset_id"], []),
        ("admission", github["admission_ruleset_id"], github["admission_bypass"]),
    ]:
        prefix = "github." + owner
        for key, expected in {
            "id": identifier,
            "target": "branch",
            "enforcement": "active",
            "conditions": selector,
            "bypass_actors": bypass,
        }.items():
            check(prefix + "." + key, expected)
        rules = value(prefix + ".rules")
        if rules is MISSING:
            unavailable.append(prefix + ".rules")
            continue
        if not isinstance(rules, list) or any(
            not isinstance(row, dict) or not isinstance(row.get("type"), str)
            for row in rules
        ):
            differences.append(
                {
                    "field": prefix + ".rules",
                    "expected": "typed rule list",
                    "actual": rules,
                }
            )
            continue
        kinds = sorted(row["type"] for row in rules)
        expected_kinds = (
            ["deletion", "non_fast_forward"]
            if owner == "history_guard"
            else ["pull_request", "required_status_checks", "update"]
        )
        check(prefix + ".rule_types", expected_kinds, kinds)
        if owner == "history_guard":
            continue
        by_kind = {row["type"]: row.get("parameters", {}) for row in rules}
        update = by_kind.get("update", {})
        if not isinstance(update, dict):
            differences.append(
                {"field": prefix + ".update", "expected": {}, "actual": update}
            )
        else:
            check(
                prefix + ".update.allows_fetch_and_merge",
                github["allows_fetch_and_merge"],
                update.get("update_allows_fetch_and_merge", False),
            )
        status = by_kind.get("required_status_checks", {})
        pr = by_kind.get("pull_request", {})
        if not isinstance(status, dict) or not isinstance(pr, dict):
            differences.append(
                {
                    "field": prefix + ".parameters",
                    "expected": "typed parameter objects",
                    "actual": None,
                }
            )
            continue
        for key, expected in {
            "required_status_checks": [github["required_check"]],
            "strict_required_status_checks_policy": True,
            "do_not_enforce_on_create": False,
        }.items():
            actual = status.get(key, MISSING)
            if actual is MISSING:
                unavailable.append(prefix + ".status." + key)
            else:
                check(prefix + ".status." + key, expected, actual)
        for key, expected in github["pull_request_parameters"].items():
            if key not in pr:
                unavailable.append(prefix + ".pull_request." + key)
            else:
                check(prefix + ".pull_request." + key, expected, pr[key])
    for prefix in ("canonical.main", "personal.main"):
        check(prefix + ".allow_force_push", False)
        check(prefix + ".unprotect_access_levels", [])
    for path, expected in [
        ("canonical.main.push_access_levels", [0]),
        ("canonical.main.merge_access_levels", [40]),
        ("personal.main.merge_access_levels", [0]),
        ("canonical.environment.deploy_access_levels", [40]),
    ]:
        actual = levels(path, "access_level")
        if actual is MISSING:
            unavailable.append(path)
        else:
            check(path, expected, actual)
    for path, key, deploy, expected in [
        (
            "personal.main.push_access_levels",
            "deploy_key_id",
            True,
            [personal["deploy_key_id"]],
        ),
        ("personal.main.push_access_levels", "access_level", False, []),
    ]:
        actual = levels(path, key, deploy=deploy)
        if actual is MISSING:
            unavailable.append(path)
        else:
            check(
                path + (".deploy_keys" if deploy else ".ordinary_roles"),
                expected,
                actual,
            )
    check("canonical.environment.name", "publication")
    for path in (
        "canonical.environment.deploy_access_levels",
        "canonical.main.push_access_levels",
        "canonical.main.merge_access_levels",
        "personal.main.push_access_levels",
        "personal.main.merge_access_levels",
    ):
        for key in ("user_id", "group_id"):
            actual = levels(path, key)
            if actual is MISSING:
                unavailable.append(path)
            else:
                check(path + "." + key, [], [x for x in actual if x is not None])
    return {
        "repository": name,
        "status": (
            "drift" if differences else "unavailable" if unavailable else "matched"
        ),
        "differences": differences,
        "unavailable": sorted(set(unavailable)),
        "declaration": "desired",
        "remote_writes": False,
        "application_ready": False,
    }


def reconcile_transition(name: str, observed: dict, transition) -> dict:
    """Compare staged readback without converting a declaration into activation."""
    from scripts.inventory.foundation_transition import require_view, contracts
    from scripts.inventory.authority_governance import desired_governance
    from scripts.github.audit import ruleset_mismatches
    view = require_view(transition)
    if name not in {'bijux-std', 'bijux-iac'} or not isinstance(observed, dict):
        raise ValueError('staged readback requires a declared foundation')
    row = view.row(name)
    if row['desired'] in {'gitlab-owned', 'github-qualification'}:
        result = reconcile(name, observed)
        return {**result, 'generation': view.data()['generation'], 'profile': row['desired'],
                'activation': 'not-qualified-by-readback', 'standard': view.data()['standard']}
    _, owned = contracts()
    contract = owned[name]
    legacy = next(r for r in desired_governance()['repositories'] if r['name'] == name)
    differences, unavailable = [], []
    def check(path, expected):
        value = observed
        for key in path.split('.'):
            if not isinstance(value, dict) or key not in value:
                unavailable.append(path); return
            value = value[key]
        if type(value) is not type(expected) or json.dumps(value, sort_keys=True) != json.dumps(expected, sort_keys=True):
            differences.append({'field': path, 'expected': expected, 'actual': value})
    for prefix, role in [('github.repository', 'github'), ('canonical.project', 'gitlab'),
                         ('personal.project', 'personal_gitlab')]:
        identity = contract['identities'][role]
        check(prefix + '.id', identity['id'])
        check(prefix + ('.full_name' if role == 'github' else '.path_with_namespace'), identity['path'])
        check(prefix + '.default_branch', 'main')
    staging = row['desired'] in {'frozen', 'github-validation'}
    native_custody = staging and row['activated']['profile'] == 'github-owned'
    check('github.actions.enabled', row['desired'] in {'github-owned', 'github-validation'})
    for provider in ('canonical', 'personal'):
        check(provider + '.project.builds_access_level', 'disabled')
        for key in ('jobs_enabled', 'shared_runners_enabled', 'group_runners_enabled', 'auto_devops_enabled'):
            check(provider + '.project.' + key, False)
        check(provider + '.main.allow_force_push', False)
        check(provider + '.main.unprotect_access_levels', [])
        for operation in ('push', 'merge'):
            dormant_key = legacy['personal_mirror']['deploy_key_id'] if staging and not native_custody and provider == 'personal' and operation == 'push' else None
            check(provider + '.main.' + operation + '_access_levels',
                  [{'access_level': 40 if dormant_key else 0, 'user_id': None,
                    'group_id': None, 'deploy_key_id': dormant_key}])
    if staging and not native_custody:
        check('personal.deploy_key.id', legacy['personal_mirror']['deploy_key_id'])
        check('personal.deploy_key.can_push', False)
    # Protected environments become unreadable once CI is disabled. Preserve
    # their complete real grant IDs and roles from before the runtime fence;
    # an unavailable live surface cannot be represented as a zero-role grant.
    from scripts.governance.transition.gitlab import runtime
    canonical = observed.get('canonical', {})
    for key in ('retained_runtime', 'drained_queue'):
        if key not in canonical: unavailable.append('canonical.' + key)
    if (all(key in canonical for key in ('project', 'retained_runtime', 'drained_queue'))
            and isinstance(canonical['project'], dict) and {'id', 'path_with_namespace', 'default_branch',
                *runtime.CI_FIELDS} <= set(canonical['project'])):
        try:
            runtime.closed_custody(contract['identities']['gitlab']['id'], canonical['project'],
                                   retained=canonical['retained_runtime'])
            runtime.quiet_queue(canonical['drained_queue'])
        except (ValueError, KeyError, TypeError):
            differences.append({'field': 'canonical.runtime_custody',
                                'expected': 'complete retained pre-disable grants and drained queue',
                                'actual': 'invalid or contradictory retained runtime custody'})
    check('canonical.environment.status', 'unavailable')
    if isinstance(canonical.get('environment'), dict) and 'deploy_access_levels' in canonical['environment']:
        differences.append({'field': 'canonical.environment', 'expected': 'unavailable while CI is disabled',
                            'actual': 'fresh grants asserted after runtime disable'})
    selector = {'ref_name': {'include': ['~DEFAULT_BRANCH'], 'exclude': []}}
    for field, expected in {'id': legacy['github_mirror']['history_ruleset_id'], 'target': 'branch',
                            'enforcement': 'active', 'bypass_actors': [], 'conditions': selector,
                            'rules': [{'type': 'deletion'}, {'type': 'non_fast_forward'}]}.items():
        check('github.history_guard.' + field, expected)
    if staging:
        retained_id = legacy['github_mirror']['admission_ruleset_id']
        if native_custody:
            from scripts.governance.transition.github.admission import image, equivalent
            custody = observed.get('retained_custody')
            native = custody.get('native_policy') if isinstance(custody, dict) else None
            retained_id = None
            if native is None:
                unavailable.append('retained_custody.native_policy')
            else:
                try:
                    image(native, 'bijux/' + name)
                    if (native['id'] in {legacy['github_mirror']['admission_ruleset_id'], legacy['github_mirror']['history_ruleset_id']}
                            or native['bypass_actors'] != [] or len(native['rules']) != 2
                            or not all(isinstance(value, dict) for value in native['rules'])
                            or {value.get('type') for value in native['rules']} != {'pull_request', 'required_status_checks'}):
                        raise ValueError('Retained native custody differs')
                    retained_id = native['id']
                    github = observed.get('github')
                    frozen = github.get('freeze_guard') if isinstance(github, dict) else None
                    image(frozen, 'bijux/' + name)
                    if not equivalent(frozen, {**native, 'bypass_actors': [], 'rules': [{'type': 'update'}]}):
                        raise ValueError('Frozen native policy changed retained identity or fields')
                except (ValueError, KeyError, TypeError):
                    differences.append({'field': 'github.freeze_guard', 'expected': 'same positively retained native policy identity',
                                        'actual': 'invalid or contradictory native freeze custody'})
        fields = {'target': 'branch', 'enforcement': 'active', 'bypass_actors': [],
                  'conditions': selector, 'rules': [{'type': 'update'}]}
        if retained_id is not None: fields['id'] = retained_id
        for field, expected in fields.items(): check('github.freeze_guard.' + field, expected)
    if not staging or native_custody:
        github = observed.get('github')
        github = github if isinstance(github, dict) else {}
        pages = github.get('ruleset_pages')
        complete = (isinstance(pages, list) and 0 < len(pages) <= 10
                    and all(isinstance(page, list) and len(page) == 100 for page in pages[:-1])
                    and isinstance(pages[-1], list) and len(pages[-1]) < 100)
        population = [rule for page in pages for rule in page] if complete else []
        if (not complete or any(not isinstance(rule, dict) or type(rule.get('id')) is not int
                                or rule['id'] <= 0 for rule in population)
                or len({rule['id'] for rule in population}) != len(population)):
            unavailable.append('github.ruleset_pages')
        else:
            identifiers = {rule['id'] for rule in population}
            if legacy['github_mirror']['admission_ruleset_id'] in identifiers:
                differences.append({'field': 'github.ruleset_pages', 'expected': 'old publisher admission retired',
                                    'actual': 'old publisher admission remains'})
            for role in ('history_guard', 'freeze_guard' if staging else 'main_policy'):
                detail = github.get(role)
                if isinstance(detail, dict) and detail.get('id') not in identifiers:
                    differences.append({'field': 'github.ruleset_pages', 'expected': 'complete detailed policy custody',
                                        'actual': role + ' is absent from census'})
        if not staging:
            main = github.get('main_policy')
            if not isinstance(main, dict):
                unavailable.append('github.main_policy')
            elif any(key not in main for key in ('id', 'source', 'source_type', 'rules', 'bypass_actors', 'conditions', 'enforcement', 'name', 'target')):
                unavailable.extend('github.main_policy.' + key for key in ('id', 'source', 'source_type', 'rules', 'bypass_actors', 'conditions', 'enforcement', 'name', 'target') if key not in main)
            else:
                identifier = main['id']
                if (type(identifier) is not int or identifier <= 0
                        or identifier == legacy['github_mirror']['history_ruleset_id']):
                    differences.append({'field': 'github.main_policy.id',
                                        'expected': 'positive integer distinct from the retained history guard',
                                        'actual': identifier})
                check('github.main_policy.source', 'bijux/' + name)
                check('github.main_policy.source_type', 'Repository')
                differences.extend({'field': 'github.main_policy', 'expected': 'exact native policy', 'actual': message}
                                   for message in ruleset_mismatches(name, contract['profiles']['github-owned']['required_contexts'], main))
    if row['desired'] == 'github-validation':
        from scripts.governance.transition.github import validation, events
        github = observed.get('github', {})
        required = {'actions', 'workflow_permissions', 'workflows', 'validation_source', 'source_revision', 'action_policies'}
        absent = required - set(github)
        unavailable.extend('github.' + key for key in absent)
        if not absent:
            try:
                current = validation.state('bijux/' + name, {key: github[key] for key in (
                    'actions', 'workflow_permissions', 'workflows', 'validation_source')})
                policies = events.catalogue(github['action_policies'], 'bijux/' + name)
                review = [value for value in policies if value.get('name') == events.NAME]
                if len(review) != 1: raise ValueError('Exact review event policy is unavailable')
                events.image(review[0], 'bijux/' + name, events.body('bijux/' + name))
                if current['workflow_permissions'] != validation.RIGHTS or current['validation_source']['revision'] != github['source_revision']:
                    raise ValueError('Validation permission or source readback differs')
                allowed = {path for path, value in current['validation_source']['files'].items()
                           if value['execution'] == 'validation-only'}
                actual = {value['path']: value['state'] for value in current['workflows']}
                if not allowed <= set(actual) or any(actual[path] != 'active' for path in allowed) or any(
                        value['state'] == 'active' for value in current['workflows'] if value['path'] not in allowed):
                    raise ValueError('Historical writer execution is not quarantined')
            except (ValueError, KeyError, TypeError):
                differences.append({'field': 'github.validation', 'expected': 'accepted read-only roots and quarantined writers',
                                    'actual': 'invalid or contradictory validation staging'})
    return {'repository': name, 'profile': row['desired'], 'generation': view.data()['generation'],
            'standard': view.data()['standard'], 'status': 'drift' if differences else 'unavailable' if unavailable else 'matched',
            'differences': differences, 'unavailable': sorted(set(unavailable)), 'declaration': 'desired',
            'activation': 'not-qualified-by-readback', 'remote_writes': False, 'application_ready': False}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--repository", required=True, choices=["bijux-std", "bijux-iac"]
    )
    parser.add_argument("--snapshot", required=True, type=Path)
    parser.add_argument("--transition", type=Path, help="compare an explicit prospective foundation profile")
    args = parser.parse_args()
    policy = load_governance()
    validate_governance(policy)
    with args.snapshot.open('rb') as stream:
        snapshot = strict_json(stream.read(1024 * 1024 + 1))
    transition = None
    if args.transition:
        from scripts.inventory.foundation_transition import load_transition, transition_view
        transition = transition_view(load_transition(args.transition))
    result = reconcile(args.repository, snapshot, policy=policy, transition=transition)
    output = ROOT / "artifacts/authority-governance"
    output.mkdir(parents=True, exist_ok=True)
    (output / (args.repository + "-reconciliation.json")).write_text(
        json.dumps(result, indent=2) + "\n"
    )
    print(json.dumps(result, indent=2))
    if result["status"] != "matched":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
