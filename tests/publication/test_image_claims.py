"""Claim data binds exact native identities without inventing proof or clearance."""
import copy
import unittest

from scripts.publication.images import claims
from scripts.publication.images.request import ImageRequest
from tests.publication import test_image_history as history_fixtures


class ImageClaimTests(unittest.TestCase):
    def setUp(self):
        fixture = history_fixtures.ImageHistoryTests();fixture.setUp()
        self.contract = fixture.contract
        original = self.contract.profile
        self.contract.profile = lambda *args: {**original(*args),
            'workflow': '.github/workflows/release-foundation-image.yml'}
        self.image = fixture.bind()
        self.controller = {**claims.CONTROLLER, 'source_revision': 'c' * 40,
                           'run_id': 51, 'attempt': 2, 'job_id': 61}
        self.publisher = {'repository': 'bijux/bijux-std', 'repository_id': 1212849789,
            'owner_id': 222414480, 'workflow': '.github/workflows/release-foundation-image.yml',
            'source_revision': 'a' * 40, 'run_id': 71, 'attempt': 1}
        self.now = 1798473600

    def create(self, **changes):
        values = dict(contract=self.contract, controller_identity=self.controller,
            publisher_identity=self.publisher, issued_at=self.now, expires_at=self.now + 300)
        values.update(changes)
        return claims.create(self.image, **values)

    def validate(self, value, **changes):
        values = dict(image=self.image, contract=self.contract, expected_controller=self.controller,
                      expected_publisher=self.publisher, now=self.now + 1)
        values.update(changes)
        return claims.validate(value, **values)

    def test_claim_binds_source_only_request_and_both_independent_native_invocations(self):
        value = self.create()
        self.assertEqual(self.validate(value), value)
        self.assertNotEqual(value['controller']['source_revision'], value['publisher']['source_revision'])
        self.assertEqual(value['intent_sha256'], claims.intent(self.image, self.contract)['sha256'])
        self.assertEqual(claims.artifact_name(self.image, contract=self.contract),
                         'foundation-image-claim-' + value['request_sha256'])
        self.assertNotIn('approval', value)
        self.assertNotIn('verified', value)
        self.assertEqual(len(claims.digest(value)), 64)

    def test_claim_lifetime_is_bounded_and_expiry_does_not_clear_a_lease(self):
        for issued, expires in ((self.now, self.now), (self.now, self.now + 301),
                                (True, self.now + 1), (self.now, False)):
            with self.subTest(issued=issued, expires=expires), self.assertRaises(ValueError):
                self.create(issued_at=issued, expires_at=expires)
        value = self.create()
        for now in (self.now - 1, self.now + 300, self.now + 1000, True):
            with self.subTest(now=now), self.assertRaisesRegex(ValueError, 'exclusion remains unresolved'):
                self.validate(value, now=now)
        self.assertEqual(value, self.create())

    def test_wrong_controller_repository_workflow_or_boolean_native_identity_refuses(self):
        for key, value in [('repository', 'bijux/bijux-std'), ('repository_id', 1212849789),
                           ('workflow', '.github/workflows/other.yml'), ('run_id', True),
                           ('attempt', 0), ('source_revision', 'main')]:
            controller = {**self.controller, key: value}
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.create(controller_identity=controller)

    def test_publisher_cannot_borrow_another_target_source_or_attempt(self):
        for key, value in [('repository', 'bijux/bijux-iac'), ('repository_id', 1223469411),
                           ('workflow', '.github/workflows/release-ghcr.yml'),
                           ('source_revision', 'f' * 40), ('run_id', True), ('attempt', False)]:
            publisher = {**self.publisher, key: value}
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.create(publisher_identity=publisher)
        value = self.create()
        for key in ('run_id', 'attempt'):
            publisher = {**self.publisher, key: self.publisher[key] + 1}
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.validate(value, expected_publisher=publisher)

    def test_mutated_or_extra_claim_fields_are_not_approved_by_matching_request_hash(self):
        original = self.create()
        for key, value in [('intent_sha256', 'f' * 64), ('request_sha256', 'f' * 64),
                           ('kind', 'candidate'), ('schema_version', True),
                           ('release_key', {'destination': 'ghcr.io/foreign/subject'}),
                           ('private_path', '/unrelated/operator')]:
            changed = {**copy.deepcopy(original), key: value}
            with self.subTest(key=key), self.assertRaises(ValueError): self.validate(changed)
        changed = copy.deepcopy(original);changed['request']['subject']['image_digest'] = 'sha256:' + 'f' * 64
        with self.assertRaises(ValueError): self.validate(changed)

    def test_candidate_operation_never_acquires_a_publication_claim(self):
        fields = self.image.inputs()
        fields.update(operation='candidate', candidate_run='', candidate_attempt='', image_digest='',
                      platform_manifests_json='', candidate_evidence_sha256='')
        image = ImageRequest.bind('bijux-std', fields, contract=self.contract)
        with self.assertRaisesRegex(ValueError, 'Read-only candidates'):
            claims.create(image, contract=self.contract, controller_identity=self.controller,
                publisher_identity=self.publisher, issued_at=self.now, expires_at=self.now + 300)

    def promotion(self, value):
        return {'status': 'verified', 'request_sha256': value['request_sha256'],
            'claim_sha256': claims.digest(value), 'publisher': copy.deepcopy(value['publisher']),
            'image_digest': self.image.subject(contract=self.contract)['image_digest'],
            'promotion_job_id': 81, 'promotion_check_id': 91, 'promotion_receipt_sha256': 'd' * 64}

    def test_expired_claim_can_verify_only_a_live_completed_promotion_receipt(self):
        value = self.create();calls = []
        def observe(claim):
            calls.append(claim)
            result = self.promotion(claim)
            claim['publisher']['run_id'] += 1
            return result
        self.assertEqual(self.validate(value, purpose='release-receipt',
            now=self.now + 1200, verify_promotion=observe), value)
        self.assertEqual(len(calls), 1)
        with self.assertRaises(ValueError):
            self.validate(value, now=self.now + 1200, verify_promotion=observe)
        self.assertEqual(value, self.create())

    def test_release_receipt_never_uses_a_saved_verdict_or_wrong_native_effect(self):
        value = self.create()
        for callback in (None, True, self.promotion(value)):
            with self.subTest(callback=type(callback).__name__), self.assertRaises(ValueError):
                self.validate(value, purpose='release-receipt', verify_promotion=callback)
        for key, body in [('status', 'promoted'), ('claim_sha256', 'f' * 64),
                ('request_sha256', 'f' * 64), ('publisher', {**self.publisher, 'attempt': 2}),
                ('image_digest', 'sha256:' + 'f' * 64), ('promotion_job_id', True),
                ('promotion_check_id', 0), ('promotion_receipt_sha256', 'unknown')]:
            def observe(claim, key=key, body=body):
                return {**self.promotion(claim), key: body}
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.validate(value, purpose='release-receipt', verify_promotion=observe)
        for purpose in ('receipt', 'write', True, None):
            with self.subTest(purpose=purpose), self.assertRaises(ValueError):
                self.validate(value, purpose=purpose, verify_promotion=self.promotion)


if __name__ == '__main__':
    unittest.main()
