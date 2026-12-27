"""Distinguish complete publisher discovery and each destination's trust."""

import base64
import json
import unittest
from unittest.mock import patch

from scripts.github import publication
from scripts.inventory.publication import workflow_policy
from scripts.inventory.authority import GITHUB_IDENTITIES


class PublisherDiscoveryTests(unittest.TestCase):
    def document(self, workflow):
        inputs = {'accepted_commit': {'required': True}}
        if workflow != 'deploy-docs':
            inputs['release_tag'] = {'required': True}
        return {'on': {'workflow_dispatch': {'inputs': inputs}},
                'jobs': {'publication_admission': workflow_policy().publication.controller_admission_job(workflow)}}

    def test_both_extensions_are_recognized_and_duplicate_identity_refuses(self):
        policy = workflow_policy()
        declaration = {'deploy-docs': {}}
        document = self.document('deploy-docs')
        for extension in ['yml', 'yaml']:
            with self.subTest(extension=extension):
                self.assertEqual(publication.publication_mismatches(
                    policy, declaration, {'deploy-docs.' + extension: document}), [])
        failures = publication.publication_mismatches(policy, declaration,
            {'deploy-docs.yml': document, 'deploy-docs.yaml': document})
        self.assertTrue(any('ambiguous' in value for value in failures), failures)

    def test_every_distinct_destination_gets_its_own_trust_observation(self):
        model = {'repositories': [{'name': 'bijux-std'}]}
        declarations = {'bijux-std': {'deploy-docs': {}, 'release-ghcr': {}}}
        documents = {name + '.yml': self.document(name) for name in declarations['bijux-std']}
        paths = []

        def read(path):
            paths.append(path)
            if path.endswith('/commits/main'):
                return {'sha': 'a' * 40}
            if '/git/trees/' in path:
                return {'truncated': False, 'tree': [
                    {'path': '.github/workflows/' + name, 'type': 'blob',
                     'mode': '100644', 'sha': str(index) * 40}
                    for index, name in enumerate(documents, 1)]}
            if '/git/blobs/' in path:
                index = int(path[-1]) - 1
                return {'content': base64.b64encode(json.dumps(list(documents.values())[index]).encode()).decode()}
            if path in {'repos/bijux/bijux-std', 'repos/bijux/bijux.github.io'}:
                name = path.rsplit('/', 1)[-1]
                return {'id': GITHUB_IDENTITIES[name], 'full_name': 'bijux/' + name, 'default_branch': 'main'}
            if path.endswith('/actions/variables/BIJUX_PUBLICATION_ACTOR_ID'):
                return {'value': '123' if '/bijux.github.io/' in path else '999'}
            raise AssertionError(path)

        with patch.object(publication, 'publisher_declarations', return_value=declarations), \
                patch.object(publication, 'documentation_destination', return_value={'repository': 'bijux.github.io', 'path': '/standards/'}), \
                patch.object(publication, 'gh_api_json', side_effect=read):
            receipt = publication.audit(model, '123')
        trust = [path for path in paths if '/actions/variables/' in path]
        self.assertEqual(set(trust), {
            'repos/bijux/bijux.github.io/actions/variables/BIJUX_PUBLICATION_ACTOR_ID',
            'repos/bijux/bijux-std/actions/variables/BIJUX_PUBLICATION_ACTOR_ID'})
        self.assertEqual(receipt['status'], 'drift')
        self.assertTrue(any('bijux-std' in value and 'trust' in value for value in receipt['mismatches']))

    def test_no_response_and_authoritative_empty_remain_distinct(self):
        model = {'repositories': [{'name': 'bijux-std'}]}
        with patch.object(publication, 'publisher_declarations', return_value={'bijux-std': {}}):
            with patch.object(publication, 'gh_api_json', side_effect=ValueError('unavailable')):
                missing = publication.audit(model, '123')
            with patch.object(publication, 'gh_api_json', side_effect=[{'sha': 'a' * 40}, {'truncated': False, 'tree': []}]):
                empty = publication.audit(model, '123')
        self.assertEqual(missing['status'], 'drift')
        self.assertEqual(empty['status'], 'converged')
        self.assertIn('unavailable', missing['mismatches'][0])

    def test_unavailable_tree_shapes_are_retained_as_unavailable(self):
        model = {'repositories': [{'name': 'bijux-std'}]}
        for tree in [None, {}, {'truncated': False, 'tree': None},
                     {'truncated': True, 'tree': []}]:
            with self.subTest(tree=tree), \
                    patch.object(publication, 'publisher_declarations', return_value={'bijux-std': {}}), \
                    patch.object(publication, 'gh_api_json', side_effect=[{'sha': 'a' * 40}, tree]):
                receipt = publication.audit(model, '123')
                self.assertEqual(receipt['status'], 'drift')
                self.assertEqual(receipt['repositories'][0]['workflow_discovery']['status'], 'unavailable')

    def test_foreign_or_hidden_destination_identity_never_borrows_trust(self):
        model = {'repositories': [{'name': 'bijux-std'}]}
        for identity in [None, {}, {'id': True},
                         {'id': GITHUB_IDENTITIES['bijux-std'], 'full_name': 'other/bijux-std', 'default_branch': 'main'}]:
            with self.subTest(identity=identity), \
                    patch.object(publication, 'publisher_declarations', return_value={'bijux-std': {'release-ghcr': {}}}), \
                    patch.object(publication, 'gh_api_json', side_effect=[{'sha': 'a' * 40}, {'truncated': False, 'tree': []}, identity]) as read:
                receipt = publication.audit(model, '123')
                destination = receipt['repositories'][0]['destinations']['bijux-std']
                self.assertEqual(destination['identity'], 'unavailable')
                self.assertEqual(destination['trust'], 'unavailable')
                self.assertEqual(read.call_count, 3)
                self.assertTrue(any('identity' in value for value in receipt['mismatches']))

    def test_duplicate_nonpublisher_stems_do_not_invent_a_publication_conflict(self):
        document = {'on': {'push': {}}, 'jobs': {'test': {'steps': [{'run': 'python -m unittest'}]}}}
        self.assertEqual(publication.publication_mismatches(workflow_policy(), {},
            {'read-check.yml': document, 'read-check.yaml': document}), [])

    def test_yaml_publisher_with_real_dependent_publish_job_is_admitted(self):
        document = self.document('deploy-docs')
        document['jobs']['publish'] = {
            'needs': ['publication_admission'],
            'if': "${{ needs.publication_admission.result == 'success' && (success()) }}",
            'steps': [{'uses': 'actions/deploy-pages@' + 'a' * 40}],
        }
        self.assertEqual(publication.publication_mismatches(workflow_policy(),
            {'deploy-docs': {'mode': 'manual-only', 'controller': 'iac'}},
            {'deploy-docs.yaml': document}), [])
