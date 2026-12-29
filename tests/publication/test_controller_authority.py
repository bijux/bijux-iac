"""Controlled native observations exercise ownership without granting live authority."""
import copy
import hashlib
from pathlib import Path
import tempfile
import unittest

from scripts.inventory.repositories import ROOT
from scripts.publication.authority import require_controller
from scripts.publication.github.controller import admit_controller
from tests.publication.fixtures import NativeFixture


class GitHubControllerAuthorityTests(unittest.TestCase):
    def setUp(self):
        directory = ROOT / 'artifacts/publication-handover/tests'
        directory.mkdir(parents=True, exist_ok=True)
        self.storage = tempfile.TemporaryDirectory(dir=directory)
        self.addCleanup(self.storage.cleanup)
        self.fixture = NativeFixture(Path(self.storage.name) / 'source')
        self.root = self.fixture.root
        path = self.root / '.github/workflows/publication-control.yml'
        path.parent.mkdir(parents=True)
        path.write_text('name: controlled manual controller\n')
        self.fixture.git('add', '--', '.github')
        self.fixture.git('commit', '--quiet', '-m', 'test(publication): bind manual controller root')
        self.sha = self.fixture.git('rev-parse', 'HEAD')
        self.policy = {'generation': 2, 'current_provider': 'github', 'github_policy': {
            'admission': 'independently-qualified-production', 'workflow_id': 7,
            'required_contexts': ['iac / governance'],
            'root_sha256': hashlib.sha256(path.read_bytes()).hexdigest()}}
        self.environment = {'GITHUB_ACTIONS': 'true', 'GITHUB_REPOSITORY': 'bijux/bijux-iac',
            'GITHUB_REPOSITORY_ID': '1223469411', 'GITHUB_REPOSITORY_OWNER_ID': '222414480',
            'GITHUB_EVENT_NAME': 'workflow_dispatch', 'GITHUB_REF': 'refs/heads/main', 'GITHUB_JOB': 'execution',
            'GITHUB_SHA': self.sha, 'GITHUB_WORKSPACE': str(self.root), 'GITHUB_RUN_ID': '40', 'GITHUB_RUN_ATTEMPT': '2'}
        jobs, checks = [], []
        for identifier, name in [(51, 'publication / admission'), (52, 'publication / control')]:
            status, result = ('completed', 'success') if identifier == 51 else ('in_progress', None)
            url = 'https://api.github.com/repos/bijux/bijux-iac/check-runs/' + str(identifier)
            jobs.append({'id': identifier, 'name': name, 'run_id': 40, 'run_attempt': 2,
                'head_sha': self.sha, 'check_run_url': url, 'status': status, 'conclusion': result})
            checks.append({'id': identifier, 'name': name, 'url': url, 'head_sha': self.sha,
                'check_suite': {'id': 70}, 'app': {'id': 15368, 'slug': 'github-actions'},
                'status': status, 'conclusion': result})
        self.native = {'repository': {'id': 1223469411, 'full_name': 'bijux/bijux-iac',
            'owner': {'id': 222414480}, 'default_branch': 'main'},
            'run': {'id': 40, 'run_attempt': 2, 'head_sha': self.sha, 'head_branch': 'main',
                'event': 'workflow_dispatch', 'path': '.github/workflows/publication-control.yml',
                'workflow_id': 7, 'actor': {'id': 222414480}, 'triggering_actor': {'id': 222414480}, 'check_suite_id': 70},
            'jobs': {'total_count': 2, 'jobs': jobs}, 'checks': {'total_count': 2, 'check_runs': checks}}

    def execute(self, *, retirement=None):
        outer = self
        class API:
            def snapshot(self, run):
                return copy.deepcopy(outer.native)
            def request(self, path):
                if path == '/rules/branches/main':
                    return [{'type': 'required_status_checks', 'parameters': {'required_status_checks': [
                        {'context': 'iac / governance', 'integration_id': 15368}]}}]
                return {'sha': outer.sha} if path == '/commits/main' else {'protected': True}
        return admit_controller(self.root, self.environment, api=API(), policy=self.policy,
            retirement=retirement)

    def test_actual_default_owner_is_github_and_denies_gitlab(self):
        self.assertEqual(require_controller(ROOT, 'github')['generation'], 2)
        with self.assertRaisesRegex(ValueError, 'retired'):
            require_controller(ROOT, 'gitlab')

    def test_manual_controller_fixture_binds_source_attempt_owner_and_active_caller(self):
        result = self.execute()
        self.assertEqual((result['provider'], result['run_id'], result['attempt'], result['job_id']),
                         ('github', 40, 2, 52))
        self.assertEqual(result['retirement'], {'status': 'not-read', 'legacy_history': 'unavailable'})

    def test_retired_owner_wrong_attempt_actor_and_cross_provider_context_refuse(self):
        mutations = [lambda: self.policy.update(current_provider='gitlab'),
            lambda: self.native['run'].update(run_attempt=3),
            lambda: self.native['run']['actor'].update(id=1),
            lambda: self.environment.update(GITLAB_CI='true'),
            lambda: self.environment.update(GITHUB_EVENT_NAME='pull_request'),
            lambda: self.native['jobs']['jobs'][1].update(status='completed', conclusion='success'),
            lambda: self.native['checks']['check_runs'][1]['app'].update(id=5768636),
            lambda: self.native['checks'].update(total_count=3)]
        for mutate in mutations:
            saved = copy.deepcopy((self.policy, self.native, self.environment));mutate()
            with self.subTest(mutate=mutate), self.assertRaises(ValueError):
                self.execute()
            self.policy, self.native, self.environment = saved

    def test_missing_retirement_and_changed_root_cannot_authorize_dispatch(self):
        with self.assertRaisesRegex(ValueError, 'retired'):
            self.execute(retirement=lambda: {'status': 'unavailable'})
        self.policy['github_policy']['root_sha256'] = 'f' * 64
        with self.assertRaisesRegex(ValueError, 'root differs'):
            self.execute()
