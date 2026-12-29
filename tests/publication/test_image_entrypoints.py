"""Keep typed image control behind the actual native gate and existing private key wrapper."""
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from scripts.publication.github import admission, credentials
from scripts.publication.github import general
from scripts.publication.images import application, controller, control
from scripts.publication import __main__ as general_cli
from tests.publication import test_image_controller as controller_fixtures
from tests.publication import test_image_history as image_fixtures


class ImageEntrypointTests(unittest.TestCase):
    def test_general_github_context_is_admitted_before_key_and_has_no_gitlab_token(self):
        with tempfile.TemporaryDirectory(dir=Path('artifacts')) as directory:
            root = Path(directory).absolute(); calls = []
            environment = {'PUBLICATION_TARGET_WORKFLOW': 'deploy-docs',
                'BIJUX_GITLAB_READ_TOKEN': 'represented-legacy-token',
                'BIJUX_PUBLICATION_APP_KEY_PEM': '-----BEGIN CONTROLLED KEY-----\nnot a real key\n'}
            def prepare(*args):
                self.assertFalse((root / 'artifacts/publication/credentials/dispatch-app.pem').exists())
                self.assertNotIn('BIJUX_GITLAB_READ_TOKEN', os.environ)
                calls.append('native'); return SimpleNamespace()
            def run(context):
                self.assertNotIn('BIJUX_PUBLICATION_APP_KEY_PEM', os.environ)
                calls.append('control'); return 0
            with patch.dict('os.environ', environment, clear=True), patch.object(credentials, 'ROOT', root), \
                 patch.object(credentials, 'require_controller'), patch.object(general, 'Controller', side_effect=prepare), \
                 patch.object(general_cli, 'main', side_effect=run):
                self.assertEqual(credentials.main(), 0)
            self.assertEqual(calls, ['native', 'control'])
            self.assertFalse((root / 'artifacts/publication/credentials/dispatch-app.pem').exists())

    def test_native_context_is_checked_before_private_key_storage_and_secret_is_removed(self):
        with tempfile.TemporaryDirectory(dir=Path('artifacts')) as directory:
            root = Path(directory).absolute(); calls = []
            environment = {'PUBLICATION_TARGET_WORKFLOW': 'release-foundation-image',
                'BIJUX_PUBLICATION_APP_KEY_PEM': '-----BEGIN CONTROLLED KEY-----\nnot a real key\n'}
            def prepare(*args):
                self.assertFalse((root / 'artifacts/publication/credentials/dispatch-app.pem').exists())
                calls.append('native'); return SimpleNamespace()
            def run(context):
                self.assertNotIn('BIJUX_PUBLICATION_APP_KEY_PEM', os.environ)
                self.assertEqual(Path(os.environ['BIJUX_PUBLICATION_APP_PRIVATE_KEY']).read_text(), environment['BIJUX_PUBLICATION_APP_KEY_PEM'])
                calls.append('control'); return 0
            with patch.dict('os.environ', environment, clear=True), patch.object(credentials, 'ROOT', root), \
                 patch.object(application, 'Controller', side_effect=prepare), patch.object(application, 'main', side_effect=run):
                self.assertEqual(credentials.main(), 0)
                self.assertNotIn('BIJUX_PUBLICATION_APP_PRIVATE_KEY', os.environ)
            self.assertEqual(calls, ['native', 'control'])
            self.assertFalse((root / 'artifacts/publication/credentials/dispatch-app.pem').exists())

    def test_unavailable_context_stops_before_key_material_is_written(self):
        with tempfile.TemporaryDirectory(dir=Path('artifacts')) as directory:
            root = Path(directory).absolute()
            with patch.dict('os.environ', {'PUBLICATION_TARGET_WORKFLOW': 'release-foundation-image',
                    'BIJUX_PUBLICATION_APP_KEY_PEM': '-----BEGIN CONTROLLED KEY-----'}, clear=True), \
                 patch.object(credentials, 'ROOT', root), patch.object(application, 'Controller', side_effect=ValueError('unavailable')):
                with self.assertRaises(ValueError): credentials.main()
            self.assertEqual(list(root.iterdir()), [])

    def test_actual_dependency_adapter_uses_owning_contract_and_never_legacy_json_flag(self):
        fixture = controller_fixtures.ImageControllerAdmissionTests(); fixture.setUp(); self.addCleanup(fixture.doCleanups)
        image = image_fixtures.ImageHistoryTests(); image.setUp()
        environment = {**fixture.environment, 'GITHUB_JOB': 'admission',
            'PUBLICATION_OPERATION': 'preflight', 'PUBLICATION_TARGET_WORKFLOW': image.contract.WORKFLOW,
            'PUBLICATION_TARGET_REPOSITORY': 'bijux-std', 'PUBLICATION_TARGET_COMMIT': 'a' * 40,
            'PUBLICATION_TARGET_TAG': 'v0.1.0', 'PUBLICATION_TARGET_RUN_ID': '10', 'PUBLICATION_TARGET_RUN_ATTEMPT': '1',
            control.FIELD: json.dumps(image.payload)}
        for key in ('jobs', 'checks'):
            rows = fixture.frame[key]['jobs' if key == 'jobs' else 'check_runs']
            rows[0].update(status='in_progress', conclusion=None)
            rows[1].update(status='queued', conclusion=None)
        with patch.object(controller, 'native_contract', return_value={'app_id': 15368, 'contexts': fixture.contexts}):
            request = controller.admit_request(fixture.root, environment, contract=image.contract, api=fixture.api)
            self.assertEqual(request.operation, 'preflight')
            for change in ('owner', 'check', 'source'):
                before = dict(environment)
                if change == 'owner': environment['GITHUB_ACTOR_ID'] = '1'
                elif change == 'check': fixture.frame['checks']['check_runs'][0]['app']['id'] = 1
                else: fixture.responses['/commits/main']['sha'] = 'f' * 40
                with self.subTest(change=change), self.assertRaises(ValueError):
                    controller.admit_request(fixture.root, environment, contract=image.contract, api=fixture.api)
                environment = before
                fixture.frame['checks']['check_runs'][0]['app']['id'] = 15368

    def test_cli_errors_are_sanitized_and_cannot_echo_credentials(self):
        stream = io.StringIO()
        with redirect_stdout(stream), patch.object(application, 'Controller', side_effect=ValueError('private-token-never-echo')):
            self.assertEqual(application.main(environment={}), 1)
        self.assertEqual(json.loads(stream.getvalue()), {'status': 'blocked', 'error_type': 'ValueError',
            'writer_grants': False, 'diagnostics_retained': False,
            'failure': {'schema_version': 1, 'phase': 'controller-initialization',
                        'guard': 'unclassified', 'app_request': None}})
        self.assertNotIn('private-token-never-echo', stream.getvalue())


if __name__ == '__main__': unittest.main()
