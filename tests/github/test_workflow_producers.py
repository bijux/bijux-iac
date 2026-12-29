"""Bind check results to the current Actions workflow run and attempt."""
import copy
import json
import unittest
from unittest.mock import patch

from scripts.github import checks
from scripts.inventory.repositories import load_inventory
from scripts.inventory.workflows import merged_workflow_execution
from tests.github.workflow_fixtures import manifest_response, pr_association, workflow_directory

SHA = 'a' * 40
REPOSITORY = {'id': 1200062971, 'full_name': 'bijux/bijux-canon'}
PATH = '.github/workflows/bijux-std.yml'


class WorkflowProducerTests(unittest.TestCase):
    def setUp(self):
        self.check = {'id': 101, 'name': 'std / report', 'head_sha': SHA,
                      'app': {'id': 15368}, 'check_suite': {'id': 11},
                      'status': 'completed', 'conclusion': 'success'}
        self.run = {'id': 21, 'workflow_id': 31, 'check_suite_id': 11, 'run_attempt': 2, 'run_number': 2,
                    'name': 'bijux standards', 'path': PATH, 'head_sha': SHA, 'head_branch': 'main',
                    'event': 'push', 'repository': dict(REPOSITORY),
                    'head_repository': dict(REPOSITORY), 'pull_requests': [],
                    'status': 'completed', 'conclusion': 'success'}
        self.workflow = {'id': 31, 'name': 'bijux standards', 'path': PATH, 'state': 'active'}
        self.job = {'id': 41, 'run_id': 21, 'run_attempt': 2, 'head_sha': SHA,
                    'name': 'std / report', 'check_run_url': 'https://api.github.com/repos/bijux/bijux-canon/check-runs/101',
                    'status': 'completed', 'conclusion': 'success'}
        self.requests = []
        self.details = []
        self.jobs = None
        self.listed = None
        self.run_collection = None
        self.source = {'type': 'file', 'path': PATH, 'sha': 'e' * 40}

    def read(self, path):
        self.requests.append(path)
        if '/commits/' in path:
            return {'total_count': 1, 'check_suites': [{'id': 11, 'head_sha': SHA, 'app': {'id': 15368}}]}
        if '/check-suites/11/check-runs?' in path:
            return {'total_count': 1, 'check_runs': [copy.deepcopy(self.check)]}
        if '/actions/runs?' in path:
            if self.run_collection is not None:
                return copy.deepcopy(self.run_collection)
            return {'total_count': 1, 'workflow_runs': [copy.deepcopy(self.run if self.listed is None else self.listed)]}
        if path.endswith('/actions/runs/21'):
            return copy.deepcopy(self.details.pop(0) if self.details else self.run)
        if path.endswith('/actions/workflows/31'):
            return copy.deepcopy(self.workflow)
        if '/contents/' in path:
            return copy.deepcopy(self.source)
        if '/actions/runs/21/attempts/2/jobs?' in path:
            if self.jobs is not None:
                page = int(path.rsplit('page=', 1)[1])
                return copy.deepcopy(self.jobs[page - 1])
            return {'total_count': 1, 'jobs': [copy.deepcopy(self.job)]}
        self.fail('unexpected read: ' + path)

    def observe(self):
        with patch.object(checks, 'gh_api_json', side_effect=self.read):
            return checks.check_runs('bijux-canon', SHA)

    def observe_with_unrelated_failure(self, required_contexts, optional_context):
        optional_check = {**self.check, 'id': 102, 'name': optional_context,
                          'check_suite': {'id': 12}, 'conclusion': 'failure'}
        optional_run = {**self.run, 'id': 22, 'workflow_id': 32, 'check_suite_id': 12,
                        'path': '.github/workflows/release-ghcr.yml', 'conclusion': 'failure'}
        original = self.read
        def read(path):
            if '/commits/' in path:
                return {'total_count': 2, 'check_suites': [
                    {'id': number, 'head_sha': SHA, 'app': {'id': 15368}} for number in (11, 12)]}
            if '/check-suites/12/' in path:
                return {'total_count': 1, 'check_runs': [optional_check]}
            if '/actions/runs?' in path and 'check_suite_id=12&' in path:
                return {'total_count': 1, 'workflow_runs': [optional_run]}
            if path.endswith('/actions/runs/22'):
                return optional_run
            return original(path)
        with patch.object(checks, 'gh_api_json', side_effect=read):
            return checks.check_runs('bijux-canon', SHA, required_contexts=required_contexts)

    def test_unrelated_failed_publication_does_not_block_required_producer(self):
        result = self.observe_with_unrelated_failure({'std / report'}, 'publish / ghcr')
        self.assertIn('producer', result[0])
        self.assertNotIn('producer', result[1])
        self.assertEqual(result[1]['conclusion'], 'failure')

    def test_approval_context_scope_ignores_failed_main_duty(self):
        self.check['name'] = self.job['name'] = 'policy / pr approval'
        result = self.observe_with_unrelated_failure({'policy / pr approval'}, 'std / report')
        self.assertIn('producer', result[0])
        self.assertNotIn('producer', result[1])
        self.assertEqual(result[1]['conclusion'], 'failure')

    def test_pr_only_context_failure_on_main_does_not_block_main_verification(self):
        self.run.update(event='push', head_branch='main', pull_requests=[])
        result = self.observe_with_unrelated_failure({'std / report'}, 'policy / pr approval')
        self.assertIn('producer', result[0])
        self.assertNotIn('producer', result[1])

    def test_current_attempt_retains_workflow_run_and_job_identity(self):
        row = self.observe()[0]
        self.assertIn('producer', row)
        self.assertEqual(row['producer']['workflow_id'], 31)
        self.assertEqual(row['producer']['workflow_path'], PATH)
        self.assertEqual(row['producer']['run_id'], 21)
        self.assertEqual(row['producer']['run_attempt'], 2)
        self.assertEqual(row['producer']['job_id'], 41)

    def test_workflow_blob_is_read_at_the_exact_observed_source(self):
        row = self.observe()[0]
        self.assertIn('workflow_blob_sha', row['producer'])
        self.assertEqual(row['producer']['workflow_blob_sha'], 'e' * 40)
        self.assertIn(f'repos/bijux/bijux-canon/contents/{PATH}?ref={SHA}', self.requests)

    def test_missing_or_foreign_workflow_blob_is_nonaccepting(self):
        for source in ({}, {'type': 'symlink', 'path': PATH, 'sha': 'e' * 40},
                       {'type': 'file', 'path': '.github/workflows/other.yml', 'sha': 'e' * 40},
                       {'type': 'file', 'path': PATH, 'sha': None}):
            with self.subTest(source=source):
                self.source = source
                with self.assertRaises(ValueError):
                    self.observe()

    def test_foreign_or_untyped_workflow_run_identity_is_nonaccepting(self):
        for change in ({'id': True}, {'workflow_id': 0}, {'check_suite_id': 99}, {'run_attempt': False},
                       {'run_number': None}, {'run_number': True}, {'run_number': 0},
                       {'head_sha': 'b' * 40}, {'head_branch': None}, {'event': None},
                       {'repository': {**REPOSITORY, 'id': 99}},
                       {'head_repository': {**REPOSITORY, 'full_name': 'foreign/repository'}},
                       {'path': '.github/workflows/../untrusted.yml'}):
            with self.subTest(change=change):
                original = self.run
                self.run = {**original, **change}
                with self.assertRaises(ValueError):
                    self.observe()
                self.run = original

    def test_workflow_detail_must_match_run_and_be_active(self):
        for change in ({'id': True}, {'id': 99}, {'name': 'other'}, {'path': '.github/workflows/other.yml'},
                       {'state': 'disabled_manually'}):
            with self.subTest(change=change):
                original = self.workflow
                self.workflow = {**original, **change}
                with self.assertRaises(ValueError):
                    self.observe()
                self.workflow = original

    def test_stale_foreign_or_conflicting_jobs_cannot_prove_a_check(self):
        for change in ({'id': False}, {'run_id': True}, {'run_id': 22}, {'run_attempt': 1},
                       {'head_sha': 'b' * 40}, {'name': 'other'}, {'status': 'in_progress'},
                       {'conclusion': 'failure'},
                       {'check_run_url': 'https://api.github.com/repos/foreign/repository/check-runs/101'}):
            with self.subTest(change=change):
                original = self.job
                self.job = {**original, **change}
                with self.assertRaises(ValueError):
                    self.observe()
                self.job = original

    def test_listed_success_does_not_hide_a_current_retry(self):
        self.listed = copy.deepcopy(self.run)
        for status, conclusion in (('in_progress', None), ('completed', 'failure'), ('completed', 'cancelled')):
            with self.subTest(status=status, conclusion=conclusion):
                self.run.update(run_attempt=3, status=status, conclusion=conclusion)
                with self.assertRaises(ValueError):
                    self.observe()

    def test_run_detail_can_supply_additional_fields_without_changing_identity(self):
        self.listed = copy.deepcopy(self.run)
        self.run['referenced_workflows'] = []
        self.assertEqual(self.observe()[0]['producer']['run_attempt'], 2)

    def test_attempt_change_during_job_collection_is_nonaccepting(self):
        self.details = [copy.deepcopy(self.run), {**self.run, 'run_attempt': 3, 'status': 'queued', 'conclusion': None}]
        with self.assertRaises(ValueError):
            self.observe()

    def test_unavailable_current_attempt_preserves_checks_only_as_diagnostics(self):
        self.run.update(status='in_progress', conclusion=None)
        with self.assertRaises(ValueError) as unavailable:
            self.observe()
        self.assertTrue(hasattr(unavailable.exception, 'checks'))
        self.assertEqual(unavailable.exception.checks[0]['id'], 101)
        self.assertNotIn('producer', unavailable.exception.checks[0])

    def test_unavailable_attempt_receipt_retains_known_checks_without_accepting(self):
        inventory = load_inventory()
        inventory['repositories'] = [row for row in inventory['repositories'] if row['name'] == 'bijux-canon']
        policy = merged_workflow_execution(inventory, inventory['repositories'][0])
        main = {'sha': 'c' * 40, 'parents': [{'sha': 'd' * 40}, {'sha': SHA}]}
        pr = {'number': 7, 'state': 'closed', 'merged_at': '2026-12-27T00:00:00Z',
              'merge_commit_sha': main['sha'], 'head': {'sha': SHA, 'ref': 'feature', 'repo': dict(REPOSITORY)},
              'base': {'sha': 'd' * 40, 'ref': 'main', 'repo': {**REPOSITORY, 'default_branch': 'main'}},
              'user': {'login': 'bijux'}}
        def read(path):
            if path == 'repos/bijux/bijux-canon':
                return {**REPOSITORY, 'default_branch': 'main'}
            if path.endswith('/commits/main'):
                return main
            if '/pulls?' in path:
                return [pr]
            if '/contents/.github/standards/' in path:
                return manifest_response(policy, commit=main['sha'])
            if '/contents/.github/workflows?' in path:
                return workflow_directory()
            return self.read(path)
        self.check.update(output={'summary': 'private-output-marker', 'text': 'private-output-marker'},
                          private_payload={'secret': 'private-field-marker'},
                          details_url='https://private.example/private-url-marker')
        self.check['app']['private_payload'] = 'private-app-marker'
        self.check['check_suite']['private_payload'] = 'private-suite-marker'
        self.run.update(status='in_progress', conclusion=None)
        with patch.object(checks, 'gh_api_json', side_effect=read):
            receipt = checks.producer_evidence(inventory)
        self.assertEqual(receipt['status'], 'producers-unverified')
        self.assertEqual(receipt['repositories'][0]['checks'], [])
        self.assertIn('observed_checks', receipt['repositories'][0])
        self.assertEqual(receipt['repositories'][0]['observed_checks'][0]['id'], 101)
        serialized = json.dumps(receipt)
        for marker in ('private-output-marker', 'private-field-marker', 'private-url-marker',
                       'private-app-marker', 'private-suite-marker'):
            self.assertNotIn(marker, serialized)
        self.assertEqual(receipt['repositories'][0]['observed_checks'][0], {
            'id': 101, 'name': 'std / report', 'head_sha': SHA, 'status': 'completed',
            'conclusion': 'success', 'app': {'id': 15368}, 'check_suite': {'id': 11}})

    def healthy_pr_receipt(self, *, references=(), recorded_base='d' * 40):
        inventory = load_inventory()
        inventory['repositories'] = [row for row in inventory['repositories'] if row['name'] == 'bijux-canon']
        contexts = inventory['repositories'][0]['governance']['branch_protection']['required_status_checks']
        policy = merged_workflow_execution(inventory, inventory['repositories'][0])
        main = {'sha': 'c' * 40, 'parents': [{'sha': 'd' * 40}, {'sha': SHA}]}
        pr = {'number': 7, 'state': 'closed', 'merged_at': '2026-12-27T00:00:00Z',
              'merge_commit_sha': main['sha'], 'head': {'sha': SHA, 'ref': 'feature', 'repo': dict(REPOSITORY)},
              'base': {'sha': 'd' * 40, 'ref': 'main', 'repo': {**REPOSITORY, 'default_branch': 'main'}},
              'user': {'login': 'bijux'}}
        self.run.update(event='pull_request', head_branch='feature', path='.github/workflows/verify.yml',
                        name='repo / verify', pull_requests=[pr_association(7, SHA, recorded_base)],
                        referenced_workflows=list(references))
        self.workflow.update(path=self.run['path'], name=self.run['name'])
        self.source['path'] = self.run['path']
        rows = [{**self.check, 'id': number, 'name': context} for number, context in enumerate(contexts, 101)]
        jobs = [{**self.job, 'id': number + 100, 'name': row['name'],
                 'check_run_url': f"https://api.github.com/repos/bijux/bijux-canon/check-runs/{row['id']}"}
                for number, row in enumerate(rows, 101)]
        def read(path):
            self.requests.append(path)
            if path == 'repos/bijux/bijux-canon':
                return {**REPOSITORY, 'default_branch': 'main'}
            if path.endswith('/commits/main'):
                return main
            if '/pulls?' in path:
                return [pr]
            if '/contents/.github/standards/' in path:
                return manifest_response(policy, commit=main['sha'])
            if '/contents/.github/workflows?' in path:
                return workflow_directory()
            if '/check-suites/11/check-runs?' in path:
                return {'total_count': len(rows), 'check_runs': rows}
            if '/attempts/2/jobs?' in path:
                return {'total_count': len(jobs), 'jobs': jobs}
            return self.read(path)
        with patch.object(checks, 'gh_api_json', side_effect=read):
            return checks.producer_evidence(inventory)

    def test_healthy_pr_jobs_cannot_pass_without_immutable_root_execution_proof(self):
        self.check['output'] = {'summary': 'pr-private-output-marker'}
        self.run['private_context'] = 'pr-private-run-marker'
        receipt = self.healthy_pr_receipt()
        self.assertEqual(receipt['status'], 'producers-unverified')
        self.assertEqual(receipt['repositories'][0]['checks'], [])
        self.assertIn('immutable executed pull request workflow revision', receipt['errors'][0])
        self.assertEqual(len(receipt['repositories'][0]['observed_checks']), 5)
        source = receipt['repositories'][0]['source_evidence']
        self.assertEqual(source['pull_request_sources'][0]['base']['sha'], 'd' * 40)
        self.assertEqual(source['pull_request_sources'][0]['head']['sha'], SHA)
        self.assertEqual(source['execution_status'], 'unavailable')
        self.assertNotIn('pr-private-output-marker', json.dumps(receipt))
        self.assertNotIn('pr-private-run-marker', json.dumps(receipt))
        self.assertFalse(any('/contents/.github/workflows/verify.yml?' in path for path in self.requests))

    def test_local_or_external_callee_sha_cannot_substitute_for_root_revision(self):
        for path in ('bijux/bijux-canon/.github/workflows/ci.yml', 'bijux/bijux-std/.github/workflows/runtime.yml'):
            references = [{'path': path + '@' + 'f' * 40, 'sha': 'f' * 40, 'ref': 'refs/pull/7/merge'}]
            with self.subTest(path=path):
                receipt = self.healthy_pr_receipt(references=references)
                self.assertEqual(receipt['status'], 'producers-unverified')
                self.assertEqual(receipt['repositories'][0]['checks'], [])

    def test_recorded_ancestry_is_checked_before_missing_root_proof_and_retained_safely(self):
        receipt = self.healthy_pr_receipt(recorded_base='f' * 40)
        self.assertEqual(receipt['status'], 'producers-unverified')
        self.assertIn('recorded pull request source differs from the accepted merge', receipt['errors'][0])
        self.assertIn('source_evidence', receipt['repositories'][0])
        source = receipt['repositories'][0]['source_evidence']
        self.assertEqual(source['pull_request_sources'][0]['base']['sha'], 'f' * 40)
        self.assertEqual(source['pull_request_sources'][0]['head']['sha'], SHA)
        self.assertNotIn('output', source)

    def test_malformed_outcomes_cannot_carry_private_payloads_into_receipts(self):
        for owner, field in ((self.check, 'status'), (self.check, 'conclusion'),
                             (self.run, 'status'), (self.run, 'conclusion')):
            with self.subTest(owner='check' if owner is self.check else 'run', field=field):
                original = owner[field]
                owner[field] = {'private_payload': 'malformed-outcome-private-marker'}
                try:
                    receipt = self.healthy_pr_receipt(recorded_base='f' * 40)
                    self.assertEqual(receipt['status'], 'producers-unverified')
                    self.assertNotIn('malformed-outcome-private-marker', json.dumps(receipt))
                finally:
                    owner[field] = original

    def test_push_root_revision_does_not_assert_reusable_closure(self):
        self.run.update(event='push', head_branch='main', pull_requests=[], referenced_workflows=[{
            'path': 'bijux/bijux-std/.github/workflows/runtime.yml@' + 'f' * 40, 'sha': 'f' * 40}])
        source = self.observe()[0]['producer']
        self.assertIn('execution_revision', source)
        self.assertEqual(source['execution_revision'], SHA)
        self.assertEqual(source['reusable_closure'], 'unverified')

    def test_complete_two_page_jobs_match_the_exact_check_url(self):
        other = [{**self.job, 'id': number, 'name': 'other',
                  'check_run_url': f'https://api.github.com/repos/bijux/bijux-canon/check-runs/{number}'}
                 for number in range(1000, 1100)]
        self.jobs = [{'total_count': 101, 'jobs': other}, {'total_count': 101, 'jobs': [self.job]}]
        self.assertEqual(self.observe()[0]['producer']['job_id'], 41)

    def test_incomplete_duplicate_or_excessive_jobs_never_prove_a_check(self):
        for pages in ([{'total_count': 2, 'jobs': [self.job]}],
                      [{'total_count': 2, 'jobs': [self.job, self.job]}],
                      [{'total_count': 1001, 'jobs': []}],
                      [{'total_count': True, 'jobs': [self.job]}],
                      [{'total_count': 0, 'jobs': []}]):
            with self.subTest(pages=pages):
                self.jobs = pages
                with self.assertRaises(ValueError):
                    self.observe()

    def test_missing_ambiguous_or_incomplete_workflow_run_lookup_is_nonaccepting(self):
        for response in ({'total_count': 0, 'workflow_runs': []},
                         {'total_count': 2, 'workflow_runs': [self.run]},
                         {'total_count': 2, 'workflow_runs': [self.run, self.run]},
                         {'total_count': 1001, 'workflow_runs': []},
                         {'workflow_runs': [self.run]}):
            with self.subTest(response=response):
                self.run_collection = response
                with self.assertRaises(ValueError):
                    self.observe()

    def test_actions_qualification_shares_the_check_request_budget(self):
        requests = []
        contexts = ('policy / github', 'policy / pr approval', 'std / standard', 'std / report', 'verification-ready')
        def context(number):
            return contexts[(number - 1) % len(contexts)]
        def read(path):
            requests.append(path)
            if '/commits/' in path:
                return {'total_count': 9, 'check_suites': [
                    {'id': number, 'head_sha': SHA, 'app': {'id': 15368}} for number in range(1, 10)]}
            if '/check-suites/' in path:
                number = int(path.split('/check-suites/')[1].split('/')[0])
                return {'total_count': 1, 'check_runs': [
                    {**self.check, 'id': number, 'name': context(number), 'check_suite': {'id': number}}]}
            if '/actions/runs?' in path:
                number = int(path.split('check_suite_id=')[1].split('&')[0])
                return {'total_count': 1, 'workflow_runs': [{**self.run, 'id': number, 'workflow_id': number, 'check_suite_id': number}]}
            if '/actions/workflows/' in path:
                return {**self.workflow, 'id': int(path.rsplit('/', 1)[1])}
            if '/contents/' in path:
                return self.source
            if '/jobs?' in path:
                number = int(path.split('/actions/runs/')[1].split('/')[0])
                return {'total_count': 1, 'jobs': [{**self.job, 'run_id': number, 'name': context(number),
                    'check_run_url': f'https://api.github.com/repos/bijux/bijux-canon/check-runs/{number}'}]}
            number = int(path.rsplit('/', 1)[1])
            return {**self.run, 'id': number, 'workflow_id': number, 'check_suite_id': number}
        with patch.object(checks, 'gh_api_json', side_effect=read), self.assertRaisesRegex(ValueError, 'request budget'):
            checks.check_runs('bijux-canon', SHA)
        self.assertEqual(len(requests), 40)

    def test_newer_workflow_run_without_checks_cannot_borrow_an_older_green_run(self):
        original_read = self.read
        pending = {**self.run, 'id': 22, 'check_suite_id': 12, 'run_number': 3,
                   'status': 'queued', 'conclusion': None}
        def read(path):
            if '/commits/' in path:
                return {'total_count': 2, 'check_suites': [
                    {'id': number, 'head_sha': SHA, 'app': {'id': 15368}} for number in (11, 12)]}
            if '/check-suites/12/' in path:
                return {'total_count': 0, 'check_runs': []}
            if '/actions/runs?' in path and 'check_suite_id=12&' in path:
                return {'total_count': 1, 'workflow_runs': [pending]}
            if path.endswith('/actions/runs/22'):
                return pending
            return original_read(path)
        with patch.object(checks, 'gh_api_json', side_effect=read), self.assertRaises(ValueError):
            checks.check_runs('bijux-canon', SHA)
