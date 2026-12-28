from __future__ import annotations

import copy
import unittest

from scripts.inventory.repositories import load_inventory
from scripts.terraform.plans import (
    OWNED_PARAMETERS, expected_ruleset_repositories, require_representable_rulesets,
    validate_ruleset_changes, validate_ruleset_plan,
)

from tests.terraform.plan_fixtures import EXPORT, values as plan_values

ADDRESS = 'github_repository_ruleset.main["bijux-canon"]'
EXPECTED = {ADDRESS: "bijux-canon"}


def resource(before, after, actions=None):
    return {"mode": "managed", "type": "github_repository_ruleset", "name": "main", "address": ADDRESS,
            "change": {"actions": actions or ["update"], "before": {"repository": "bijux-canon", "rules": [before]},
                       "after": {"repository": "bijux-canon", "rules": [after]}, "after_unknown": {}}}


class RulesetPlanCustodyTests(unittest.TestCase):
    def schema(self):
        rules = {"attributes": {"deletion": {}, "non_fast_forward": {}},
                 "block_types": {name: {"block": {"attributes": {key: {} for key in parameters}}}
                                 for name, parameters in OWNED_PARAMETERS.items()}}
        return {"provider_schemas": {"registry.terraform.io/integrations/github": {"resource_schemas": {
            "github_repository_ruleset": {"block": {"block_types": {"rules": {"block": rules}}}}}}}}

    def test_actual_api_only_parameter_refuses_privileged_application(self):
        snapshots = {"bijux-canon": {"rules": [{"type": "pull_request", "parameters": {
            "required_approving_review_count": 0, "require_extra_approval_for_unattributed_changes": True}}]}}
        with self.assertRaisesRegex(ValueError, "pull_request.require_extra_approval_for_unattributed_changes"):
            require_representable_rulesets(snapshots, self.schema())

    def test_known_api_names_are_bound_to_actual_provider_schema(self):
        snapshots = {"bijux-canon": {"rules": [{"type": "deletion"}, {"type": "required_status_checks",
                     "parameters": {"required_status_checks": [{"context": "iac / governance", "integration_id": 15368}],
                                    "strict_required_status_checks_policy": True}}]}, "bijux-std": None}
        require_representable_rulesets(snapshots, self.schema())

    def test_missing_schema_unknown_rules_and_unknown_false_parameters_refuse(self):
        for snapshots, schema in [({}, {}), ({"bijux-canon": {"rules": [{"type": "unknown"}]}}, self.schema()),
                                  ({"bijux-canon": {"rules": [{"type": "pull_request", "parameters": {"unknown": False}}]}}, self.schema())]:
            with self.subTest(snapshots=snapshots), self.assertRaises(ValueError):
                require_representable_rulesets(snapshots, schema)

    def test_authored_checks_can_change_without_erasing_unrelated_protection(self):
        before = {"required_status_checks": [{"required_check": [{"context": "policy / github"}]}], "required_signatures": True}
        after = {**before, "required_status_checks": [{"required_check": [{"context": "iac / governance"}]}]}
        validate_ruleset_changes([resource(before, after)], EXPECTED)

    def test_removal_or_change_of_unrelated_protection_refuses(self):
        for before, after in [({"required_signatures": True}, {"required_signatures": False}),
                              ({"required_deployments": [{"environments": ["production"]}]}, {}),
                              ({"creation": False}, {"creation": True})]:
            with self.subTest(before=before), self.assertRaisesRegex(ValueError, "outside the authored"):
                validate_ruleset_changes([resource(before, after)], EXPECTED)

    def test_inactive_optional_provider_representations_are_equivalent(self):
        validate_ruleset_changes([resource({"creation": False, "required_deployments": None},
                                           {"creation": None, "required_deployments": []})], EXPECTED)

    def test_unowned_parameters_inside_authored_rule_cannot_be_erased(self):
        before = {"pull_request": [{"required_approving_review_count": 0,
                                    "require_extra_approval_for_unattributed_changes": True}]}
        after = {"pull_request": [{"required_approving_review_count": 0}]}
        with self.assertRaisesRegex(ValueError, "outside the authored"):
            validate_ruleset_changes([resource(before, after)], EXPECTED)
        after["pull_request"][0]["require_extra_approval_for_unattributed_changes"] = True
        validate_ruleset_changes([resource(before, after)], EXPECTED)

    def test_unknown_unrelated_rule_cannot_authorize_a_saved_plan(self):
        change = resource({}, {})
        change["change"]["after_unknown"] = {"rules": [{"required_signatures": True}]}
        with self.assertRaisesRegex(ValueError, "cannot prove preservation"):
            validate_ruleset_changes([change], EXPECTED)

    def test_duplicate_unowned_destructive_and_malformed_operations_refuse(self):
        valid = resource({}, {})
        for changes in [[valid, copy.deepcopy(valid)], [{**valid, "address": "unowned"}],
                        [resource({}, {}, ["delete", "create"])], [resource({}, {}, ["read"])],
                        [{**valid, "mode": "unknown"}], [None], {}]:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                validate_ruleset_changes(changes, EXPECTED)


class RulesetMembershipTests(unittest.TestCase):
    def setUp(self):
        self.inventory = load_inventory()
        self.expected = expected_ruleset_repositories(self.inventory)
        self.resources = [
            {"address": address, "mode": "managed", "type": "github_repository_ruleset", "name": "main",
             "values": plan_values(next(row for row in self.inventory["repositories"] if row["name"] == name))}
            for address, name in self.expected.items()
        ]
        self.plan = {
            **EXPORT,
            "planned_values": {"root_module": {"resources": copy.deepcopy(self.resources)}},
            "prior_state": {"values": {"root_module": {"resources": copy.deepcopy(self.resources)}}},
            "resource_changes": [],
        }

    def test_complete_unchanged_census_can_omit_resource_operations(self):
        self.assertEqual(len(self.expected), 12)
        self.assertNotIn('github_repository_ruleset.main["bijux-std"]', self.expected)
        validate_ruleset_plan(self.plan, self.inventory)

    def test_explicit_noop_update_and_creation_have_known_unchanged_identity(self):
        for actions in (["no-op"], ["update"], ["create"]):
            with self.subTest(actions=actions):
                plan = copy.deepcopy(self.plan)
                item = self.resources[0]
                after = copy.deepcopy(item["values"])
                before = None if actions == ["create"] else copy.deepcopy(after)
                change = {**item, "change": {"actions": actions, "before": before,
                                             "after": after, "after_unknown": {}}}
                change.pop("values")
                if before is None:
                    plan['prior_state']['values']['root_module']['resources'] = [row for row in plan['prior_state']['values']['root_module']['resources'] if row['address'] != item['address']]
                    change["change"]["after"].update(id=None, node_id=None)
                    change["change"]["after_unknown"] = {"id": True, "node_id": True}
                plan["resource_changes"] = [change]
                plan["applyable"] = actions != ["no-op"]
                validate_ruleset_plan(plan, self.inventory)

    def test_empty_missing_duplicate_and_unowned_census_refuse(self):
        for resources in ([], self.resources[:-1], self.resources + [self.resources[0]],
                          self.resources + [{**self.resources[0], "address": "unowned"}]):
            with self.subTest(resources=len(resources)), self.assertRaises(ValueError):
                plan = copy.deepcopy(self.plan)
                plan["planned_values"]["root_module"]["resources"] = resources
                validate_ruleset_plan(plan, self.inventory)
        for plan in ({}, {"planned_values": {}}, {"planned_values": {"root_module": []}}):
            with self.subTest(plan=plan), self.assertRaises(ValueError):
                validate_ruleset_plan({**EXPORT, **plan}, self.inventory)

    def test_changed_or_missing_omitted_operation_is_not_an_unchanged_plan(self):
        for operation in ("changed", "missing", "no-prior"):
            with self.subTest(operation=operation), self.assertRaises(ValueError):
                plan = copy.deepcopy(self.plan)
                if operation == "changed":
                    plan["prior_state"]["values"]["root_module"]["resources"][0]["values"]["rules"] = []
                elif operation == "missing":
                    plan["prior_state"]["values"]["root_module"]["resources"].pop()
                else:
                    del plan["prior_state"]
                validate_ruleset_plan(plan, self.inventory)

    def test_repository_swaps_unknowns_and_address_disagreement_refuse(self):
        for field in ("census", "before", "after", "unknown", "disagreement"):
            with self.subTest(field=field), self.assertRaises(ValueError):
                plan = copy.deepcopy(self.plan)
                values = {"repository": "bijux-canon", "rules": [{}]}
                plan["planned_values"]["root_module"]["resources"] = [
                    {"address": ADDRESS, "mode": "managed", "type": "github_repository_ruleset", "name": "main", "values": values}
                ]
                change = resource({}, {})
                if field == "census":
                    values["repository"] = "bijux-core"
                elif field in {"before", "after"}:
                    change["change"][field]["repository"] = "bijux-core"
                elif field == "unknown":
                    change["change"]["after_unknown"]["repository"] = True
                else:
                    values["rules"] = [{"deletion": True}]
                plan["resource_changes"] = [change]
                plan["applyable"] = True
                validate_ruleset_plan(plan, {"repositories": [{"name": "bijux-canon"}]})

    def test_empty_or_duplicate_inventory_and_hidden_child_resources_refuse(self):
        for inventory in ({"repositories": []}, {"repositories": [{"name": "bijux-canon"}] * 2}):
            with self.subTest(inventory=inventory), self.assertRaises(ValueError):
                validate_ruleset_plan(self.plan, inventory)
        plan = copy.deepcopy(self.plan)
        plan["planned_values"]["root_module"]["child_modules"] = [{"resources": [self.resources[0]]}]
        with self.assertRaises(ValueError):
            validate_ruleset_plan(plan, self.inventory)

    def test_malformed_repository_identity_refuses_with_a_validation_error(self):
        for identity in (None, True, [], {}, 42):
            with self.subTest(identity=identity), self.assertRaises(ValueError):
                change = resource({}, {})
                change["change"]["after"]["repository"] = identity
                validate_ruleset_changes([change], EXPECTED)
