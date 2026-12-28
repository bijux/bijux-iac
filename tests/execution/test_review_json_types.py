"""JSON decision types remain bound across actual preflight and review entrypoints."""
from __future__ import annotations

import copy
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts.execution import application, decision_binding as binding, workflow_review
from tests.execution.test_decision_binding import NOW, SOURCE, planned
from tests.github.test_ruleset_transport import before_image, inventory


class ReviewJsonTypesTests(unittest.TestCase):
    def test_nested_boolean_number_changes_refuse_in_objects_and_arrays(self):
        for original, changed in [(False, 0), (True, 1), (0, False), (1, True),
                                  (False, 0.0), (True, 1.0)]:
            for field in ('settings', 'ruleset_before_images', 'ruleset_plan'):
                with self.subTest(original=original, changed=changed, field=field):
                    receipt = planned()
                    nested = {'outer': [{'value': original}]}
                    receipt[field] = [nested] if field == 'ruleset_plan' else {'bijux-canon': nested}
                    review = binding.create_review(receipt, SOURCE, now=NOW)
                    fresh = copy.deepcopy(receipt)
                    target = fresh[field][0] if field == 'ruleset_plan' else fresh[field]['bijux-canon']
                    target['outer'][0]['value'] = changed
                    with self.assertRaisesRegex(ValueError, 'new reviewed decision'):
                        binding.bind_review(fresh, review, binding.canonical_digest(review), SOURCE, now=NOW + 1)
                    self.assertNotIn('reviewed_decision', fresh)

    def test_reordered_objects_and_equal_finite_numbers_keep_their_semantics(self):
        receipt = planned()
        receipt['settings'] = {'bijux-canon': {'count': 1, 'nested': [None, False, 'text', {'zero': 0}]}}
        review = binding.create_review(receipt, SOURCE, now=NOW)
        fresh = copy.deepcopy(receipt)
        fresh['settings'] = {'bijux-canon': {'nested': [None, False, 'text', {'zero': -0.0}], 'count': 1.0}}
        binding.bind_review(fresh, review, binding.canonical_digest(review), SOURCE, now=NOW + 1)
        self.assertIn('reviewed_decision', fresh)

    def test_review_source_keeps_exact_integer_identity_types(self):
        for field, value in [('attempt', True), ('attempt', 1.0), ('run_id', 101.0)]:
            with self.subTest(field=field, value=value):
                receipt = planned()
                review = binding.create_review(receipt, SOURCE, now=NOW)
                review['source'][field] = value
                with self.assertRaisesRegex(ValueError, 'source identity'):
                    binding.bind_review(receipt, review, binding.canonical_digest(review), SOURCE, now=NOW + 1)

    def test_malformed_values_are_refused_before_publishing_or_binding(self):
        cyclic = []; cyclic.append(cyclic)
        for malformed in [(1, 2), {1: 'non-string key'}, {1, 2}, float('nan'), float('inf'), object(), cyclic]:
            with self.subTest(kind=type(malformed).__name__):
                receipt = planned(); receipt['settings'] = {'bijux-canon': {'nested': malformed}}
                with self.assertRaisesRegex(ValueError, 'JSON'):
                    binding.create_review(receipt, SOURCE, now=NOW)
                prior = binding.create_review(planned(), SOURCE, now=NOW)
                with self.assertRaisesRegex(ValueError, 'JSON'):
                    binding.bind_review(receipt, prior, binding.canonical_digest(prior), SOURCE, now=NOW + 1)


class PreflightReviewTypesTests(unittest.TestCase):
    def test_actual_preflight_publication_and_apply_preserve_typed_review_scope(self):
        for case in ('valid', 'reordered', 'equal-number', 'false-to-zero', 'true-to-one', 'expired', 'changed-source'):
            with self.subTest(case=case), tempfile.TemporaryDirectory(dir=application.ROOT / 'artifacts') as directory, ExitStack() as stack:
                root = Path(directory); event = root / 'event.json'
                event.write_text(json.dumps({'inputs': {'operation': 'preflight'}}))
                for name, value in [('ARTIFACTS', root), ('API_PLAN', root / 'api-plan.json'),
                                    ('validated_inventory', inventory()), ('require_governance_main', None),
                                    ('require_producers', {'status': 'producers-verified'}), ('git_head', SOURCE['sha']),
                                    ('input_digests', {'inventory': 'b' * 64}),
                                    ('settings_plan', {'bijux-canon': {'before': {}, 'after': {}}}),
                                    ('ruleset_snapshot', {'bijux-canon': before_image()}),
                                    ('require_ruleset_snapshot', None), ('write_receipt', None), ('audit', [])]:
                    if name in {'ARTIFACTS', 'API_PLAN'}:
                        stack.enter_context(patch.object(application, name, value))
                    else:
                        stack.enter_context(patch.object(application, name, return_value=value))
                stack.enter_context(patch.object(application.subprocess, 'run'))
                writes = stack.enter_context(patch.object(application, 'apply_api_operation'))
                stack.enter_context(patch.object(application, 'repository_settings_snapshot', return_value={'before': {}, 'after': {}}))
                stack.enter_context(patch.object(workflow_review, 'ROOT', root))
                stack.enter_context(patch.dict(os.environ, {
                    'GITHUB_EVENT_PATH': str(event), 'GITHUB_REPOSITORY': SOURCE['repository'],
                    'GITHUB_EVENT_NAME': 'workflow_dispatch', 'GITHUB_REF': 'refs/heads/main',
                    'GITHUB_WORKFLOW_REF': SOURCE['repository'] + '/' + SOURCE['workflow'] + '@refs/heads/main',
                    'GITHUB_SHA': SOURCE['sha'], 'GITHUB_RUN_ID': '101', 'GITHUB_RUN_ATTEMPT': '1'}, clear=True))
                receipt = application.preflight(True, 'github-api')
                prior = workflow_review.publish_review(receipt, now=NOW)
                self.assertEqual(json.loads((root / 'artifacts/governance/review.json').read_bytes()), prior)
                fresh = application.preflight(True, 'github-api')
                if case in {'false-to-zero', 'true-to-one', 'equal-number'}:
                    parameters = fresh['ruleset_plan'][0]['body']['rules'][2]['parameters']
                    key = {'false-to-zero': 'require_last_push_approval', 'true-to-one': 'dismiss_stale_reviews_on_push',
                           'equal-number': 'required_approving_review_count'}[case]
                    self.assertIs(type(parameters[key]), bool if case != 'equal-number' else int)
                    parameters[key] = {'false-to-zero': 0, 'true-to-one': 1, 'equal-number': float(parameters[key])}[case]
                elif case == 'reordered':
                    fresh['ruleset_plan'][0]['body'] = dict(reversed(list(fresh['ruleset_plan'][0]['body'].items())))
                application.API_PLAN.write_text(json.dumps(fresh['ruleset_plan']))
                fresh['plan_digest'] = hashlib.sha256(application.API_PLAN.read_bytes()).hexdigest()
                source = {**SOURCE, 'run_id': 102} if case == 'changed-source' else SOURCE
                stack.enter_context(patch.object(application, 'read_review_artifact', return_value=(prior, {'source': source})))
                stack.enter_context(patch.object(binding.time, 'time', return_value=NOW + (86400 if case == 'expired' else 1)))
                if case in {'valid', 'reordered', 'equal-number'}:
                    application.apply(fresh, reviewed_run='101', reviewed_attempt='1', reviewed_digest=binding.canonical_digest(prior))
                    self.assertEqual(fresh['status'], 'applied')
                    writes.assert_called_once()
                else:
                    with self.assertRaises(ValueError):
                        application.apply(fresh, reviewed_run='101', reviewed_attempt='1', reviewed_digest=binding.canonical_digest(prior))
                    self.assertEqual(fresh['status'], 'review-refused')
                    writes.assert_not_called()
