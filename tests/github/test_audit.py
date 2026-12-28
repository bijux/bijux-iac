from __future__ import annotations

import unittest

from scripts.inventory.repositories import load_inventory
from tests.github.ruleset_fixtures import healthy_ruleset


class RulesetAuditTests(unittest.TestCase):

    def test_feature_audit_reports_every_disabled_missing_and_mistyped_surface(self):
        from scripts.github.audit import compare_settings

        expected = {
            "has_issues": True, "has_discussions": True,
            "has_projects": True, "has_wiki": True,
        }
        live = {"has_issues": False, "has_projects": "true", "has_wiki": 1}
        errors = compare_settings("bijux-core", expected, live)
        self.assertEqual(len(errors), 4)
        for feature in expected:
            self.assertTrue(any(feature in error for error in errors), feature)
        self.assertEqual(compare_settings("bijux-core", expected, expected), [])


    def test_bypass_exclusion_and_unenforced_creation_are_rejected_together(self):
        from scripts.github.audit import ruleset_mismatches
        ruleset = healthy_ruleset()
        self.assertEqual(ruleset_mismatches("example", ["example"], ruleset), [])
        ruleset["bypass_actors"] = [{"actor_type": "OrganizationAdmin", "bypass_mode": "always"}]
        ruleset["conditions"]["ref_name"]["exclude"] = ["refs/heads/main"]
        ruleset["rules"][-1]["parameters"]["do_not_enforce_on_create"] = True
        errors = ruleset_mismatches("example", ["example"], ruleset)
        self.assertEqual(len(errors), 3)
        self.assertTrue(any("bypass" in error for error in errors))
        self.assertTrue(any("excluded" in error for error in errors))
        self.assertTrue(any("creation" in error for error in errors))

    def test_unknown_bypass_and_unbound_status_sources_are_not_proof_of_protection(self):
        from scripts.github.audit import ruleset_mismatches
        ruleset = healthy_ruleset()
        del ruleset["bypass_actors"]
        del ruleset["rules"][-1]["parameters"]["required_status_checks"][0]["integration_id"]
        self.assertEqual(len(ruleset_mismatches("example", ["example"], ruleset)), 2)

    def test_audit_continues_after_api_errors_and_collects_every_repository(self):
        from unittest.mock import patch
        from scripts.github.audit import audit
        with patch("scripts.github.audit.gh_api_json", side_effect=ValueError("denied")), \
                patch("scripts.github.audit.list_rulesets", side_effect=ValueError("denied")):
            errors = audit(load_inventory())
        self.assertEqual(len(errors), 2 * (len(load_inventory()["repositories"]) - 2))
        self.assertTrue(any("bijux-pollenomics" in error for error in errors))
        self.assertTrue(any("bijux-gnss" in error for error in errors))


class RulesetAuditIdentityTests(unittest.TestCase):
    def detail(self):
        return {**healthy_ruleset(), "id": 123, "source_type": "Repository",
                "source": "bijux/bijux-canon"}

    def compare(self, detail):
        from unittest.mock import patch
        from scripts.github import audit
        with patch.object(audit, "gh_api_json", return_value=detail) as read, \
                patch.object(audit, "ruleset_mismatches", wraps=audit.ruleset_mismatches) as policy:
            result = audit.compare_ruleset("bijux-canon", ["example"],
                [{"id": 123, "name": "main-branch-protection", "target": "branch"}])
            read.assert_called_once_with("repos/bijux/bijux-canon/rulesets/123")
            return result, policy.call_count

    def test_matching_source_and_ruleset_identity_reaches_policy_comparison(self):
        result, calls = self.compare(self.detail())
        self.assertEqual(result, [])
        self.assertEqual(calls, 1)

    def test_foreign_missing_and_mismatched_identity_never_reaches_policy_comparison(self):
        changes = [{"source": "bijux/bijux-core"}, {"id": 456},
                   {"source_type": "Organization"}, {"name": "another-policy"},
                   {"target": "tag"}, {"id": True}]
        for change in changes:
            with self.subTest(change=change):
                result, calls = self.compare({**self.detail(), **change})
                self.assertEqual(calls, 0)
                self.assertEqual(len(result), 1)
                self.assertIn("identity", result[0])
        for missing in ("source", "source_type", "id"):
            detail = self.detail(); del detail[missing]
            with self.subTest(missing=missing):
                result, calls = self.compare(detail)
                self.assertEqual(calls, 0)
                self.assertIn("identity", result[0])
        result, calls = self.compare(None)
        self.assertEqual(calls, 0)
        self.assertIn("identity", result[0])

    def test_invalid_discovery_identifier_refuses_before_detail_read(self):
        from unittest.mock import patch
        from scripts.github import audit
        for identifier in (0, -1, True, "123", None):
            with self.subTest(identifier=identifier), patch.object(audit, "gh_api_json") as read:
                result = audit.compare_ruleset("bijux-canon", ["example"],
                    [{"id": identifier, "name": "main-branch-protection"}])
                self.assertTrue(result)
                read.assert_not_called()


if __name__ == "__main__":
    unittest.main()
