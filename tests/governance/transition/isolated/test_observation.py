"""Unavailable and drifting fixture surfaces cannot become a safe empty census."""
import copy
import unittest

from scripts.governance.transition.observations import Census
from scripts.governance.transition.isolated import contracts, observation
from tests.governance.transition.isolated.fixtures import Provider


class IsolatedObservationTests(unittest.TestCase):
    def test_both_actual_qualification_identities_preserve_unrelated_source_and_settings(self):
        for repository in contracts.TARGETS:
            provider = Provider(repository); value = observation.observe(Census(provider), repository)
            self.assertEqual(value['repository'], contracts.identity(repository))
            self.assertEqual(value['rulesets'], provider.rulesets)
            self.assertEqual(value['main_sha'], provider.main); self.assertEqual(value['branch_sha'], provider.head)
            self.assertEqual(value['actions'], provider.actions); self.assertEqual(value['workflows'], provider.workflows)
            self.assertFalse(value['production_authority'])
            self.assertEqual(sum(path == provider.prefix for _, path in provider.calls), 2)

    def test_actual_production_namespace_or_numeric_owner_substitution_refuses(self):
        with self.assertRaises(ValueError): observation.observe(Census(Provider()), 'bijux/bijux-std')
        for mutation in ('id', 'owner', 'private', 'default_branch'):
            provider = Provider()
            provider.metadata[mutation] = {'id': 1} if mutation == 'owner' else 1
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                observation.observe(Census(provider), provider.repository)

    def test_denied_or_missing_required_branch_and_settings_are_unavailable(self):
        for surface in ('/git/ref/heads/' + contracts.BRANCH, '/actions/permissions', '/rulesets/7'):
            for status in (403, 404):
                provider = Provider(); provider.status[surface] = status
                with self.subTest(surface=surface, status=status), self.assertRaises(ValueError):
                    observation.observe(Census(provider), provider.repository)

    def test_changed_branch_main_or_unrelated_ruleset_during_repeated_census_refuses(self):
        for field in ('head', 'main', 'rulesets'):
            provider = Provider(); calls = 0
            def change(path):
                nonlocal calls
                if path == provider.prefix:
                    calls += 1
                    if calls == 2:
                        if field == 'rulesets': provider.rulesets[0]['name'] = 'changed unrelated custody'
                        else: setattr(provider, field, 'c' * 40)
            provider.hook = change
            with self.subTest(field=field), self.assertRaises(ValueError):
                observation.observe(Census(provider), provider.repository)

    def test_inherited_rules_cannot_be_treated_as_owned_rehearsal_policy(self):
        provider = Provider(); provider.rulesets[0]['source_type'] = 'Organization'
        with self.assertRaises(ValueError): observation.observe(Census(provider), provider.repository)

    def test_identical_numeric_detail_id_cannot_borrow_foreign_source_or_summary_identity(self):
        for field, value in (('source', 'bijux/bijux-iac-qualification'), ('source_type', 'Organization'),
                             ('name', 'contradictory detail name')):
            provider = Provider(); original = provider.read_response
            def response(provider_name, path):
                result = original(provider_name, path)
                if path.endswith('/rulesets/7'): result['body'][field] = value
                return result
            provider.read_response = response
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, 'source-owned catalogue'):
                observation.observe(Census(provider), provider.repository)

    def test_owned_rehearsal_image_cannot_cover_main_wildcards_or_other_repositories(self):
        value = {**copy.deepcopy(Provider().rulesets[0]), 'name': contracts.NAMES['history'],
                 'conditions': copy.deepcopy(contracts.CONDITIONS)}
        contracts.image(value, 'bijux/bijux-std-qualification', 'history')
        for conditions in ({'ref_name': {'include': ['~DEFAULT_BRANCH'], 'exclude': []}},
                           {'ref_name': {'include': ['refs/heads/*'], 'exclude': []}},
                           {'ref_name': {'include': [contracts.REF, 'refs/heads/main'], 'exclude': []}}):
            changed = {**value, 'conditions': conditions}
            with self.subTest(conditions=conditions), self.assertRaises(ValueError):
                contracts.image(changed, 'bijux/bijux-std-qualification', 'history')

    def test_archived_disabled_or_unavailable_execution_state_refuses_before_census(self):
        for field in ('archived', 'disabled'):
            for state in (True, None):
                provider = Provider();provider.metadata.update(archived=False, disabled=False)
                if state is None:provider.metadata.pop(field)
                else:provider.metadata[field] = state
                with self.subTest(field=field, state=state), self.assertRaises(ValueError):
                    observation.observe(Census(provider), provider.repository)
