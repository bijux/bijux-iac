from __future__ import annotations

import unittest
from unittest.mock import patch

from scripts.execution import application


class ReviewedApplicationTests(unittest.TestCase):
    def test_fresh_preflight_alone_cannot_authorize_application(self):
        receipt = {"transport": "github-api", "settings": {}, "ruleset_before_images": {},
                   "ruleset_plan": [], "completed": []}
        with patch.object(application, "require_governance_main"), \
                patch.object(application, "verify_receipt"), \
                patch.object(application, "validated_inventory", return_value={"repositories": []}), \
                patch.object(application, "settings_plan", return_value={}), \
                patch.object(application, "require_ruleset_snapshot"), \
                patch.object(application, "write_receipt"), \
                patch.object(application, "audit", return_value=[]), \
                patch.object(application, "apply_api_operation") as writes:
            with self.assertRaisesRegex(ValueError, "explicit prior review"):
                application.apply(receipt)
        writes.assert_not_called()

    def test_changed_prior_review_refuses_even_when_fresh_preflight_succeeds(self):
        from scripts.execution.decision_binding import create_review, canonical_digest
        from tests.execution.test_decision_binding import planned, SOURCE
        from contextlib import ExitStack
        fresh = planned()
        fresh.update(settings={}, ruleset_before_images={}, ruleset_plan=[])
        prior = create_review({**fresh, 'ruleset_before_images': {'bijux-canon': {'id': 99}}}, SOURCE)
        with ExitStack() as stack:
            for name, value in [('require_governance_main', None), ('verify_receipt', None),
                                ('validated_inventory', {'repositories': []}), ('settings_plan', {}),
                                ('require_ruleset_snapshot', None), ('write_receipt', None), ('audit', [])]:
                stack.enter_context(patch.object(application, name, return_value=value))
            stack.enter_context(patch.object(application, 'read_review_artifact', create=True,
                                            return_value=(prior, {'source': SOURCE, 'artifact_id': 33})))
            writes = stack.enter_context(patch.object(application, 'apply_api_operation'))
            with self.assertRaisesRegex(ValueError, 'new reviewed decision'):
                application.apply(fresh, reviewed_run='101', reviewed_attempt='1', reviewed_digest=canonical_digest(prior))
            writes.assert_not_called()

    def test_terraform_batch_application_refuses_despite_an_explicit_matching_review(self):
        from scripts.execution.decision_binding import create_review, canonical_digest
        from tests.execution.test_decision_binding import planned, SOURCE
        from contextlib import ExitStack
        fresh = {**planned(), 'transport': 'terraform', 'settings': {}, 'ruleset_before_images': {}, 'ruleset_plan': []}
        prior = create_review(fresh, SOURCE)
        with ExitStack() as stack:
            for name, value in [('require_governance_main', None), ('verify_receipt', None),
                                ('validated_inventory', {'repositories': []}), ('settings_plan', {}),
                                ('require_ruleset_snapshot', None), ('write_receipt', None), ('audit', [])]:
                stack.enter_context(patch.object(application, name, return_value=value))
            stack.enter_context(patch.object(application, 'read_review_artifact', create=True,
                                            return_value=(prior, {'source': SOURCE, 'artifact_id': 33})))
            writes = stack.enter_context(patch.object(application, 'terraform'))
            with self.assertRaisesRegex(ValueError, 'per-target freshness'):
                application.apply(fresh, reviewed_run='101', reviewed_attempt='1', reviewed_digest=canonical_digest(prior))
            writes.assert_not_called()
