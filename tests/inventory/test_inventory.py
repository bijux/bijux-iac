from __future__ import annotations

import unittest

from scripts.inventory.repositories import ROOT, FAMILY_REPOSITORIES, load_inventory, merged_repository_settings
from scripts.terraform.render import render_payload


class InventoryContractTests(unittest.TestCase):
    def setUp(self) -> None:
        self.inventory = load_inventory()
        self.repositories = {
            repository["name"]: repository
            for repository in self.inventory["repositories"]
        }

    def test_inventory_covers_the_complete_bijux_family(self) -> None:
        self.assertEqual(set(self.repositories), set(FAMILY_REPOSITORIES))
        self.assertEqual(len(self.repositories), 13)
        for name, row in self.repositories.items():
            self.assertEqual(FAMILY_REPOSITORIES[name],
                             (row['class'], row['stack'], row['delivery']['documentation'], row['delivery']['packages']))

    def test_standalone_product_is_not_governed(self) -> None:
        for name in ("bijux-ro-crate-node", "bia-ro-crate"):
            with self.subTest(name=name):
                self.assertNotIn(name, self.repositories)
                self.assertNotIn(name, FAMILY_REPOSITORIES)

    def test_inventory_checks_match_accepted_standards_for_every_repository(self) -> None:
        import json
        manifest = json.loads((ROOT / ".github/standards/repo-config.manifest.json").read_text())
        base_ruleset = json.loads((ROOT / ".bijux/shared/bijux-gh/rulesets/main-branch-protection.json").read_text())
        required = next(rule for rule in base_ruleset["rules"] if rule["type"] == "required_status_checks")
        baseline = {check["context"] for check in required["parameters"]["required_status_checks"]}
        standards = {repo["name"]: repo for repo in manifest["repositories"]}
        for name, repository in self.repositories.items():
            with self.subTest(repository=name):
                expected = baseline | {check["context"] for check in standards[name].get("additional_required_status_checks", [])}
                if name in {'bijux-std', 'bijux-iac'}:
                    from scripts.inventory.publication import workflow_policy
                    legacy = workflow_policy().foundation_authority.contract_schema(name, schema=1)
                    expected = set(legacy['profiles']['github-owned']['required_contexts'])
                self.assertEqual(set(repository["governance"]["branch_protection"]["required_status_checks"]), expected)
        self.assertTrue({"iac / contracts", "iac / plan", "iac / governance"}.issubset(
            self.repositories["bijux-iac"]["governance"]["branch_protection"]["required_status_checks"]))

    def test_accepted_signers_do_not_rewrite_the_retained_inventory(self):
        from scripts.inventory.foundation_transition import contracts
        from scripts.validation.github.contracts import profile, SIGNER
        _, declared = contracts()
        for name, total in [('bijux-std', 6), ('bijux-iac', 10)]:
            value = declared[name]
            self.assertEqual(value['schema'], 3)
            self.assertEqual(value['default_profile'], 'github-owned')
            self.assertEqual(len(value['profiles']['github-owned']['required_contexts']), total)
            self.assertEqual(value['profiles']['gitlab-owned']['required_contexts'], ['gitlab / validation'])
            self.assertFalse(any('origin /' in context for context in self.repositories[name][
                'governance']['branch_protection']['required_status_checks']))
        self.assertIn(SIGNER, profile()['required_contexts'])

    def test_missing_unknown_and_redundant_settings_are_rejected(self):
        import copy
        from scripts.inventory.validate import validate_inventory
        for mutate in [lambda repo: repo.pop("settings"),
                       lambda repo: repo.update(unknown_policy=True),
                       lambda repo: repo["settings"].update(has_issues=True),
                       lambda repo: repo["settings"].update(allow_rebase_merge=True)]:
            inventory = copy.deepcopy(self.inventory)
            mutate(inventory["repositories"][0])
            with self.subTest(repository=inventory["repositories"][0]), self.assertRaises(SystemExit):
                validate_inventory(inventory)

    def test_duplicate_json_keys_cannot_hide_inventory_policy(self):
        from unittest.mock import Mock
        path = Mock()
        path.read_text.return_value = '{"settings": {"allow_merge_commit": true, "allow_merge_commit": false}}'
        with self.assertRaisesRegex(ValueError, "duplicate inventory key"):
            load_inventory(path)

    def test_family_features_cannot_be_missing_mistyped_or_disabled(self):
        import copy
        from scripts.inventory.validate import validate_inventory

        for feature in ("has_issues", "has_discussions", "has_projects", "has_wiki"):
            for value in (False, "true", 1):
                inventory = copy.deepcopy(self.inventory)
                inventory["repository_settings_defaults"][feature] = value
                with self.subTest(feature=feature, value=value), self.assertRaises(SystemExit):
                    validate_inventory(inventory)
            inventory = copy.deepcopy(self.inventory)
            del inventory["repository_settings_defaults"][feature]
            with self.subTest(feature=feature, missing=True), self.assertRaises(SystemExit):
                validate_inventory(inventory)
            inventory = copy.deepcopy(self.inventory)
            inventory["repositories"][0]["settings"][feature] = False
            with self.subTest(feature=feature, override=False), self.assertRaises(SystemExit):
                validate_inventory(inventory)

    def test_disabled_legacy_and_boolean_review_inventory_are_rejected(self):
        import copy
        from scripts.inventory.validate import validate_inventory
        for changes in ({"enabled": False}, {"engine": "branch_protection", "required_status_checks": []},
                        {"required_approving_review_count": False}):
            with self.subTest(changes=changes):
                inventory = copy.deepcopy(load_inventory())
                inventory["repositories"][0]["governance"]["branch_protection"].update(changes)
                with self.assertRaises(SystemExit):
                    validate_inventory(inventory)

    def test_required_check_names_refuse_padding_and_control_characters(self):
        import copy
        from scripts.inventory.validate import validate_inventory
        for value in ('', ' ', ' policy', 'policy ', 'policy\tname', 'policy\nname', 'policy\x7fname', 'policy\x85name'):
            inventory = copy.deepcopy(self.inventory)
            inventory['repositories'][0]['governance']['branch_protection']['required_status_checks'].append(value)
            with self.subTest(value=repr(value)), self.assertRaisesRegex(SystemExit, 'unpadded'):
                validate_inventory(inventory)
        inventory = copy.deepcopy(self.inventory)
        inventory['repositories'][0]['governance']['branch_protection']['required_status_checks'].append('quality / valid check')
        validate_inventory(inventory)


    def test_delivery_is_declared_once_with_closed_state_semantics(self) -> None:
        for repository in self.repositories.values():
            self.assertEqual(set(repository['delivery']), {'documentation', 'packages'})
            self.assertLessEqual(set(repository['delivery'].values()), {'not-applicable', 'planned', 'published'})

    def test_merged_branches_are_deleted_for_every_repository(self) -> None:
        for name, repository in self.repositories.items():
            settings = merged_repository_settings(self.inventory, repository)
            self.assertIs(settings["delete_branch_on_merge"], True, name)

    def test_ruleset_render_covers_every_family_repository(self) -> None:
        payload = render_payload()
        self.assertEqual(
            set(payload["ruleset_repositories"]),
            set(FAMILY_REPOSITORIES) - {"bijux-std", "bijux-iac"},
        )
        self.assertEqual(
            set(payload["ruleset_required_status_checks"]),
            set(FAMILY_REPOSITORIES) - {"bijux-std", "bijux-iac"},
        )


if __name__ == "__main__":
    unittest.main()
