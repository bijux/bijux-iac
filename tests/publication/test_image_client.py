"""Image dispatch reuses exact existing App scope and cannot invoke product routes."""
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from scripts.publication.credentials import APP_ID
from scripts.publication.images import client
from scripts.publication.images.request import ImageRequest
from tests.publication import test_credentials as credential_fixtures
from tests.publication import test_image_history as image_fixtures


class ImageDispatchClientTests(unittest.TestCase):
    def setUp(self):
        fixture = image_fixtures.ImageHistoryTests(); fixture.setUp()
        self.fixture = fixture; self.image = fixture.bind(); self.contract = fixture.contract
        self.wire = credential_fixtures.Wire([{'workflow_run_id': 71}], 'represented-scoped-token')
        self.client = client.Client('bijux-std', self.wire)

    def test_exact_eight_field_payload_uses_one_fixed_main_dispatch_with_bounded_deadline(self):
        result = self.client.dispatch_image(self.image, contract=self.contract, deadline=123.0)
        self.assertEqual(result, {'workflow_run_id': 71})
        self.assertEqual(self.wire.requests, [('POST',
            '/repos/bijux/bijux-std/actions/workflows/release-foundation-image.yml/dispatches',
            {'ref': 'main', 'inputs': self.image.inputs()}, {'expected': 200, 'deadline': 123.0})])

    def test_wrong_repository_product_route_or_candidate_cannot_dispatch(self):
        with self.assertRaises(ValueError): self.client.dispatch('release-ghcr', {}, 'release-ghcr.yml')
        with self.assertRaises(ValueError):
            self.client.dispatch_image(self.fixture.bind(repository='bijux-iac'), contract=self.contract)
        payload = self.image.inputs()
        payload.update(operation='candidate', candidate_run='', candidate_attempt='', image_digest='',
                       platform_manifests_json='', candidate_evidence_sha256='')
        candidate = ImageRequest.bind('bijux-std', payload, contract=self.contract)
        with self.assertRaises(ValueError): self.client.dispatch_image(candidate, contract=self.contract)
        with self.assertRaises(ValueError): client.Client('bijux-ui', self.wire)
        self.assertEqual(self.wire.requests, [])

    def test_missing_or_boolean_ack_is_not_retried(self):
        for value in ({}, {'workflow_run_id': True}, {'workflow_run_id': 0}):
            wire = credential_fixtures.Wire([value], 'represented-scoped-token')
            with self.subTest(value=value), self.assertRaises(ValueError):
                client.Client('bijux-std', wire).dispatch_image(self.image, contract=self.contract)
            self.assertEqual(len(wire.requests), 1)

    def test_existing_app_mints_only_exact_foundation_id_with_unchanged_permissions(self):
        with tempfile.TemporaryDirectory(dir=Path('artifacts')) as folder:
            key = Path(folder) / 'represented-key.pem'; key.write_text('represented key; external signing callback controlled\n')
            factory = credential_fixtures.Factory(repositories={'total_count': 1, 'repositories': [
                {'id': 1212849789, 'full_name': 'bijux/bijux-std', 'owner': {'login': 'bijux'}}]})
            with patch('scripts.publication.credentials.subprocess.run', return_value=subprocess.CompletedProcess([], 0,
                       stdout=b'represented signature', stderr=b'')):
                selected = client.installation_client('bijux-std', str(key), installation_id=912, api_factory=factory)
            self.assertIsInstance(selected, client.Client)
            mint = factory.clients[0].requests[-1]
            self.assertEqual(mint[0:2], ('POST', '/app/installations/912/access_tokens'))
            self.assertEqual(mint[2], {'repository_ids': [1212849789], 'permissions': credential_fixtures.PERMISSIONS})
            self.assertNotIn('packages', mint[2]['permissions'])
            self.assertEqual(APP_ID, 5265926)
            with self.assertRaises(ValueError):
                client.installation_client('bijux-std-qualification', str(key), installation_id=912, api_factory=factory)


if __name__ == '__main__':
    unittest.main()
