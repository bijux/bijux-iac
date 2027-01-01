"""New source identities do not borrow unknown retired controller outcomes."""
import io
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from scripts.publication.history import GITHUB_AUTHORITY_HEADS, controller_history, require_new_github_source
from scripts.publication.native import PublicRead


class GitHubEpochTests(unittest.TestCase):
    def test_new_foundation_source_reconciles_only_native_history(self):
        for name, anchor in GITHUB_AUTHORITY_HEADS.items():
            with self.subTest(name=name):
                request = SimpleNamespace(repository=name, commit='a' * 40)
                paths = []
                def read(path):
                    paths.append(path)
                    return {'status': 'ahead', 'ahead_by': 1, 'merge_base_commit': {'sha': anchor}}
                receipt = {}
                native = {'complete': True, 'executions': []}
                with patch('scripts.publication.history.gitlab_history', side_effect=AssertionError('GitLab read')), \
                     patch('scripts.publication.history.github_history', return_value=native) as github:
                    result = controller_history(None, {'provider': 'github'}, request=request,
                                                read=read, observation=receipt)
                self.assertEqual(result, native)
                github.assert_called_once()
                self.assertEqual(paths, [f'repos/bijux/{name}/compare/{anchor}...{"a" * 40}?per_page=1'])
                self.assertEqual(receipt['history_scope']['source_commit'], 'a' * 40)
                self.assertIn('unresolved', receipt['history_scope']['legacy_history'])

    def test_old_unknown_and_unrelated_sources_never_become_new_history(self):
        anchor = GITHUB_AUTHORITY_HEADS['bijux-std']
        for repository, revision in [('bijux-unknown', 'a' * 40), ('bijux-std', anchor),
                                     ('bijux-std', 'main'), ('bijux-std', None)]:
            with self.subTest(repository=repository, revision=revision), self.assertRaises(ValueError):
                require_new_github_source(SimpleNamespace(repository=repository, commit=revision), lambda _: {})
        request = SimpleNamespace(repository='bijux-std', commit='a' * 40)
        for value in (None, {}, {'status': 'identical', 'ahead_by': 0, 'merge_base_commit': {'sha': anchor}},
                      {'status': 'ahead', 'ahead_by': True, 'merge_base_commit': {'sha': anchor}},
                      {'status': 'ahead', 'ahead_by': 1, 'merge_base_commit': {'sha': 'b' * 40}}):
            with self.subTest(value=value), self.assertRaises(ValueError):
                require_new_github_source(request, lambda _: value)

    def test_gitlab_transport_is_only_retained_for_explicit_legacy_controller(self):
        legacy = {'provider': 'gitlab'}
        with patch('scripts.publication.history.gitlab_history', return_value={'complete': True, 'executions': []}) as old, \
             patch('scripts.publication.history.github_history', side_effect=AssertionError('GitHub read')):
            controller_history(None, legacy)
        old.assert_called_once()

    def test_github_comparison_needs_no_legacy_provider(self):
        class Response(io.BytesIO):
            status = 200
            def geturl(self):
                return self.url
        class Opener:
            def open(self, request, timeout):
                response = Response(b'{"status":"ahead","detail":"' + b'x' * 1_050_000 + b'"}')
                response.url = request.full_url
                return response
        reader = PublicRead(root='/unavailable-legacy-source')
        reader.opener = Opener()
        anchor = GITHUB_AUTHORITY_HEADS['bijux-std']
        with patch('scripts.publication.native.load_provider', side_effect=AssertionError('legacy source')):
            response = reader(f'repos/bijux/bijux-std/compare/{anchor}...{"a" * 40}?per_page=1')
            self.assertEqual(response['status'], 'ahead')
            self.assertEqual(len(response['detail']), 1_050_000)
            with self.assertRaisesRegex(ValueError, 'Unsupported'):
                reader(f'repos/bijux/bijux-std/compare/{"b" * 40}...{"a" * 40}?per_page=1')


if __name__ == '__main__':
    unittest.main()
