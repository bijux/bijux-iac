"""Independent population controls for the accepted check-run observation."""
import copy
import json
import unittest
from unittest.mock import patch

from scripts.github import checks

SHA = 'a' * 40


def producer(identifier):
    return {'id': identifier, 'name': 'std / report', 'head_sha': SHA,
            'app': {'id': 15368}, 'status': 'completed', 'conclusion': 'success'}


class CheckPopulationTests(unittest.TestCase):
    def observe(self, pages):
        population = iter(pages)
        def read(path):
            try:
                return next(population)
            except StopIteration:
                raise ValueError('observation exhausted its declared pages') from None
        with patch.object(checks, 'gh_api_json', side_effect=read), \
                patch.object(checks.subprocess, 'check_output', return_value=json.dumps(pages)):
            return checks.check_runs('bijux-canon', SHA)

    def test_complete_two_page_population_matches_independent_expected_ids(self):
        rows = [producer(number) for number in range(1, 101)]
        result = self.observe([{'total_count': 101, 'check_runs': rows},
                               {'total_count': 101, 'check_runs': [producer(101)]}])
        self.assertEqual(len(result), 101)
        self.assertEqual({row['id'] for row in result}, set(range(1, 102)))

    def test_only_explicit_zero_total_can_establish_an_empty_population(self):
        self.assertEqual(self.observe([{'total_count': 0, 'check_runs': []}]), [])
        for pages in ([], [{'total_count': 1, 'check_runs': []}], [{'check_runs': []}]):
            with self.subTest(pages=pages), self.assertRaises(ValueError):
                self.observe(pages)

    def test_short_changed_or_excessive_population_is_incomplete(self):
        first = [producer(number) for number in range(1, 101)]
        for pages in ([{'total_count': 2, 'check_runs': [producer(1)]}],
                      [{'total_count': 101, 'check_runs': first}, {'total_count': 102, 'check_runs': [producer(101)]}],
                      [{'total_count': 1001, 'check_runs': []}],
                      [{'total_count': True, 'check_runs': []}]):
            with self.subTest(pages=pages), self.assertRaises(ValueError):
                self.observe(pages)

    def test_duplicate_nonpositive_and_foreign_commit_members_are_invalid(self):
        foreign = producer(1)
        foreign['head_sha'] = 'b' * 40
        for rows in ([producer(1), producer(1)], [producer(0)], [foreign]):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                self.observe([{'total_count': len(rows), 'check_runs': rows}])
