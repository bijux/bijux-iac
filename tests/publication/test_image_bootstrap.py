"""Digest-only publication retains its own typed claim and durable exclusion."""
import json
import unittest

from scripts.publication.images import claims, control, history
from scripts.publication.images.request import ImageRequest
from tests.publication import test_image_claims as claim_fixtures
from tests.publication import test_image_history as history_fixtures
from tests.publication import test_image_lifecycle as lifecycle_fixtures
from tests.publication import test_image_control as control_fixtures
from tests.publication import test_image_client as client_fixtures


class BootstrapAdmissionTests(unittest.TestCase):
    def setUp(self):
        self.fixture = claim_fixtures.ImageClaimTests(); self.fixture.setUp()
        self.contract = self.fixture.contract
        self.image = ImageRequest.bind('bijux-std', {
            **self.fixture.image.inputs(), 'operation': 'bootstrap'}, contract=self.contract)

    def test_bootstrap_has_distinct_typed_identity_and_the_same_package_exclusion_key(self):
        promote = self.fixture.image
        self.assertNotEqual(self.image.identity(contract=self.contract), promote.identity(contract=self.contract))
        self.assertEqual(self.image.release_key(contract=self.contract), promote.release_key(contract=self.contract))
        self.assertEqual(claims.intent(self.image, self.contract), claims.intent(promote, self.contract))
        value = claims.create(self.image, contract=self.contract,
            controller_identity=self.fixture.controller, publisher_identity=self.fixture.publisher,
            issued_at=self.fixture.now, expires_at=self.fixture.now + 300)
        self.assertEqual(value['request']['subject']['operation'], 'bootstrap')
        claims.validate(value, image=self.image, contract=self.contract,
            expected_controller=self.fixture.controller, expected_publisher=self.fixture.publisher,
            now=self.fixture.now + 1)
        with self.assertRaises(ValueError):
            claims.validate(value, image=self.image, contract=self.contract,
                expected_controller=self.fixture.controller, expected_publisher=self.fixture.publisher,
                now=self.fixture.now + 300)

    def test_controller_keeps_the_exact_eight_owner_fields_and_independent_source_proof(self):
        fixture = control_fixtures.ImageControlRequestTests(); fixture.setUp()
        environment = {**fixture.environment, control.FIELD: json.dumps(self.image.inputs())}
        actual = control.ControlRequest.from_environment(environment, contract=self.contract)
        self.assertEqual(actual.image, self.image)
        self.assertEqual((actual.source_run_id, actual.source_run_attempt), (71, 2))

    def test_lifecycle_fsyncs_bootstrap_intent_before_one_post_and_retains_its_claim(self):
        fixture = lifecycle_fixtures.ImageLifecycleTests(); fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        fixture.image = self.image
        actual = fixture.run_image()
        self.assertEqual(actual['status'], 'claim-issued')
        self.assertEqual(actual['package_exclusion'], 'retained')
        self.assertEqual(actual['publication_claim']['request']['subject']['operation'], 'bootstrap')
        self.assertEqual(len([row for row in fixture.calls if row[0] == 'POST']), 1)

    def test_scoped_app_posts_exact_bootstrap_payload_once_without_new_permissions(self):
        fixture = client_fixtures.ImageDispatchClientTests(); fixture.setUp()
        self.assertEqual(fixture.client.dispatch_image(self.image, contract=self.contract), {'workflow_run_id': 71})
        self.assertEqual(fixture.wire.requests, [('POST',
            '/repos/bijux/bijux-std/actions/workflows/release-foundation-image.yml/dispatches',
            {'ref': 'main', 'inputs': self.image.inputs()}, {'expected': 200})])

    def test_same_bootstrap_ack_deduplicates_but_unknown_copy_never_releases(self):
        fixture = history_fixtures.ImageHistoryTests(); fixture.setUp()
        row = fixture.row(self.image)
        result = history.reconcile(self.image, {'complete': True, 'executions': [row]}, contract=self.contract)
        self.assertEqual(result['status'], 'already-dispatched')
        self.assertFalse(result['dispatch_allowed'])
        for image in (self.image, self.fixture.image):
            with self.subTest(operation=image.inputs()['operation']), self.assertRaises(ValueError):
                history.reconcile(image, {'complete': True,
                    'executions': [fixture.row(self.image, outcome='unknown')]}, contract=self.contract)


if __name__ == '__main__':
    unittest.main()
