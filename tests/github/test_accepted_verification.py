"""Select accepted PR heads at a mocked producer-qualification boundary."""
import copy
import unittest
from unittest.mock import patch

from scripts.github import checks
from scripts.inventory.repositories import load_inventory
from scripts.inventory.workflows import merged_workflow_execution
from tests.github.workflow_fixtures import manifest_response, producer_source, workflow_directory

MAIN = 'a' * 40
HEAD = 'b' * 40
REPOSITORY = {'id': 1200062971, 'full_name': 'bijux/bijux-canon', 'default_branch': 'main'}


class AcceptedVerificationTests(unittest.TestCase):
    def setUp(self):
        self.inventory = load_inventory()
        self.inventory['repositories'] = [repo for repo in self.inventory['repositories'] if repo['name'] == 'bijux-canon']
        self.repository = self.inventory['repositories'][0]
        self.contexts = self.repository['governance']['branch_protection']['required_status_checks']
        self.main = {'sha': MAIN, 'parents': [{'sha': 'c' * 40}, {'sha': HEAD}]}
        self.pr = {'number': 31, 'state': 'closed', 'merged_at': '2026-10-11T12:00:00Z',
                   'merge_commit_sha': MAIN, 'head': {'sha': HEAD, 'ref': 'feature', 'repo': dict(REPOSITORY)}, 'base': {'ref': 'main', 'sha': 'c' * 40, 'repo': dict(REPOSITORY)},
                   'user': {'login': 'bijux'}}
        self.policy = merged_workflow_execution(self.inventory, self.repository)
        self.runs = [{'id': number, 'head_sha': HEAD, 'name': context,
                      'app': {'id': 15368}, 'status': 'completed', 'conclusion': 'success',
                      'producer': producer_source(context, HEAD, main=MAIN, number=31, base='c' * 40)}
                     for number, context in enumerate(self.contexts, 1)]

    def evidence(self, *, main=None, prs=None, policy=None, runs=None, current=None):
        responses = manifest_response(self.policy if policy is None else policy)
        observed_runs = copy.deepcopy(self.runs if runs is None else runs)
        if runs is None and prs and len(prs) == 1 and isinstance(prs[0].get('head'), dict):
            for row in observed_runs:
                row['producer']['head_branch'] = prs[0]['head'].get('ref', 'feature')
                row['producer']['pull_request_sources'][0]['head']['ref'] = row['producer']['head_branch']
        with patch.object(checks, 'gh_api_json', side_effect=[dict(REPOSITORY), self.main if main is None else main,
                           [self.pr] if prs is None else prs, responses, workflow_directory(), {'sha': MAIN} if current is None else current, dict(REPOSITORY)]), \
                patch.object(checks, 'check_runs', return_value=observed_runs) as observed:
            receipt = checks.producer_evidence(self.inventory)
        return receipt, observed

    def test_current_normal_merge_uses_only_its_verified_pr_head(self):
        receipt, observed = self.evidence()
        self.assertEqual(receipt['status'], 'producers-verified')
        observed.assert_called_once_with('bijux-canon', HEAD, required_contexts=set(self.contexts), accepted_pr=self.pr)
        row = receipt['repositories'][0]
        self.assertEqual(row['verification_source'], 'accepted-pull-request')
        self.assertEqual(row['accepted_pr']['merge_commit'], MAIN)
        self.assertTrue(all(check['commit'] == HEAD for check in row['checks']))
        self.assertFalse(receipt['remote_writes'])

    def test_direct_squash_rebase_and_unrelated_merge_cannot_borrow_pr_success(self):
        for parents in ([], [{'sha': HEAD}], [{'sha': 'c' * 40}, {'sha': 'd' * 40}], [None, None]):
            with self.subTest(parents=parents):
                main = dict(self.main, parents=parents)
                receipt, observed = self.evidence(main=main)
                self.assertEqual(receipt['status'], 'producers-unverified')
                observed.assert_not_called()
        older = dict(self.pr, merge_commit_sha='e' * 40)
        for prs in ([], [older], [self.pr, self.pr]):
            with self.subTest(prs=prs):
                receipt, observed = self.evidence(prs=prs)
                self.assertEqual(receipt['status'], 'producers-unverified')
                observed.assert_not_called()

    def test_unadopted_consumer_policy_cannot_establish_pr_only_verification(self):
        for key in self.policy:
            policy = dict(self.policy)
            del policy[key]
            with self.subTest(key=key):
                receipt, observed = self.evidence(policy=policy)
                self.assertEqual(receipt['status'], 'producers-unverified')
                self.assertIn('has not adopted', receipt['errors'][0])
                observed.assert_not_called()

    def test_dependency_notice_and_skipped_checks_never_establish_verification(self):
        bot = copy.deepcopy(self.pr)
        bot['user']['login'] = 'dependabot[bot]'
        receipt, observed = self.evidence(prs=[bot])
        self.assertEqual(receipt['status'], 'producers-unverified')
        self.assertIn('notification', receipt['errors'][0])
        observed.assert_not_called()
        lock_proposal = copy.deepcopy(self.pr)
        lock_proposal['user']['login'] = 'github-actions[bot]'
        lock_proposal['head']['ref'] = 'automation/dependency-lock-refresh'
        receipt, observed = self.evidence(prs=[lock_proposal])
        self.assertEqual(receipt['status'], 'producers-unverified')
        observed.assert_not_called()
        lock_proposal['head']['ref'] = 'automation/documentation-preview'
        receipt, _ = self.evidence(prs=[lock_proposal])
        self.assertEqual(receipt['status'], 'producers-verified')
        for conclusion in ('skipped', 'failure', 'cancelled', None):
            runs = copy.deepcopy(self.runs)
            runs[0]['conclusion'] = conclusion
            if conclusion is None:
                runs[0]['status'] = 'in_progress'
            with self.subTest(conclusion=conclusion):
                receipt, _ = self.evidence(runs=runs)
                self.assertEqual(len(receipt['errors']), 1)
        notices = [dict(run, name='unverified dependency / ' + run['name']) for run in self.runs]
        receipt, _ = self.evidence(runs=notices)
        self.assertEqual(len(receipt['errors']), len(self.contexts))

    def test_latest_failed_or_foreign_check_cannot_borrow_older_success(self):
        for change in ({'id': 999, 'conclusion': 'failure'}, {'head_sha': 'd' * 40}, {'app': {'id': 999}}):
            runs = copy.deepcopy(self.runs)
            if 'id' in change:
                runs.append(dict(runs[0], **change))
            else:
                runs[0].update(change)
            with self.subTest(change=change):
                receipt, _ = self.evidence(runs=runs)
                self.assertEqual(len(receipt['errors']), 1)

    def test_wrong_repository_and_changed_base_cannot_establish_accepted_source(self):
        for change in ({'sha': 'd' * 40}, {'repo': {**REPOSITORY, 'full_name': 'foreign/repository'}},
                       {'repo': None}, {'ref': 'other'}):
            pr = copy.deepcopy(self.pr)
            pr['base'].update(change)
            with self.subTest(change=change):
                receipt, observed = self.evidence(prs=[pr])
                self.assertEqual(receipt['status'], 'producers-unverified')
                observed.assert_not_called()

    def test_moving_main_cannot_reuse_a_completed_observation(self):
        for current in ({'sha': 'd' * 40}, {}, None):
            if current is None:
                continue
            with self.subTest(current=current):
                receipt, _ = self.evidence(current=current)
                self.assertEqual(receipt['status'], 'producers-unverified')
                self.assertIn('main changed', receipt['errors'][0])

    def test_wrong_pr_event_branch_or_association_cannot_supply_accepted_checks(self):
        for change in ({'event': 'push'}, {'event': 'pull_request_target'}, {'event': 'workflow_dispatch'},
                       {'head_branch': 'other'}, {'pull_requests': []}, {'pull_requests': [32]},
                       {'workflow_path': '.github/workflows/untrusted.yml'},
                       {'workflow_blob_sha': 'f' * 40}, {'repository_id': 99}, {'run_attempt': True}):
            with self.subTest(change=change):
                runs = copy.deepcopy(self.runs)
                runs[0]['producer'].update(change)
                receipt, _ = self.evidence(runs=runs)
                self.assertEqual(len(receipt['errors']), 1)
                self.assertNotIn(runs[0]['name'], [row['context'] for row in receipt['repositories'][0]['checks']])

    def test_missing_qualified_provenance_is_nonaccepting(self):
        runs = copy.deepcopy(self.runs)
        del runs[0]['producer']
        receipt, _ = self.evidence(runs=runs)
        self.assertEqual(len(receipt['errors']), 1)

    def test_unrelated_optional_outcomes_remain_diagnostics(self):
        optional = dict(self.runs[0], id=999, name='publish / optional', conclusion='failure',
                        output={'text': 'optional-private-output-marker'})
        receipt, _ = self.evidence(runs=self.runs + [optional])
        self.assertEqual(receipt['status'], 'producers-verified')
        self.assertNotIn('publish / optional', [row['context'] for row in receipt['repositories'][0]['checks']])
        observed = receipt['repositories'][0]['observed_checks']
        self.assertEqual(next(row for row in observed if row['id'] == 999)['conclusion'], 'failure')
        self.assertNotIn('output', next(row for row in observed if row['id'] == 999))

    def test_accepted_pr_head_repository_must_match_the_observed_workflow_source(self):
        for repository in (None, {'id': 99, 'full_name': 'bijux/bijux-canon'},
                           {'id': REPOSITORY['id'], 'full_name': 'foreign/repository'},
                           {'id': True, 'full_name': 'bijux/bijux-canon'}):
            pr = copy.deepcopy(self.pr)
            pr['head']['repo'] = repository
            with self.subTest(repository=repository):
                receipt, _ = self.evidence(prs=[pr])
                self.assertEqual(receipt['status'], 'producers-unverified')
                self.assertEqual(receipt['repositories'][0]['checks'], [])

    def test_recorded_pr_base_and_head_must_match_the_accepted_merge_source(self):
        for side, change in (('base', {'sha': 'f' * 40}), ('head', {'sha': 'f' * 40}),
                             ('base', {'ref': 'other'}), ('head', {'ref': 'other'}),
                             ('base', {'repo': {'id': 99}}), ('head', {'repo': {'id': 99}})):
            runs = copy.deepcopy(self.runs)
            association = {'number': 31,
                'head': {'sha': HEAD, 'ref': 'feature', 'repo': {'id': REPOSITORY['id']}},
                'base': {'sha': 'c' * 40, 'ref': 'main', 'repo': {'id': REPOSITORY['id']}}}
            association[side].update(change)
            runs[0]['producer']['pull_request_sources'] = [association]
            with self.subTest(side=side, change=change):
                receipt, _ = self.evidence(runs=runs)
                self.assertEqual(len(receipt['errors']), 1)
