"""The source controller cannot relabel product, GitLab or conflicting image inputs."""
import json
import unittest

from scripts.publication.images.control import ControlRequest, FIELD
from tests.publication import test_image_history as image_fixtures


class ImageControlRequestTests(unittest.TestCase):
    def setUp(self):
        fixture = image_fixtures.ImageHistoryTests(); fixture.setUp()
        self.fixture = fixture; self.contract = fixture.contract
        self.environment = {'PUBLICATION_OPERATION': 'preflight',
            'PUBLICATION_TARGET_WORKFLOW': 'release-foundation-image',
            'PUBLICATION_TARGET_REPOSITORY': 'bijux-std', 'PUBLICATION_TARGET_COMMIT': 'a' * 40,
            'PUBLICATION_TARGET_TAG': 'v0.1.0', 'PUBLICATION_TARGET_RUN_ID': '71',
            'PUBLICATION_TARGET_RUN_ATTEMPT': '2', FIELD: json.dumps(fixture.payload)}

    def bind(self, **changes):
        return ControlRequest.from_environment({**self.environment, **changes}, contract=self.contract)

    def test_exact_eight_field_owner_inputs_remain_independent_of_source_proof_ids(self):
        value = self.bind()
        self.assertEqual(value.operation, 'preflight')
        self.assertEqual((value.source_run_id, value.source_run_attempt), (71, 2))
        self.assertEqual(value.image.subject(contract=self.contract)['candidate_run'], 7)
        self.assertEqual(value.image.repository, 'bijux-std')
        self.assertEqual(self.bind(PUBLICATION_OPERATION='dispatch').image.identity(contract=self.contract),
                         value.image.identity(contract=self.contract))

    def test_conflicting_target_or_legacy_fields_cannot_select_another_route(self):
        for key, body in [('PUBLICATION_TARGET_WORKFLOW', 'release-ghcr'),
                ('PUBLICATION_TARGET_REPOSITORY', 'bijux-ui'), ('PUBLICATION_TARGET_COMMIT', 'f' * 40),
                ('PUBLICATION_TARGET_TAG', 'v0.2.0'), ('PUBLICATION_TARGET_CANDIDATE_RUN', '7'),
                ('PUBLICATION_TARGET_PIPELINE_ID', '9'), ('PUBLICATION_OPERATION', '')]:
            with self.subTest(key=key), self.assertRaises(ValueError): self.bind(**{key: body})

    def test_missing_noncanonical_native_ids_and_ambiguous_json_refuse(self):
        for key, value in [('PUBLICATION_TARGET_RUN_ID', ''), ('PUBLICATION_TARGET_RUN_ID', '071'),
                ('PUBLICATION_TARGET_RUN_ID', True), ('PUBLICATION_TARGET_RUN_ATTEMPT', '0'),
                (FIELD, ''), (FIELD, '[]'), (FIELD, '{"operation":"candidate","operation":"promote"}'),
                (FIELD, ' ' * 16385)]:
            with self.subTest(key=key, value=str(value)[:20]), self.assertRaises(ValueError):
                self.bind(**{key: value})


if __name__ == '__main__':
    unittest.main()
