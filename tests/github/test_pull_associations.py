"""An accepted merge requires the complete bounded associated PR population."""
import unittest
from unittest.mock import patch

from scripts.github import checks


class AssociatedPullTests(unittest.TestCase):
    def test_complete_pages_retain_unique_associations(self):
        first = [{'number': number} for number in range(1, 101)]
        with patch.object(checks, 'gh_api_json', side_effect=[first, [{'number': 101}]]) as read:
            result = checks.associated_pulls('bijux-core', 'a' * 40)
        self.assertEqual([row['number'] for row in result], list(range(1, 102)))
        self.assertIn('page=2', read.call_args_list[1].args[0])

    def test_incomplete_malformed_and_duplicate_pages_refuse(self):
        full = [{'number': number} for number in range(1, 101)]
        for pages in ([full, [full[0]]], [full, {'message': 'unavailable'}],
                      [[{'number': True}]], [[None]],
                      [[{'number': 100 * page + number} for number in range(1, 101)] for page in range(10)]):
            with self.subTest(pages=len(pages)), patch.object(checks, 'gh_api_json', side_effect=pages):
                with self.assertRaises(ValueError):
                    checks.associated_pulls('bijux-core', 'a' * 40)

    def test_time_budget_refuses_late_response(self):
        with patch.object(checks.time, 'monotonic', side_effect=[0, 1, 91]), \
                patch.object(checks, 'gh_api_json', return_value=[]):
            with self.assertRaisesRegex(ValueError, 'time budget'):
                checks.associated_pulls('bijux-core', 'a' * 40)
