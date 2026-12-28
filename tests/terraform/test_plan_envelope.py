"""Contradictory exports cannot qualify complete source-owned protection."""
import copy
import unittest
from scripts.inventory.repositories import load_inventory
from scripts.terraform.plans import validate_ruleset_plan, validate_ruleset_changes, load_ruleset_plan
from tests.terraform.plan_fixtures import plan, operation


class PlanEnvelopeTests(unittest.TestCase):
    def setUp(self):
        self.inventory = load_inventory();self.plan = plan(self.inventory)

    def test_incomplete_errored_malformed_and_older_unavailable_exports_refuse(self):
        for change in ({'complete': False}, {'errored': True}, {'complete': 1}, {'errored': 0},
                       {'applyable': 0}, {'format_version': '2.0'}, {'format_version': True}):
            body = {**copy.deepcopy(self.plan), **change}
            with self.subTest(change=change), self.assertRaises(ValueError):
                validate_ruleset_plan(body, self.inventory)
        for key in ('complete', 'errored', 'applyable', 'format_version'):
            body = copy.deepcopy(self.plan);body['format_version'] = '1.0';body.pop(key)
            with self.subTest(missing=key), self.assertRaises(ValueError):
                validate_ruleset_plan(body, self.inventory)

    def test_supported_minor_formats_with_complete_flags_and_omitted_unchanged_resources(self):
        for version in ('1.0', '1.1', '1.2', '1.99'):
            body = {**copy.deepcopy(self.plan), 'format_version': version}
            validate_ruleset_plan(body, self.inventory)

    def test_noop_cannot_disguise_a_changed_enforcement_or_json_scalar(self):
        for change in ('enforcement', 'boolean'):
            body = copy.deepcopy(self.plan);current = operation(body)
            if change == 'enforcement':current['after']['enforcement'] = 'disabled'
            else:current['after']['rules'][0]['pull_request'][0]['require_last_push_approval'] = 0
            body['planned_values']['root_module']['resources'][0]['values'] = copy.deepcopy(current['after'])
            with self.subTest(change=change), self.assertRaises(ValueError):
                validate_ruleset_plan(body, self.inventory)
            row = body['resource_changes'][0]
            with self.assertRaises(ValueError):
                validate_ruleset_changes([row], {row['address']: current['after']['repository']})

    def test_unknown_critical_controls_and_changed_top_level_bypass_refuse(self):
        markers = [{'enforcement': True}, {'conditions': [{'ref_name': [{'include': True}]}]},
                   {'rules': [{'pull_request': [{'required_approving_review_count': True}]}]},
                   {'bypass_actors': True}, {'rules': [{'required_status_checks': [{'required_check': [{'integration_id': True}]}]}]}]
        for marker in markers:
            body = copy.deepcopy(self.plan);current = operation(body, ('update',));current['after_unknown'] = marker
            with self.subTest(marker=marker), self.assertRaises(ValueError):
                validate_ruleset_plan(body, self.inventory)
            row = body['resource_changes'][0]
            with self.assertRaises(ValueError):
                validate_ruleset_changes([row], {row['address']: current['after']['repository']})
        body = copy.deepcopy(self.plan);current = operation(body, ('update',))
        current['after']['bypass_actors'] = [{'actor_type': 'Integration', 'actor_id': 42, 'bypass_mode': 'always'}]
        body['planned_values']['root_module']['resources'][0]['values'] = copy.deepcopy(current['after'])
        with self.assertRaises(ValueError):validate_ruleset_plan(body, self.inventory)
        row = body['resource_changes'][0]
        with self.assertRaises(ValueError):
            validate_ruleset_changes([row], {row['address']: current['after']['repository']})

    def test_complete_known_policy_is_required_even_without_an_explicit_operation(self):
        for field in ('name', 'target', 'enforcement', 'conditions', 'rules', 'bypass_actors'):
            body = copy.deepcopy(self.plan)
            for source in (body['planned_values'], body['prior_state']['values']):
                source['root_module']['resources'][0]['values'].pop(field)
            with self.subTest(field=field), self.assertRaises(ValueError):
                validate_ruleset_plan(body, self.inventory)

    def test_computed_metadata_and_explicit_reviewed_count_update_remain_supported(self):
        body = copy.deepcopy(self.plan);current = operation(body, ('create',))
        created = body['resource_changes'][0]['address']
        body['prior_state']['values']['root_module']['resources'] = [row for row in body['prior_state']['values']['root_module']['resources'] if row['address'] != created]
        for key in ('id', 'node_id', 'etag', 'ruleset_id'):
            current['after'][key] = None;current['after_unknown'][key] = True
        body['planned_values']['root_module']['resources'][0]['values'] = copy.deepcopy(current['after'])
        validate_ruleset_plan(body, self.inventory)
        body = copy.deepcopy(self.plan);current = operation(body)
        current['before']['etag'] = 'old';current['after']['etag'] = 'fresh'
        body['planned_values']['root_module']['resources'][0]['values'] = copy.deepcopy(current['after'])
        validate_ruleset_plan(body, self.inventory)
        inv = copy.deepcopy(self.inventory);name = body['planned_values']['root_module']['resources'][0]['values']['repository']
        row = next(row for row in inv['repositories'] if row['name'] == name)
        row['governance']['branch_protection']['required_approving_review_count'] = 1
        current['actions'] = ['update'];body['applyable'] = True
        current['after']['rules'][0]['pull_request'][0]['required_approving_review_count'] = 1
        body['planned_values']['root_module']['resources'][0]['values'] = copy.deepcopy(current['after'])
        validate_ruleset_plan(body, inv)

    def test_unapplyable_export_cannot_advertise_a_mutating_operation(self):
        body = copy.deepcopy(self.plan);operation(body, ('update',));body['applyable'] = False
        with self.assertRaises(ValueError):validate_ruleset_plan(body, self.inventory)

    def test_real_json_loader_refuses_duplicate_members_and_nonfinite_values(self):
        import json
        valid = json.dumps(self.plan)
        self.assertEqual(load_ruleset_plan(valid, self.inventory), self.plan)
        for body in ('{"format_version":"1.0","format_version":"1.2"}', valid.replace('"active"', 'NaN', 1)):
            with self.subTest(body=body[:80]), self.assertRaises(ValueError):
                load_ruleset_plan(body, self.inventory)

    def test_noop_and_omitted_operations_preserve_unowned_fields(self):
        for explicit in (False, True):
            body = copy.deepcopy(self.plan)
            prior = body['prior_state']['values']['root_module']['resources'][0]['values']
            prior['unowned_control'] = False
            after = body['planned_values']['root_module']['resources'][0]['values']
            after['unowned_control'] = 0
            if explicit:
                change = operation(body)
                change['before']['unowned_control'] = False
            with self.subTest(explicit=explicit), self.assertRaises(ValueError):
                validate_ruleset_plan(body, self.inventory)

    def test_bypass_addition_and_removal_are_both_outside_the_supported_scope(self):
        actor = {'actor_type': 'Integration', 'actor_id': 42, 'bypass_mode': 'always'}
        for before, after in (([], [actor]), ([actor], [])):
            body = copy.deepcopy(self.plan);change = operation(body, ('update',))
            change['before']['bypass_actors'] = before
            change['after']['bypass_actors'] = after
            body['planned_values']['root_module']['resources'][0]['values'] = copy.deepcopy(change['after'])
            with self.subTest(before=before, after=after), self.assertRaises(ValueError):
                validate_ruleset_plan(body, self.inventory)
