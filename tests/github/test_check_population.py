"""Independent population controls for the accepted check-run observation."""
import copy
import json
import unittest
from unittest.mock import patch

from scripts.github import checks
from tests.github.workflow_fixtures import pr_association

SHA = 'a' * 40


def producer(identifier):
    return {'id': identifier, 'name': 'std / report', 'head_sha': SHA,
            'app': {'id': 15368}, 'status': 'completed', 'conclusion': 'success'}


class CheckPopulationTests(unittest.TestCase):
    def test_suite_enumeration_and_run_reads_share_a_hard_request_budget(self):
        requests = []
        def read(path):
            requests.append(path)
            if '/check-suites?' in path:
                return {'total_count': 20, 'check_suites': [
                    {'id': number, 'head_sha': SHA, 'app': {'id': 15368}}
                    for number in range(1, 21)]}
            return {'total_count': 0, 'check_runs': []}
        with patch.object(checks, 'gh_api_json', side_effect=read), self.assertRaisesRegex(ValueError, 'request budget'):
            checks.check_runs('bijux-canon', SHA)
        self.assertEqual(len(requests), 40)

    def test_changing_suite_census_cannot_be_reported_as_complete(self):
        censuses = 0
        def read(path):
            nonlocal censuses
            if '/check-suites?' in path:
                censuses += 1
                return {'total_count': censuses, 'check_suites': [
                    {'id': number, 'head_sha': SHA, 'app': {'id': 15368}}
                    for number in range(1, censuses + 1)]}
            return {'total_count': 0, 'check_runs': []}
        with patch.object(checks, 'gh_api_json', side_effect=read), self.assertRaisesRegex(ValueError, 'changed'):
            checks.check_runs('bijux-canon', SHA)

    def test_independent_suite_census_detects_aggregate_endpoint_truncation(self):
        def read(path):
            if '/check-suites?' in path:
                return {'total_count': 1001, 'check_suites': [
                    {'id': number, 'head_sha': SHA, 'app': {'id': 15368}}
                    for number in range(1, 101)]}
            number = int(path.rsplit('page=', 1)[1])
            return {'total_count': 1000, 'check_runs': [producer(i)
                    for i in range((number - 1) * 100 + 2, number * 100 + 2)]}
        with patch.object(checks, 'gh_api_json', side_effect=read):
            with self.assertRaises(ValueError):
                checks.check_runs('bijux-canon', SHA)

    def observe(self, pages):
        rows = [row for page in pages if isinstance(page, dict) for row in page.get('check_runs', [])]
        current = max((row for row in rows if type(row.get('id')) is int),
                      key=lambda row: row['id'], default={'id': 1, 'name': 'std / report'})
        workflow_run = {'id': 21, 'workflow_id': 31, 'check_suite_id': 11, 'run_attempt': 1, 'run_number': 2,
                        'name': 'bijux standards', 'path': '.github/workflows/bijux-std.yml',
                        'head_sha': SHA, 'head_branch': 'feature', 'event': 'pull_request',
                        'repository': {'id': 1200062971, 'full_name': 'bijux/bijux-canon'},
                        'head_repository': {'id': 1200062971, 'full_name': 'bijux/bijux-canon'},
                        'pull_requests': [pr_association(7, SHA, 'd' * 40)], 'status': 'completed', 'conclusion': 'success'}
        def read(path):
            if '/actions/runs?' in path:
                return {'total_count': 1, 'workflow_runs': [workflow_run]}
            if path.endswith('/actions/runs/21'):
                return workflow_run
            if path.endswith('/actions/workflows/31'):
                return {'id': 31, 'name': 'bijux standards', 'path': '.github/workflows/bijux-std.yml', 'state': 'active'}
            if '/contents/' in path:
                return {'type': 'file', 'path': '.github/workflows/bijux-std.yml', 'sha': 'e' * 40}
            if '/actions/runs/21/attempts/1/jobs?' in path:
                return {'total_count': 1, 'jobs': [{'id': 41, 'run_id': 21, 'run_attempt': 1, 'run_number': 2,
                    'head_sha': SHA, 'name': current['name'], 'status': 'completed', 'conclusion': 'success',
                    'check_run_url': f"https://api.github.com/repos/bijux/bijux-canon/check-runs/{current['id']}"}]}
            if '/check-suites?' in path:
                if not pages:
                    return None
                empty = pages == [{'total_count': 0, 'check_runs': []}]
                return {'total_count': 0 if empty else 1, 'check_suites': [] if empty else [
                    {'id': 11, 'head_sha': SHA, 'app': {'id': 15368}}]}
            number = int(path.rsplit('page=', 1)[1])
            if number > len(pages):
                return None
            page = copy.deepcopy(pages[number - 1])
            for row in page.get('check_runs', []):
                row.setdefault('check_suite', {'id': 11})
            return page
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
        wrong_suite = producer(1)
        wrong_suite['check_suite'] = {'id': 99}
        with self.assertRaises(ValueError):
            self.observe([{'total_count': 1, 'check_runs': [wrong_suite]}])
