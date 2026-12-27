from __future__ import annotations

import copy
import hashlib
import json
import unittest

from scripts.execution import decision_binding as binding


NOW = 1800000000
SOURCE = {"repository": "bijux/bijux-iac", "workflow": ".github/workflows/github-governance-apply.yml",
          "run_id": 101, "attempt": 1, "sha": "a" * 40}


def planned():
    return {"status": "planned", "privileged": True, "commit": "a" * 40,
            "input_digests": {"inventory": "b" * 64}, "transport": "github-api",
            "api_version": "2022-11-28", "settings": {}, "ruleset_before_images": {"bijux-canon": {"id": 7}},
            "ruleset_plan": [{"repository": "bijux-canon", "actions": ["update"], "body": {"rules": []}}],
            "plan_digest": "c" * 64, "producer_evidence": {"diagnostics": "not a decision"}}


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


class DecisionBindingTests(unittest.TestCase):
    def test_same_semantics_accept_a_fresh_plan_with_different_private_bytes(self):
        receipt = planned()
        review = binding.create_review(receipt, SOURCE, now=NOW)
        fresh = copy.deepcopy(receipt)
        fresh["plan_digest"] = "d" * 64
        fresh["producer_evidence"] = {"diagnostics": "fresh observations"}
        binding.bind_review(fresh, review, digest(review), SOURCE, now=NOW + 60)
        self.assertEqual(fresh["reviewed_decision"]["digest"], digest(review))
        self.assertNotIn("plan_digest", review["decision"])
        self.assertNotIn("terraform_workspace", review["decision"])

    def test_changed_scope_baseline_source_or_input_requires_a_new_decision(self):
        receipt = planned()
        review = binding.create_review(receipt, SOURCE, now=NOW)
        for field, changed in [("settings", {"bijux-canon": {"before": False}}),
                               ("ruleset_before_images", {"bijux-canon": {"id": 8}}),
                               ("ruleset_plan", []), ("commit", "e" * 40),
                               ("input_digests", {"inventory": "e" * 64}),
                               ("transport", "terraform"), ("api_version", "unrecognized")]:
            with self.subTest(field=field):
                fresh = copy.deepcopy(receipt)
                fresh[field] = changed
                with self.assertRaisesRegex(ValueError, "new reviewed decision"):
                    binding.bind_review(fresh, review, digest(review), SOURCE, now=NOW + 1)

    def test_tampering_foreign_source_expiry_future_and_missing_review_refuse(self):
        receipt = planned()
        review = binding.create_review(receipt, SOURCE, now=NOW)
        foreign = {**SOURCE, "run_id": 102}
        for descriptor, supplied, source, time in [
                (review, "f" * 64, SOURCE, NOW),
                ({**review, "expires_at": NOW + 999999}, digest(review), SOURCE, NOW),
                (review, digest(review), foreign, NOW),
                (review, digest(review), SOURCE, NOW + 86400),
                (review, digest(review), SOURCE, NOW - 1),
                ({}, "", SOURCE, NOW)]:
            with self.subTest(time=time, source=source, supplied=supplied):
                with self.assertRaises(ValueError):
                    binding.bind_review(copy.deepcopy(receipt), descriptor, supplied, source, now=time)

    def test_unprivileged_or_incomplete_preflight_cannot_publish_a_decision(self):
        for changed in [{"status": "preflight-failed"}, {"privileged": False}, {"ruleset_before_images": None}]:
            with self.subTest(changed=changed):
                with self.assertRaises(ValueError):
                    binding.create_review({**planned(), **changed}, SOURCE, now=NOW)
