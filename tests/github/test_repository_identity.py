"""Repository names alone cannot bind a governance observation to its source."""
import copy
import unittest
from unittest.mock import patch

from scripts.execution import application
from scripts.github import checks
from scripts.inventory.authority import GITHUB_IDENTITIES
from scripts.inventory.repositories import load_inventory, merged_repository_settings
from scripts.inventory.workflows import merged_workflow_execution
from tests.github.workflow_fixtures import manifest_response, producer_source, workflow_directory

MAIN, HEAD, BASE = 'a' * 40, 'b' * 40, 'c' * 40
NAME = 'bijux-canon'
IDENTITY = {'id': GITHUB_IDENTITIES[NAME], 'full_name': 'bijux/' + NAME, 'default_branch': 'main'}


class RepositoryIdentityTests(unittest.TestCase):
    def setUp(self):
        self.inventory = load_inventory()
        row = next(row for row in self.inventory['repositories'] if row['name'] == NAME)
        self.inventory['repositories'] = [row]
        row['governance']['workflow_execution'] = {'main_verification': 'existing-events'}
        self.live = {**merged_repository_settings(self.inventory, row), **IDENTITY}
        self.main = {'sha': MAIN, 'parents': [{'sha': BASE}, {'sha': HEAD}]}
        self.pr = {'number': 9, 'state': 'closed', 'merged_at': '2026-12-27T00:00:00Z',
                   'merge_commit_sha': MAIN, 'head': {'sha': HEAD, 'ref': 'feature', 'repo': IDENTITY.copy()},
                   'base': {'ref': 'main', 'sha': BASE, 'repo': IDENTITY.copy()}, 'user': {'login': 'bijux'}}
        self.contexts = row['governance']['branch_protection']['required_status_checks']

    def test_exact_identity_is_usable_for_public_and_complete_settings_observation(self):
        with patch.object(application, 'gh_api_json', return_value=self.live):
            for complete in (True, False):
                plan = application.settings_plan(self.inventory, require_complete=complete)
                self.assertEqual(plan[NAME]['before']['visibility'], 'public')
                self.assertEqual(plan[NAME]['repository_identity'], IDENTITY)
        self.assertEqual(checks.accepted_merge(NAME, self.main, [self.pr])['number'], 9)

    def test_matching_name_with_changed_missing_or_malformed_numeric_identity_refuses(self):
        for value in (GITHUB_IDENTITIES[NAME] + 1, str(GITHUB_IDENTITIES[NAME]), True, None):
            with self.subTest(value=value), patch.object(application, 'gh_api_json', return_value={**self.live, 'id': value}):
                with self.assertRaises(ValueError):
                    application.settings_plan(self.inventory, require_complete=False)
            pr = copy.deepcopy(self.pr)
            pr['base']['repo']['id'] = value
            with self.subTest(pr_identity=value), self.assertRaises(ValueError):
                checks.accepted_merge(NAME, self.main, [pr])

    def test_case_and_url_aliases_cannot_replace_exact_source_names(self):
        for alias in ('Bijux/' + NAME, 'https://github.com/bijux/' + NAME, 'bijux/' + NAME + '.git'):
            with self.subTest(alias=alias), patch.object(application, 'gh_api_json', return_value={**self.live, 'full_name': alias}):
                with self.assertRaises(ValueError):
                    application.settings_plan(self.inventory)

    def test_wrong_or_changed_live_identity_cannot_establish_producer_evidence(self):
        for changed_at in ('initial', 'closing'):
            reads = 0
            def api(path):
                nonlocal reads
                if path == 'repos/bijux/' + NAME:
                    reads += 1
                    return {**IDENTITY, 'id': IDENTITY['id'] + 1} if changed_at == 'initial' or reads > 1 else IDENTITY.copy()
                if path.endswith('/commits/main'):
                    return self.main
                if '/pulls?' in path:
                    return [self.pr]
                if '/contents/.github/standards/repo-config.manifest.json?' in path:
                    return manifest_response(merged_workflow_execution(self.inventory, self.inventory['repositories'][0]))
                if '/contents/.github/workflows?' in path:
                    return workflow_directory()
                raise ValueError('unexpected identity fixture route')
            def runs(name, sha, *, required_contexts, accepted_pr=None):
                return [{'id': number, 'name': context, 'head_sha': sha, 'app': {'id': 15368},
                         'status': 'completed', 'conclusion': 'success',
                         'producer': producer_source(context, sha, main=MAIN, number=9, base=BASE)}
                        for number, context in enumerate(self.contexts, 1)]
            with self.subTest(changed_at=changed_at), patch.object(checks, 'gh_api_json', side_effect=api), \
                    patch.object(checks, 'check_runs', side_effect=runs):
                receipt = checks.producer_evidence(self.inventory)
                self.assertEqual(receipt['status'], 'producers-unverified')
                self.assertTrue(receipt['errors'])
                self.assertEqual(reads, 1 if changed_at == 'initial' else 2)


if __name__ == '__main__':
    unittest.main()
