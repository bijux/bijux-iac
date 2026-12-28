"""Staged declarations preserve legacy authority and never certify activation."""
import copy
import unittest
from unittest.mock import patch
from pathlib import Path
import shutil
import tempfile
import json

from scripts.inventory.repositories import load_inventory
from tests.terraform.plan_fixtures import EXPORT, values as plan_values
from scripts.inventory.foundation_transition import load_transition, transition_view
from scripts.inventory.roles import github_development_inventory, require_github_development_repository


class FoundationTransitionTests(unittest.TestCase):
    def setUp(self):
        self.document = load_transition()
        # Historical staging controls start before either native transfer.
        for row in self.document['repositories']:
            row['desired'] = 'gitlab-owned'
            row['activated'] = {'profile': 'gitlab-owned', 'generation': 0}
        self.inventory = load_inventory()

    def stages(self, std, iac):
        document = copy.deepcopy(self.document)
        for row, profile in zip(document['repositories'], (std, iac)):
            row['desired'] = profile
        return transition_view(document)

    def test_exact_mixed_provider_rosters_and_unaffected_payloads(self):
        baseline = github_development_inventory(self.inventory)
        for std, iac, added in [('gitlab-owned', 'gitlab-owned', set()),
                               ('github-owned', 'gitlab-owned', {'bijux-std'}),
                               ('github-owned', 'github-owned', {'bijux-std', 'bijux-iac'})]:
            view = self.stages(std, iac)
            projected = github_development_inventory(self.inventory, transition=view)
            self.assertEqual({r['name'] for r in projected['repositories']},
                             {r['name'] for r in baseline['repositories']} | added)
            self.assertEqual([r for r in projected['repositories'] if r['name'] not in added], baseline['repositories'])
            self.assertFalse(view.receipt()['application_ready'])
            self.assertEqual(view.receipt()['provider_writes'], 0)

    def test_frozen_has_no_writer_and_retains_previous_github_membership(self):
        document = copy.deepcopy(self.document)
        row = document['repositories'][0]
        row['desired'] = 'frozen'
        row['activated'] = {'profile': 'github-owned', 'generation': 1}
        view = transition_view(document)
        self.assertIn('bijux-std', view.repositories(self.inventory))
        self.assertEqual(view.profile('bijux-std')['integration_writer'], 'none')
        self.assertEqual(view.profile('bijux-std')['publication_writer'], 'none')
        with self.assertRaises(ValueError):
            require_github_development_repository('bijux-std', transition=view)

    def test_read_only_validation_retains_custody_without_a_writer(self):
        document = copy.deepcopy(self.document)
        row = document['repositories'][0]; row['desired'] = 'github-validation'
        view = transition_view(document)
        self.assertNotIn('bijux-std', view.repositories(self.inventory))
        self.assertEqual(view.profile('bijux-std')['github_execution'], 'read-only')
        self.assertEqual(view.profile('bijux-std')['required_contexts'], [])
        self.assertTrue(all(view.profile('bijux-std')[key] == 'none' for key in (
            'development_owner', 'integration_writer', 'publication_writer')))
        row['activated'] = {'profile': 'github-owned', 'generation': 1}
        view = transition_view(document)
        self.assertIn('bijux-std', view.repositories(self.inventory))
        with self.assertRaises(ValueError):
            require_github_development_repository('bijux-std', transition=view)

    def test_iac_cannot_precede_std(self):
        with self.assertRaisesRegex(ValueError, 'predecessor'):
            self.stages('gitlab-owned', 'github-owned')

    def test_generation_contract_and_provider_identity_cannot_drift(self):
        mutations = [lambda d: d.update(generation=True),
                     lambda d: d['standard'].update(sha='main'),
                     lambda d: d['repositories'][0].update(contract_sha256='a' * 64),
                     lambda d: d['repositories'][0]['retained_project_ids'].append(1),
                     lambda d: d['repositories'][0].update(integration_writer='github')]
        for mutate in mutations:
            with self.subTest(mutate=mutate):
                document = copy.deepcopy(self.document); mutate(document)
                with self.assertRaises(ValueError): transition_view(document)
        with self.assertRaisesRegex(ValueError, 'generation'):
            transition_view(self.document, expected_generation=self.document['generation'] + 1)

    def test_unavailable_observation_is_not_matched_or_activated(self):
        view = self.stages('github-owned', 'gitlab-owned')
        self.assertEqual(view.receipt()['repositories'][0]['observed']['status'], 'unavailable')
        with self.assertRaises(ValueError):
            require_github_development_repository('bijux-std', transition=view)
        with self.assertRaises(ValueError):
            github_development_inventory(self.inventory, transition=self.document)

    def test_real_projection_discovery_reader_and_plan_share_the_exact_roster(self):
        from scripts.terraform.render import render_payload
        from scripts.terraform.imports import discover_all
        from scripts.terraform.plans import expected_ruleset_repositories, validate_ruleset_plan
        from scripts.execution.application import settings_plan
        from scripts.inventory.authority import GITHUB_IDENTITIES
        from scripts.inventory.repositories import merged_repository_settings
        for std, iac in [('gitlab-owned', 'gitlab-owned'), ('github-owned', 'gitlab-owned'),
                         ('github-owned', 'github-owned')]:
            view = self.stages(std, iac)
            names = view.repositories(self.inventory)
            self.assertEqual(set(render_payload(self.inventory, transition=view)['ruleset_repositories']), names)
            with patch('scripts.terraform.imports.discover_ruleset', return_value=None) as discover:
                self.assertEqual(set(discover_all(self.inventory, transition=view)), names)
                self.assertEqual({c.args[0] for c in discover.call_args_list}, names)
            def read(path):
                name = path.rsplit('/', 1)[-1]
                return {'id': GITHUB_IDENTITIES[name], 'full_name': 'bijux/' + name, 'default_branch': 'main',
                        **merged_repository_settings(self.inventory, {'settings': {}})}
            with patch('scripts.execution.application.gh_api_json', side_effect=read):
                self.assertEqual(set(settings_plan(self.inventory, transition=view)), names)
            expected = expected_ruleset_repositories(self.inventory, transition=view)
            self.assertEqual(set(expected.values()), names)
            resources = [{'address': a, 'mode': 'managed', 'type': 'github_repository_ruleset', 'name': 'main',
                          'values': plan_values(next(row for row in self.inventory['repositories'] if row['name'] == n))} for a, n in expected.items()]
            plan = {**EXPORT, 'planned_values': {'root_module': {'resources': resources}},
                    'prior_state': {'values': {'root_module': {'resources': copy.deepcopy(resources)}}}, 'resource_changes': []}
            validate_ruleset_plan(plan, self.inventory, transition=view)
            broken = copy.deepcopy(plan); broken['planned_values']['root_module']['resources'].pop()
            with self.assertRaises(ValueError): validate_ruleset_plan(broken, self.inventory, transition=view)
            hidden = copy.deepcopy(plan)
            hidden['planned_values']['root_module']['child_modules'] = [{'resources': [resources[0]]}]
            with self.assertRaises(ValueError): validate_ruleset_plan(hidden, self.inventory, transition=view)

    def test_staged_allowlist_cannot_reintroduce_an_excluded_address(self):
        from scripts.terraform.plans import validate_ruleset_changes, expected_ruleset_repositories
        view = self.stages('github-owned', 'gitlab-owned')
        allowed = expected_ruleset_repositories(self.inventory, transition=view)
        allowed['github_repository_ruleset.main["bijux-iac"]'] = 'bijux-iac'
        with self.assertRaisesRegex(ValueError, 'independent authority roster'):
            validate_ruleset_changes([], allowed, transition=view)

    def test_frozen_resource_can_remain_owned_without_enabling_a_write(self):
        from scripts.terraform.plans import validate_ruleset_changes, expected_ruleset_repositories
        document = copy.deepcopy(self.document)
        row = document['repositories'][0]; row['desired'] = 'frozen'
        row['activated'] = {'profile': 'github-owned', 'generation': 1}
        view = transition_view(document)
        address = 'github_repository_ruleset.main["bijux-std"]'
        item = {'address': address, 'mode': 'managed', 'type': 'github_repository_ruleset', 'name': 'main',
                'change': {'actions': ['no-op'], 'before': {'repository': 'bijux-std', 'rules': []},
                           'after': {'repository': 'bijux-std', 'rules': []}, 'after_unknown': {}}}
        allowed = expected_ruleset_repositories(self.inventory, transition=view)
        validate_ruleset_changes([item], allowed, transition=view)
        item['change']['actions'] = ['update']
        with self.assertRaisesRegex(ValueError, 'frozen'):
            validate_ruleset_changes([item], allowed, transition=view)

    def test_observation_claim_cannot_supply_writer_or_change_source(self):
        document = copy.deepcopy(self.document)
        document['repositories'][0]['desired'] = 'github-owned'
        document['repositories'][0]['observed'] = {'status': 'matched', 'profile': 'github-owned', 'generation': 1}
        document['repositories'][0]['activated'] = {'profile': 'github-owned', 'generation': 1}
        view = transition_view(document)
        with self.assertRaisesRegex(ValueError, 'qualify activation'):
            require_github_development_repository('bijux-std', transition=view)
        document['repositories'][0]['observed']['generation'] = document['generation'] + 1
        with self.assertRaises(ValueError): transition_view(document)

    def test_fresh_physical_workspace_binds_exact_stage_and_refuses_stale_generation(self):
        from scripts.inventory.repositories import ROOT
        from scripts.terraform.workspace import MODULE_INPUTS, prepare_workspace, workspace_from_record
        from scripts.terraform.render import render_payload
        view = self.stages('github-owned', 'gitlab-owned')
        with tempfile.TemporaryDirectory(dir=ROOT / 'artifacts') as directory:
            root = Path(directory); module = root / 'infra/github/repository-rulesets'
            module.mkdir(parents=True)
            source = ROOT / 'infra/github/repository-rulesets'
            for name in MODULE_INPUTS: shutil.copyfile(source / name, module / name)
            before = (module / 'terraform.auto.tfvars.json').read_bytes()
            workspace = prepare_workspace(self.inventory, root, transition=view)
            self.assertEqual((module / 'terraform.auto.tfvars.json').read_bytes(), before)
            self.assertEqual(json.loads((workspace.directory / 'terraform.auto.tfvars.json').read_bytes()),
                             render_payload(self.inventory, transition=view))
            record = workspace.record(root)
            self.assertEqual(record['schema'], 2)
            self.assertEqual(workspace_from_record(record, root).transition, view.document)
            for mutation in ('generation', 'source', 'scope'):
                changed = copy.deepcopy(record)
                if mutation == 'generation': changed['transition']['generation'] += 1
                elif mutation == 'source': changed['transition']['standard']['sha'] = 'main'
                else: changed['transition']['repositories'][1]['desired'] = 'github-owned'
                with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                    workspace_from_record(changed, root)

    def test_frozen_complete_plan_refuses_disguised_noop_mutation_or_unknown(self):
        from scripts.terraform.plans import expected_ruleset_repositories, validate_ruleset_plan
        document = copy.deepcopy(self.document)
        row = document['repositories'][0]; row['desired'] = 'frozen'
        row['activated'] = {'profile': 'github-owned', 'generation': 1}
        view = transition_view(document)
        expected = expected_ruleset_repositories(self.inventory, transition=view)
        resources = [{'address': a, 'mode': 'managed', 'type': 'github_repository_ruleset', 'name': 'main',
                      'values': plan_values(next(row for row in self.inventory['repositories'] if row['name'] == n))} for a, n in expected.items()]
        for mutation in ('changed-value', 'unknown-value'):
            planned = copy.deepcopy(resources)
            item = next(r for r in planned if r['values']['repository'] == 'bijux-std')
            before = copy.deepcopy(item['values'])
            if mutation == 'changed-value': item['values']['rules'][0]['deletion'] = False
            change = {k: item[k] for k in ('address', 'mode', 'type', 'name')}
            change['change'] = {'actions': ['no-op'], 'before': before, 'after': copy.deepcopy(item['values']),
                                'after_unknown': {'rules': [{'deletion': True}]} if mutation == 'unknown-value' else {}}
            plan = {**EXPORT, 'planned_values': {'root_module': {'resources': planned}},
                    'prior_state': {'values': {'root_module': {'resources': copy.deepcopy(resources)}}},
                    'resource_changes': [change]}
            with self.subTest(mutation=mutation), self.assertRaisesRegex(ValueError, 'frozen'):
                validate_ruleset_plan(plan, self.inventory, transition=view)

    def test_frozen_api_plan_cannot_add_a_missing_check(self):
        from scripts.github.ruleset_transport import api_plan
        from tests.github.test_ruleset_transport import before_image
        document = copy.deepcopy(self.document)
        row = document['repositories'][0]; row['desired'] = 'frozen'
        row['activated'] = {'profile': 'github-owned', 'generation': 1}
        view = transition_view(document)
        images = {}
        for repository in github_development_inventory(self.inventory, transition=view)['repositories']:
            name = repository['name']; image = before_image(name)
            status = next(r for r in image['rules'] if r['type'] == 'required_status_checks')
            status['parameters']['required_status_checks'] = [
                {'context': context, 'integration_id': 15368}
                for context in repository['governance']['branch_protection']['required_status_checks']]
            images[name] = image
        self.assertTrue(all(op['actions'] == ['no-op'] for op in api_plan(self.inventory, images, transition=view)))
        next(r for r in images['bijux-std']['rules'] if r['type'] == 'required_status_checks')['parameters']['required_status_checks'].pop()
        with self.assertRaisesRegex(ValueError, 'frozen'):
            api_plan(self.inventory, images, transition=view)

    def test_legacy_foundation_refusal_remains_independent(self):
        for name in ('bijux-std', 'bijux-iac'):
            with self.assertRaisesRegex(ValueError, 'legacy'):
                require_github_development_repository(name)


if __name__ == '__main__': unittest.main()
