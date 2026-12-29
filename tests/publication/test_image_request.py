"""IaC binds image requests while Std owns the dispatch value interpretation."""
import copy
import hashlib
import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from scripts.publication.images.request import ImageRequest


def identity_api(contract):
    """Represent the owning identity API without duplicating its validation."""
    def identity(subject):
        inputs = dict(operation=subject['operation'], accepted_commit=subject['source_revision'],
            release_tag=subject['release_tag'], candidate_run='', candidate_attempt='',
            image_digest='', platform_manifests_json='', candidate_evidence_sha256='')
        if subject['operation'] in {'bootstrap', 'promote', 'repair-mapping'}:
            inputs.update(candidate_run=str(subject['candidate_run']), candidate_attempt=str(subject['candidate_attempt']),
                image_digest=subject['image_digest'], candidate_evidence_sha256=subject['candidate_evidence_sha256'],
                platform_manifests_json=json.dumps(subject['platform_manifests'], sort_keys=True, separators=(',', ':')))
        return dict(schema_version=1, repository=subject['repository'].split('/')[1],
                    workflow=contract.WORKFLOW, inputs=inputs, subject=subject)
    contract.request_identity = identity
    contract.request_sha256 = lambda subject: hashlib.sha256(
        json.dumps(identity(subject), sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    return contract


class ImageRequestTests(unittest.TestCase):
    def setUp(self):
        self.inputs = {'operation': 'promote', 'accepted_commit': 'a' * 40,
            'release_tag': 'v0.1.0', 'candidate_run': '7', 'candidate_attempt': '2',
            'image_digest': 'sha256:' + 'b' * 64,
            'platform_manifests_json': json.dumps({'linux/arm64': 'sha256:' + 'c' * 64,
                                                   'linux/amd64': 'sha256:' + 'd' * 64}),
            'candidate_evidence_sha256': 'e' * 64}
        self.owned = {'profile': 'standards', 'destination': 'ghcr.io/bijux/bijux-std'}
        self.checked = {'schema_version': 1, 'operation': 'promote', **self.owned,
            'repository': 'bijux/bijux-std', 'repository_id': 1212849789, 'owner_id': 222414480,
            'source_revision': 'a' * 40, 'release_tag': 'v0.1.0', 'version': '0.1.0',
            'candidate_run': 7, 'candidate_attempt': 2, 'image_digest': self.inputs['image_digest'],
            'platform_manifests': json.loads(self.inputs['platform_manifests_json']),
            'candidate_evidence_sha256': 'e' * 64}
        # Only the owning API response is controlled here. The separate real
        # contract integration controls must qualify its schema interpretation.
        self.contract = identity_api(SimpleNamespace(WORKFLOW='release-foundation-image',
            profile=Mock(side_effect=lambda *args: copy.deepcopy(self.owned)),
            inputs=Mock(side_effect=lambda *args, **kwargs: copy.deepcopy(self.checked))))

    def bind(self):
        return ImageRequest.bind('bijux-std', self.inputs, contract=self.contract)

    def test_exact_repository_and_inputs_are_sent_to_the_owning_contract(self):
        request = self.bind()
        self.contract.profile.assert_called_once_with('bijux/bijux-std', 1212849789, 222414480)
        self.contract.inputs.assert_called_once_with(self.inputs, 'bijux/bijux-std',
                                                     repository_id=1212849789)
        self.assertEqual(request.identity(contract=self.contract)['request']['workflow'],
                         'release-foundation-image')
        self.assertNotIn('admission', request.identity(contract=self.contract))

    def test_unrelated_packages_refuse_before_consulting_a_contract(self):
        for repository in ('bijux-ui', 'bijux-pollenomics', 'foreign/bijux-std', '', None):
            with self.subTest(repository=repository), self.assertRaises(ValueError):
                ImageRequest.bind(repository, self.inputs, contract=self.contract)
        self.contract.profile.assert_not_called()
        self.contract.inputs.assert_not_called()

    def test_owning_refusal_cannot_become_a_partial_request(self):
        self.contract.inputs.side_effect = ValueError('represented owning contract refusal')
        with self.assertRaisesRegex(ValueError, 'owning contract refusal'):
            self.bind()

    def test_wrong_returned_namespace_and_destination_refuse(self):
        for key, value in [('repository', 'bijux/bijux-iac'), ('repository_id', 1223469411),
                           ('owner_id', 1), ('profile', 'governance-read-only'),
                           ('destination', 'ghcr.io/bijux/bijux-ui')]:
            original = self.checked[key]
            self.checked[key] = value
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'foreign publisher'):
                self.bind()
            self.checked[key] = original

    def test_original_and_returned_mapping_mutation_cannot_change_bound_bytes(self):
        request = self.bind(); identity = request.identity(contract=self.contract)
        self.inputs['accepted_commit'] = 'f' * 40
        observed = request.inputs(); observed['image_digest'] = 'sha256:' + '0' * 64
        self.assertEqual(request.identity(contract=self.contract), identity)

    def test_equivalent_platform_json_has_one_request_identity(self):
        first = self.bind().identity(contract=self.contract)
        self.inputs['platform_manifests_json'] = json.dumps(
            self.checked['platform_manifests'], sort_keys=True, indent=4)
        self.assertEqual(self.bind().identity(contract=self.contract), first)

    def test_different_candidates_retain_the_same_release_key_and_distinct_intent(self):
        first = self.bind(); original = first.identity(contract=self.contract)
        key = first.release_key(contract=self.contract)
        self.inputs['image_digest'] = 'sha256:' + 'f' * 64
        self.checked['image_digest'] = self.inputs['image_digest']
        second = self.bind()
        self.assertEqual(second.release_key(contract=self.contract), key)
        self.assertNotEqual(second.identity(contract=self.contract), original)

    def test_iac_source_revision_is_independent_of_the_standard_pin(self):
        self.owned.update(profile='governance-read-only', destination='ghcr.io/bijux/bijux-iac')
        self.checked.update(**self.owned, repository='bijux/bijux-iac', repository_id=1223469411,
                            source_revision='f' * 40)
        self.inputs['accepted_commit'] = 'f' * 40
        request = ImageRequest.bind('bijux-iac', self.inputs, contract=self.contract)
        self.assertEqual(request.subject(contract=self.contract)['source_revision'], 'f' * 40)
        self.assertEqual(request.release_key(contract=self.contract)['destination'], 'ghcr.io/bijux/bijux-iac')


if __name__ == '__main__':
    unittest.main()
