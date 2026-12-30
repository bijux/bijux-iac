"""Bind publisher bytes through the complete immutable directory chain."""
import base64
import copy
import unittest

from scripts.publication import workflows
from tests.publication.fixtures import workflow_directory_fixture

COMMIT = 'a' * 40
PREFIX = 'repos/bijux/bijux.github.io'


class PublisherWorkflowTests(unittest.TestCase):
    def test_both_extensions_ignore_unrelated_recursive_tree_size(self):
        for extension in ('yml', 'yaml'):
            fixture = workflow_directory_fixture({'name': 'docs', 'jobs': {'docs': {}}}, extension=extension)
            fixture['/git/trees/' + '1' * 40]['tree'].append(
                {'path': 'large-unrelated-tree', 'type': 'tree', 'mode': '040000', 'sha': '4' * 40})
            calls = []
            def read(path):
                calls.append(path)
                if 'recursive=' in path:
                    return {'truncated': True, 'tree': []}
                return copy.deepcopy(fixture[path.removeprefix(PREFIX)])
            filename, document = workflows.read_publisher(read, 'bijux.github.io', 'deploy-docs', COMMIT)
            self.assertEqual(filename, 'deploy-docs.' + extension)
            self.assertEqual(document, {'name': 'docs', 'jobs': {'docs': {}}})
            self.assertEqual(len(calls), 5)
            self.assertTrue(all('recursive=' not in path for path in calls))
            self.assertIn('/git/commits/' + COMMIT, calls[0])
            self.assertIn('/contents/.github/workflows/' + filename + '?ref=' + COMMIT, calls[-1])

    def test_missing_truncated_duplicate_or_substituted_directories_refuse(self):
        original = workflow_directory_fixture({})
        root_key = '/git/trees/' + '1' * 40
        github_key = '/git/trees/' + '2' * 40
        target_key = '/git/trees/' + '3' * 40
        mutations = [('/git/commits/' + COMMIT, {'sha': 'b' * 40, 'tree': {'sha': '1' * 40}}),
                     (root_key, None), (root_key, {'sha': '1' * 40, 'truncated': True, 'tree': []}),
                     (root_key, {'sha': '1' * 40, 'truncated': False, 'tree': []}),
                     (root_key, {**original[root_key], 'sha': 'f' * 40}),
                     (github_key, {**original[github_key], 'tree': original[github_key]['tree'] * 2}),
                     (github_key, {**original[github_key], 'tree': [{**original[github_key]['tree'][0], 'mode': '120000'}]}),
                     (target_key, {**original[target_key], 'truncated': True}),
                     (target_key, {**original[target_key], 'tree': []}),
                     (target_key, {**original[target_key], 'tree': [{**original[target_key]['tree'][0], 'mode': '120000'}]}),
                     (target_key, {**original[target_key], 'tree': original[target_key]['tree'] * 2})]
        for key, value in mutations:
            fixture = copy.deepcopy(original); fixture[key] = value
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                workflows.read_publisher(lambda path: fixture[path.removeprefix(PREFIX)], 'bijux.github.io', 'deploy-docs', COMMIT)

    def test_ambiguous_extensions_and_changed_identity_refuse(self):
        original = workflow_directory_fixture({'name': 'docs'})
        target = '/git/trees/' + '3' * 40
        row = original[target]['tree'][0]
        changed = copy.deepcopy(original)
        changed[target]['tree'].append({**row, 'path': 'deploy-docs.yaml'})
        with self.assertRaisesRegex(ValueError, 'ambiguous'):
            workflows.read_publisher(lambda path: changed[path.removeprefix(PREFIX)], 'bijux.github.io', 'deploy-docs', COMMIT)
        content_key = '/contents/.github/workflows/deploy-docs.yml?ref=' + COMMIT
        for mutation in ({'path': '.github/workflows/other.yml'}, {'sha': 'b' * 40},
                         {'type': 'symlink'}, {'encoding': 'raw'}, {'content': '!!!'},
                         {'content': base64.b64encode(b'name: altered').decode()}):
            fixture = copy.deepcopy(original); fixture[content_key].update(mutation)
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                workflows.read_publisher(lambda path: fixture[path.removeprefix(PREFIX)], 'bijux.github.io', 'deploy-docs', COMMIT)
