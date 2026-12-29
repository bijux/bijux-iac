"""Only the source-bound current copy/receipt stage may interpret a live claim."""
import copy
from types import SimpleNamespace
import unittest

from scripts.publication.credentials import ACTOR, ACTOR_ID
from scripts.publication.github import claim_reads
from scripts.publication.images import publisher
from tests.publication import test_image_claims as claim_fixtures


class PublisherClaimStageTests(unittest.TestCase):
    def setUp(self):
        fixture = claim_fixtures.ImageClaimTests(); fixture.setUp()
        self.contract = fixture.contract; self.subject = fixture.image.subject(contract=self.contract)
        run = {'id': 71, 'run_attempt': 1, 'repository': {'id': self.subject['repository_id']},
            'workflow_id': 81, 'check_suite_id': 91, 'head_sha': 'a' * 40, 'head_branch': 'main',
            'event': 'workflow_dispatch', 'path': '.github/workflows/release-foundation-image.yml',
            'actor': {'id': ACTOR_ID, 'login': ACTOR}, 'triggering_actor': {'id': ACTOR_ID},
            'status': 'in_progress', 'conclusion': None, 'run_started_at': '2026-12-28T19:00:00Z'}
        self.frame = {'repository': {'id': self.subject['repository_id'], 'full_name': self.subject['repository'],
            'owner': {'id': 222414480}, 'default_branch': 'main', 'private': False,
            'archived': False, 'disabled': False}, 'run': run, 'attempt': copy.deepcopy(run),
            'jobs': {'total_count': 6, 'jobs': []}, 'checks': {'total_count': 6, 'check_runs': []}}
        for index, name in enumerate(publisher.JOBS[:-1]):
            status = 'in_progress' if index == 5 else 'completed'
            conclusion = None if index == 5 else 'success' if index == 0 else 'skipped'
            url = 'https://api.github.com/repos/bijux/bijux-std/check-runs/' + str(101 + index)
            job = {'id': 201 + index, 'name': name, 'run_id': 71, 'run_attempt': 1,
                'head_sha': 'a' * 40, 'check_run_url': url, 'status': status, 'conclusion': conclusion,
                'created_at': '2026-12-28T19:00:00Z',
                'started_at': None if conclusion == 'skipped' else '2026-12-28T19:00:01Z',
                'completed_at': '2026-12-28T19:00:02Z' if conclusion == 'success' else None}
            self.frame['jobs']['jobs'].append(job)
            self.frame['checks']['check_runs'].append({'id': 101 + index, 'name': name, 'url': url,
                'head_sha': 'a' * 40, 'app': {'id': 15368, 'slug': 'github-actions'},
                'check_suite': {'id': 91}, 'status': status, 'conclusion': conclusion})

    def invoke(self, frame=None, purpose='copy'):
        return publisher.observe(frame or self.frame, self.subject, contract=self.contract,
                                 run_id=71, attempt=1, purpose=purpose)

    def queued(self, frame, *, check=False):
        row = {'id': 207, 'name': publisher.JOBS[-1], 'run_id': 71, 'run_attempt': 1,
            'head_sha': 'a' * 40, 'status': 'queued', 'conclusion': None,
            'created_at': '2026-12-28T19:00:00Z', 'started_at': None, 'completed_at': None,
            'check_run_url': None}
        if check:
            row['check_run_url'] = 'https://api.github.com/repos/bijux/bijux-std/check-runs/107'
            frame['checks']['check_runs'].append({'id': 107, 'url': row['check_run_url'],
                'name': row['name'], 'head_sha': 'a' * 40, 'app': {'id': 15368, 'slug': 'github-actions'},
                'check_suite': {'id': 91}, 'status': 'queued', 'conclusion': None})
            frame['checks']['total_count'] += 1
        frame['jobs']['jobs'].append(row); frame['jobs']['total_count'] += 1
        return row

    def receipt(self):
        frame = copy.deepcopy(self.frame)
        frame['jobs']['jobs'][-1].update(status='completed', conclusion='success', completed_at='2026-12-28T19:00:03Z')
        frame['checks']['check_runs'][-1].update(status='completed', conclusion='success')
        row = self.queued(frame, check=True)
        row.update(status='in_progress', started_at='2026-12-28T19:00:04Z')
        frame['checks']['check_runs'][-1]['status'] = 'in_progress'
        return frame

    def test_copy_admits_only_current_promote_and_known_unscheduled_or_queued_receipt(self):
        self.assertEqual(self.invoke()['run_id'], 71)
        for check in (False, True):
            frame = copy.deepcopy(self.frame); self.queued(frame, check=check)
            with self.subTest(check=check): self.assertEqual(self.invoke(frame)['attempt'], 1)

    def test_missing_dependency_failed_prepare_or_executed_candidate_never_qualifies(self):
        for index in range(6):
            frame = copy.deepcopy(self.frame); frame['jobs']['jobs'].pop(index); frame['jobs']['total_count'] -= 1
            with self.subTest(index=index), self.assertRaises(ValueError): self.invoke(frame)
        for index, status in ((0, 'failure'), (1, 'success')):
            frame = copy.deepcopy(self.frame); frame['jobs']['jobs'][index]['conclusion'] = status
            frame['checks']['check_runs'][index]['conclusion'] = status
            with self.subTest(index=index), self.assertRaises(ValueError): self.invoke(frame)

    def test_release_owner_cannot_have_started_before_promote_finishes(self):
        frame = copy.deepcopy(self.frame); row = self.queued(frame, check=True)
        row.update(status='in_progress', started_at='2026-12-28T19:00:01Z')
        frame['checks']['check_runs'][-1]['status'] = 'in_progress'
        with self.assertRaises(ValueError): self.invoke(frame)
        row.update(status='queued', started_at=None); frame['checks']['check_runs'][-1]['status'] = 'queued'
        frame['checks']['check_runs'][-1]['app']['id'] = 1
        with self.assertRaises(ValueError): self.invoke(frame)

    def test_release_receipt_requires_all_seven_native_owners_and_successful_copy(self):
        self.assertEqual(self.invoke(self.receipt(), purpose='release-receipt')['run_id'], 71)
        with self.assertRaises(ValueError): self.invoke(purpose='release-receipt')
        frame = self.receipt(); frame['jobs']['jobs'][5]['conclusion'] = 'failure'
        frame['checks']['check_runs'][5]['conclusion'] = 'failure'
        with self.assertRaises(ValueError): self.invoke(frame, purpose='release-receipt')

    def test_wrong_actor_source_attempt_app_suite_and_old_execution_refuse(self):
        for key in ('actor', 'source', 'attempt', 'app', 'suite', 'time'):
            frame = copy.deepcopy(self.frame)
            if key == 'actor': frame['run']['actor']['id'] = 222414480
            elif key == 'source': frame['run']['head_sha'] = 'f' * 40
            elif key == 'attempt': frame['jobs']['jobs'][5]['run_attempt'] = True
            elif key == 'app': frame['checks']['check_runs'][5]['app']['id'] = 1
            elif key == 'suite': frame['checks']['check_runs'][5]['check_suite']['id'] = 1
            else: frame['jobs']['jobs'][5]['started_at'] = '2026-12-27T19:00:00Z'
            with self.subTest(key=key), self.assertRaises(ValueError): self.invoke(frame)


class ClaimArtifactReadTests(unittest.TestCase):
    def test_exact_name_query_has_complete_stable_total_and_distinct_members(self):
        name = 'foundation-image-claim-' + 'a' * 64; routes = []
        def request(route):
            routes.append(route)
            return {'total_count': 1, 'artifacts': [{'id': 1, 'name': name}]}
        self.assertEqual(claim_reads.claim_artifacts(SimpleNamespace(request=request), name), [{'id': 1, 'name': name}])
        self.assertEqual(routes, ['/actions/artifacts?name=' + name + '&per_page=100&page=1'])
        for value in ({'total_count': 2, 'artifacts': [{'id': 1, 'name': name}]},
                {'total_count': 2, 'artifacts': [{'id': 1, 'name': name}, {'id': 1, 'name': name}]},
                {'total_count': 1, 'artifacts': [{'id': 1, 'name': 'unrelated'}]}):
            with self.subTest(value=value), self.assertRaises(ValueError):
                claim_reads.claim_artifacts(SimpleNamespace(request=lambda route: value), name)

    def test_query_cannot_target_another_repo_name_or_caller_page_expression(self):
        reader = object.__new__(claim_reads.Reader)
        name = 'foundation-image-claim-' + 'a' * 64
        self.assertIn(name, reader.route('bijux/bijux-iac', '/actions/artifacts?name=' + name + '&per_page=100&page=1'))
        for repository, suffix in [('bijux/bijux-std', '/actions/artifacts?name=' + name + '&per_page=100&page=1'),
                ('bijux/bijux-iac', '/actions/artifacts?name=arbitrary&per_page=100&page=1'),
                ('bijux/bijux-iac', '/actions/artifacts?name=' + name + '&per_page=100&page=01'),
                ('bijux/bijux-iac', '/actions/artifacts?name=' + name + '&per_page=100&page=1&page=2')]:
            with self.subTest(suffix=suffix), self.assertRaises(ValueError): reader.route(repository, suffix)


if __name__ == '__main__':
    unittest.main()
