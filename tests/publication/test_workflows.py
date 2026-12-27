"""Bind publisher filenames and bytes to a complete immutable source tree."""

import base64
import copy
import unittest

from scripts.publication import workflows
from tests.publication.fixtures import workflow_fixture


class PublisherWorkflowTests(unittest.TestCase):
    def test_both_extensions_bind_the_exact_file_and_immutable_bytes(self):
        for extension in ['yml', 'yaml']:
            tree, content = workflow_fixture({'name': 'docs', 'jobs': {'docs': {}}}, extension=extension)
            calls = []

            def read(path):
                calls.append(path)
                return tree if '/git/trees/' in path else content

            filename, document = workflows.read_publisher(read, 'bijux.github.io', 'deploy-docs', 'a' * 40)
            self.assertEqual(filename, 'deploy-docs.' + extension)
            self.assertEqual(document, {'name': 'docs', 'jobs': {'docs': {}}})
            self.assertEqual(calls, ['repos/bijux/bijux.github.io/git/trees/' + 'a' * 40 + '?recursive=1',
                                    'repos/bijux/bijux.github.io/contents/.github/workflows/' + filename + '?ref=' + 'a' * 40])

    def test_unavailable_missing_duplicate_and_aliased_population_refuses_before_content(self):
        tree, _ = workflow_fixture({})
        row = tree['tree'][0]
        for changed in [None, {}, {'truncated': True, 'tree': [row]},
                        {'truncated': False, 'tree': []},
                        {'truncated': False, 'tree': [row, row]},
                        {'truncated': False, 'tree': [row, {**row, 'path': row['path'].replace('.yml', '.yaml')}]},
                        {'truncated': False, 'tree': [{**row, 'mode': '120000'}]}]:
            calls = []

            def read(path):
                calls.append(path)
                return changed

            with self.subTest(changed=changed), self.assertRaises(ValueError):
                workflows.read_publisher(read, 'bijux.github.io', 'deploy-docs', 'a' * 40)
            self.assertEqual(len(calls), 1)

    def test_changed_identity_or_bytes_cannot_borrow_the_tree_entry(self):
        tree, content = workflow_fixture({'name': 'docs'})
        for change in [{'path': '.github/workflows/other.yml'}, {'sha': 'b' * 40},
                       {'type': 'symlink'}, {'encoding': 'raw'}, {'content': '!!!'},
                       {'content': base64.b64encode(b'name: altered').decode()}]:
            responses = [copy.deepcopy(tree), {**content, **change}]
            with self.subTest(change=change), self.assertRaises(ValueError):
                workflows.read_publisher(lambda _: responses.pop(0), 'bijux.github.io', 'deploy-docs', 'a' * 40)
