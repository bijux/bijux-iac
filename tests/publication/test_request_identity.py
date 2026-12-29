"""Keep publication request and publisher input identities unambiguous."""

import copy
import unittest

from scripts.inventory.publication import validate_publisher, validate_request, workflow_policy
from scripts.inventory.repositories import load_inventory


class RequestIdentityTests(unittest.TestCase):
    def test_irrelevant_candidate_is_refused_before_admission(self):
        for workflow, tag in [('deploy-docs', ''), ('release-pypi', 'v1.2.3')]:
            repository = 'bijux.github.io' if workflow == 'deploy-docs' else 'bijux-core'
            with self.subTest(workflow=workflow), self.assertRaisesRegex(ValueError, 'candidate'):
                validate_request(load_inventory(), repository, workflow, 'a' * 40, tag,
                                 candidate_run='123')

    def test_candidate_identity_is_bounded_ascii_even_for_credential_checks(self):
        for candidate in ['0', '01', '١٢٣', '1' * 21, '1\n']:
            with self.subTest(candidate=candidate), self.assertRaisesRegex(ValueError, 'candidate'):
                validate_request(load_inventory(), 'example-node-product', 'release-npm',
                                 'a' * 40, 'v1.2.3', require_published=False,
                                 candidate_run=candidate)

    def test_release_tags_have_one_canonical_version_identity(self):
        for tag in ['v01.2.3', 'v1.02.3', 'v1.2.03', 'v1.2.3+build', 'v1.2.3-01',
                    'v1.2.3-alpha..1', 'v1.2.3-', 'v١.2.3', 'v1.2.3\n']:
            with self.subTest(tag=tag), self.assertRaisesRegex(ValueError, 'version tag'):
                validate_request(load_inventory(), 'bijux-core', 'release-pypi', 'a' * 40, tag)
        for tag in ['v0.1.0', 'v1.2.3-rc.1', 'v12.345.6-a.1']:
            with self.subTest(tag=tag):
                validate_request(load_inventory(), 'bijux-core', 'release-pypi', 'a' * 40, tag)

    def test_publisher_inputs_are_closed_and_case_unambiguous(self):
        policy = workflow_policy()
        document = {'on': {'workflow_dispatch': {'inputs': {'accepted_commit': {'required': True}}}},
                    'jobs': {'publication_admission': policy.publication.controller_admission_job('deploy-docs')}}
        validate_publisher(policy, 'deploy-docs', document)
        for name in ['release_tag', 'candidate_run_id', 'other', 'ACCEPTED_COMMIT']:
            changed = copy.deepcopy(document)
            changed['on']['workflow_dispatch']['inputs'][name] = {'required': True}
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, 'input'):
                validate_publisher(policy, 'deploy-docs', changed)

    def test_publisher_accepted_commit_is_a_required_string(self):
        policy = workflow_policy()
        for declaration in [{'required': True, 'type': 'boolean'},
                            {'required': True, 'type': 'number'}, {'required': False}]:
            document = {'on': {'workflow_dispatch': {'inputs': {'accepted_commit': declaration}}},
                        'jobs': {'publication_admission': policy.publication.controller_admission_job('deploy-docs')}}
            with self.subTest(declaration=declaration), self.assertRaisesRegex(ValueError, 'input|commit'):
                validate_publisher(policy, 'deploy-docs', document)

    def test_pypi_tag_grammar_refuses_normalization_collisions(self):
        for tag in ['v1.2.3-alpha.1', 'v1.2.3-alpha1', 'v1.2.3-RC.1',
                    'v1.2.3-rc1', 'v1.2.3-beta.2', 'v1.2.3-1',
                    'v1.2.3-post1', 'v1.2.3-dev1']:
            with self.subTest(tag=tag), self.assertRaisesRegex(ValueError, 'version tag'):
                validate_request(load_inventory(), 'bijux-core', 'release-pypi', 'a' * 40, tag)
        for tag in ['v1.2.3', 'v1.2.3-a.1', 'v1.2.3-b.2', 'v1.2.3-rc.0',
                    'v1.2.3-post.1', 'v1.2.3-dev.1']:
            with self.subTest(tag=tag):
                validate_request(load_inventory(), 'bijux-core', 'release-pypi', 'a' * 40, tag)
