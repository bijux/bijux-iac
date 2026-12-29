"""The accepted policy declaration is bound to its requested source and blob."""
import copy
import unittest
from unittest.mock import patch

from scripts.github.checks import verify_remote_execution
from tests.github.workflow_fixtures import manifest_response


class DeclarationIdentityTests(unittest.TestCase):
    def test_valid_and_substituted_declarations(self):
        policy = {'main_verification': 'existing-events'}
        original = manifest_response(policy)
        with patch('scripts.github.checks.gh_api_json', return_value=original) as read:
            self.assertEqual(verify_remote_execution('bijux-canon', 'a' * 40, policy)['name'], 'bijux-canon')
        self.assertIn('ref=' + 'a' * 40, read.call_args.args[0])
        changes = ({'path': 'other'}, {'type': 'symlink'}, {'name': 'other'},
                   {'url': original['url'].replace('bijux-canon', 'bijux-core')},
                   {'url': original['url'].replace('a' * 40, 'b' * 40)},
                   {'git_url': original['git_url'] + '0'}, {'sha': '0' * 40},
                   {'size': original['size'] + 1}, {'content': original['content'][:-4] + 'AAAA'})
        for change in changes:
            value = copy.deepcopy(original); value.update(change)
            with self.subTest(change=change), patch('scripts.github.checks.gh_api_json', return_value=value):
                with self.assertRaises(ValueError):
                    verify_remote_execution('bijux-canon', 'a' * 40, policy)
