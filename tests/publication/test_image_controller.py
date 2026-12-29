"""Actual input/Git/family checks around represented current native controller facts."""
import copy
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from scripts.publication.images import controller
from scripts.standards.source import git
from tests.publication import test_claim_reads as source_fixtures
from tests.publication import test_image_claim_verification as native_fixtures


class ImageControllerAdmissionTests(unittest.TestCase):
    def setUp(self):
        source = source_fixtures.ClaimReadTests(); source.setUp(); self.addCleanup(source.doCleanups)
        native = native_fixtures.ImageClaimVerificationTests(); native.setUp(); self.addCleanup(native.doCleanups)
        self.root = source.root
        path = self.root / '.github/workflows/publication-control.yml'; path.parent.mkdir(parents=True)
        path.write_text('controlled accepted root\n')
        source.commit(); self.revision = git(self.root, 'rev-parse', 'HEAD')
        git(self.root, 'remote', 'add', 'origin', 'https://github.com/bijux/bijux-iac.git')
        self.frame = copy.deepcopy(native.native); self.family = native.family
        for key in ('run', 'attempt'):
            self.frame[key].update(head_sha=self.revision, status='in_progress', conclusion=None)
        for key in ('jobs', 'checks'):
            rows = self.frame[key]['jobs' if key == 'jobs' else 'check_runs']
            for row in rows: row['head_sha'] = self.revision
            rows[-1].update(status='in_progress', conclusion=None)
            if key == 'jobs': rows[-1]['completed_at'] = None
        self.environment = {'GITHUB_ACTIONS': 'true', 'GITHUB_REPOSITORY': 'bijux/bijux-iac',
            'GITHUB_REPOSITORY_ID': '1223469411', 'GITHUB_REPOSITORY_OWNER_ID': '222414480',
            'GITHUB_EVENT_NAME': 'workflow_dispatch', 'GITHUB_REF': 'refs/heads/main', 'GITHUB_JOB': 'execution',
            'GITHUB_ACTOR_ID': '222414480', 'GITHUB_TRIGGERING_ACTOR': 'bijux', 'GITHUB_SHA': self.revision,
            'GITHUB_WORKSPACE': str(self.root), 'GITHUB_RUN_ID': '51', 'GITHUB_RUN_ATTEMPT': '2'}
        self.contexts = ['owned / ' + str(index) for index in range(10)]
        self.responses = {'/commits/main': {'sha': self.revision, 'parents': [{}, {}]},
            '/branches/main': {'protected': True}, '/actions/workflows/publication-control.yml': {
                'id': 41, 'path': '.github/workflows/publication-control.yml', 'state': 'active'},
            '/rules/branches/main': [{'type': 'required_status_checks', 'parameters': {
                'strict_required_status_checks_policy': True, 'do_not_enforce_on_create': False,
                'required_status_checks': [{'context': name, 'integration_id': 15368} for name in self.contexts]}}]}
        self.api = SimpleNamespace(request=lambda route: copy.deepcopy(self.responses[route]),
                                   snapshot=lambda run: copy.deepcopy(self.frame))

    def admit(self, **changes):
        values = dict(api=self.api, population=self.family); values.update(changes)
        with patch.object(controller, 'native_contract', return_value={'app_id': 15368, 'contexts': self.contexts}):
            return controller.admit(self.root, self.environment, **values)

    def test_current_manual_root_requires_no_qualified_json_flag(self):
        result = self.admit()
        self.assertEqual(result['status'], 'admitted')
        self.assertEqual(result['admission'], 'current-source-owned-manual')
        self.assertEqual(result['commit_sha'], self.revision)
        self.assertEqual((result['run_id'], result['attempt'], result['job_id']), (51, 2, 61))
        self.assertNotIn('retirement', result)

    def test_wrong_event_owner_namespace_or_old_actual_attempt_refuses(self):
        for key, value in [('GITHUB_EVENT_NAME', 'push'), ('GITHUB_ACTOR_ID', '1'),
                ('GITHUB_REPOSITORY_ID', '1513781654'), ('GITHUB_RUN_ATTEMPT', '1'),
                ('GITHUB_RUN_ATTEMPT', '02'), ('GITHUB_JOB', 'admission')]:
            environment = dict(self.environment); self.environment[key] = value
            with self.subTest(key=key), self.assertRaises(ValueError): self.admit()
            self.environment = environment

    def test_no_current_main_strict_contexts_or_active_workflow_cannot_admit(self):
        for route, key, value in [('/commits/main', 'sha', 'f' * 40), ('/branches/main', 'protected', False),
                ('/actions/workflows/publication-control.yml', 'state', 'disabled_manually')]:
            original = copy.deepcopy(self.responses[route]); self.responses[route][key] = value
            with self.subTest(route=route), self.assertRaises(ValueError): self.admit()
            self.responses[route] = original
        checks = self.responses['/rules/branches/main'][0]['parameters']['required_status_checks']
        checks[0]['integration_id'] = 1
        with self.assertRaises(ValueError): self.admit()

    def test_failed_dependency_old_projected_job_and_completed_caller_refuse(self):
        for change in ('dependency', 'old-job', 'completed'):
            before = copy.deepcopy(self.frame)
            if change == 'dependency': self.frame['jobs']['jobs'][0]['conclusion'] = 'failure'
            elif change == 'old-job': self.frame['jobs']['jobs'][0]['run_attempt'] = 1
            else: self.frame['jobs']['jobs'][-1].update(status='completed', conclusion='success')
            with self.subTest(change=change), self.assertRaises(ValueError): self.admit()
            self.frame = before

    def test_late_main_change_and_modified_controller_bytes_refuse(self):
        original = self.api.request; reads = 0
        def changed(route):
            nonlocal reads
            if route == '/commits/main':
                reads += 1
                if reads == 2: return {'sha': 'f' * 40, 'parents': [{}, {}]}
            return original(route)
        self.api.request = changed
        with self.assertRaises(ValueError): self.admit()
        self.api.request = original
        (self.root / 'scripts/entry.py').write_text('changed source\n')
        with self.assertRaises(ValueError): self.admit()


if __name__ == '__main__':
    unittest.main()
