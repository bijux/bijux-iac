from __future__ import annotations

import copy
from datetime import datetime, timezone
import hashlib
import io
import json
import sys
import unittest
import zipfile
from unittest.mock import patch

from scripts.execution import workflow_review as custody
from scripts.execution.decision_binding import create_review
from tests.execution.test_decision_binding import NOW, SOURCE, planned


def timestamp(value):
    return datetime.fromtimestamp(value, timezone.utc).isoformat().replace('+00:00', 'Z')


class WorkflowReviewTests(unittest.TestCase):
    def setUp(self):
        self.review = create_review(planned(), SOURCE, now=NOW)
        self.archive = self.zip_body({'review.json': json.dumps(self.review)})
        self.run = {'id': 101, 'run_attempt': 1, 'workflow_id': 12,
                    'path': SOURCE['workflow'], 'event': 'workflow_dispatch', 'head_branch': 'main',
                    'head_sha': SOURCE['sha'], 'status': 'completed', 'conclusion': 'success',
                    'repository': {'id': 7, 'full_name': SOURCE['repository']},
                    'head_repository': {'id': 7, 'full_name': SOURCE['repository']},
                    'created_at': timestamp(NOW - 10), 'run_started_at': timestamp(NOW - 5),
                    'updated_at': timestamp(NOW + 10)}
        self.artifact = {'id': 33, 'name': 'governance-review-101-1', 'expired': False,
                         'digest': 'sha256:' + hashlib.sha256(self.archive).hexdigest(),
                         'created_at': timestamp(NOW + 1), 'updated_at': timestamp(NOW + 1),
                         'workflow_run': {'id': 101, 'head_sha': SOURCE['sha'], 'head_branch': 'main',
                                          'repository_id': 7, 'head_repository_id': 7}}
        self.page = {'total_count': 1, 'artifacts': [self.artifact]}

    @staticmethod
    def zip_body(files):
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, 'w') as archive:
            for name, value in files.items():
                archive.writestr(name, value)
        return stream.getvalue()

    def read(self, path):
        if path.endswith('/attempts/1'):
            return copy.deepcopy(self.run)
        if '/artifacts?' in path:
            return copy.deepcopy(self.page)
        if '/actions/workflows/' in path:
            return {'id': 12, 'path': SOURCE['workflow']}
        if path == 'repos/bijux/bijux-iac':
            return {'id': 7, 'full_name': SOURCE['repository']}
        raise AssertionError('unexpected read: ' + path)

    def fetch(self, **changes):
        return custody.read_review_artifact('101', '1', SOURCE['sha'], current_run='303', now=NOW + 30, **changes)

    def test_prior_successful_attempt_and_immutable_artifact_bind_the_source(self):
        with patch.object(custody, '_read_json', side_effect=self.read), \
                patch.object(custody, '_read_archive', return_value=self.archive):
            review, provenance = self.fetch()
        self.assertEqual(review, self.review)
        self.assertEqual(provenance['artifact_id'], 33)
        self.assertEqual(provenance['source'], SOURCE)

    def test_wrong_run_source_result_attempt_or_missing_origin_never_admits(self):
        original = copy.deepcopy(self.run)
        for field, value in [('event', 'pull_request'), ('path', 'foreign.yml'), ('head_branch', 'branch'),
                             ('head_sha', 'e' * 40), ('workflow_id', 99), ('run_attempt', 2), ('id', 102),
                             ('status', 'in_progress'), ('conclusion', 'failure'),
                             ('repository', {'id': 7, 'full_name': 'foreign/repo'}),
                             ('head_repository', {'id': 8, 'full_name': SOURCE['repository']}),
                             ('run_started_at', timestamp(NOW + 50)), ('updated_at', timestamp(NOW + 50))]:
            self.run = {**copy.deepcopy(original), field: value}
            with self.subTest(field=field), patch.object(custody, '_read_json', side_effect=self.read), \
                    patch.object(custody, '_read_archive', return_value=self.archive):
                with self.assertRaises(ValueError):
                    self.fetch()

    def test_missing_duplicate_expired_or_foreign_artifact_never_admits(self):
        original = copy.deepcopy(self.artifact)
        for artifacts in [[], [original, original], [{**original, 'expired': True}],
                          [{**original, 'name': 'governance-review-101-2'}],
                          [{**original, 'workflow_run': {**original['workflow_run'], 'repository_id': 8}}],
                          [{**original, 'created_at': timestamp(NOW - 20)}]]:
            self.page = {'total_count': len(artifacts), 'artifacts': artifacts}
            with self.subTest(artifacts=artifacts), patch.object(custody, '_read_json', side_effect=self.read), \
                    patch.object(custody, '_read_archive', return_value=self.archive):
                with self.assertRaises(ValueError):
                    self.fetch()

    def test_incomplete_or_changing_pagination_refuses_instead_of_assuming_absence(self):
        self.page = {'total_count': 101, 'artifacts': [self.artifact]}
        with patch.object(custody, '_read_json', side_effect=self.read), \
                patch.object(custody, '_read_archive', return_value=self.archive):
            with self.assertRaises(ValueError):
                self.fetch()

    def test_self_reference_and_unbounded_or_noncanonical_ids_refuse_before_reads(self):
        for run, attempt, current in [('101', '1', '101'), ('0', '1', '303'),
                                      ('101', '../1', '303'), ('1' * 40, '1', '303'), ('101', '01', '303')]:
            with self.subTest(run=run, attempt=attempt), patch.object(custody, '_read_json') as reads:
                with self.assertRaises(ValueError):
                    custody.read_review_artifact(run, attempt, SOURCE['sha'], current_run=current, now=NOW)
                reads.assert_not_called()

    def test_archive_digest_member_location_size_and_descriptor_source_are_checked(self):
        other_review = {**self.review, 'source': {**SOURCE, 'attempt': 2}}
        for archive in [b'not a zip', self.zip_body({'../review.json': '{}'}),
                        self.zip_body({'review.json': '{}', 'extra': 'unreviewed'}),
                        self.zip_body({'review.json': 'x' * (1024 * 1024 + 1)}),
                        self.zip_body({'review.json': json.dumps(other_review)})]:
            self.artifact['digest'] = 'sha256:' + hashlib.sha256(archive).hexdigest()
            with self.subTest(length=len(archive)), patch.object(custody, '_read_json', side_effect=self.read), \
                    patch.object(custody, '_read_archive', return_value=archive):
                with self.assertRaises(ValueError):
                    self.fetch()
        self.artifact['digest'] = 'sha256:' + 'f' * 64
        with patch.object(custody, '_read_json', side_effect=self.read), \
                patch.object(custody, '_read_archive', return_value=self.archive):
            with self.assertRaises(ValueError):
                self.fetch()

    def test_command_reader_bounds_output_time_and_exit_status(self):
        for program in ["import sys; sys.stdout.write('x' * 100)", 'import time; time.sleep(2)', 'raise SystemExit(2)']:
            with self.subTest(program=program):
                with self.assertRaises(ValueError):
                    custody.bounded_command([sys.executable, '-c', program], maximum=16, timeout=0.1)
        self.assertEqual(custody.bounded_command([sys.executable, '-c', "print('ok')"], maximum=16), b'ok\n')

    def test_all_artifact_pages_are_required_and_matching_final_page_can_be_selected(self):
        first = [{**copy.deepcopy(self.artifact), 'id': index + 100, 'name': f'unrelated-{index}'} for index in range(100)]
        def pages(path):
            if '/artifacts?' in path:
                return {'total_count': 101, 'artifacts': first if path.endswith('page=1') else [self.artifact]}
            return self.read(path)
        with patch.object(custody, '_read_json', side_effect=pages), \
                patch.object(custody, '_read_archive', return_value=self.archive):
            review, origin = self.fetch()
        self.assertEqual(origin['artifact_id'], 33)
        self.assertEqual(review, self.review)
        def changing_pages(path):
            if path.endswith('page=2'):
                return {'total_count': 100, 'artifacts': []}
            return pages(path)
        with patch.object(custody, '_read_json', side_effect=changing_pages), \
                patch.object(custody, '_read_archive', return_value=self.archive):
            with self.assertRaisesRegex(ValueError, 'inventory'):
                self.fetch()

    def test_primary_transport_uses_only_the_dedicated_read_token_and_fixed_host(self):
        import os
        with patch.dict(os.environ, {'GH_TOKEN': 'fixture-administration', 'BIJUX_REVIEW_READ_TOKEN': 'fixture-reader',
                                     'BIJUX_GITHUB_READ_URL': '', 'GH_HOST': 'foreign.invalid'}), \
                patch.object(custody, 'bounded_command', return_value=b'{}') as read:
            custody._read_json('repos/bijux/bijux-iac')
        command = read.call_args.args[0]
        self.assertEqual(command, ['gh', 'api', '--hostname', 'github.com', 'repos/bijux/bijux-iac'])
        self.assertEqual(read.call_args.kwargs['environment']['GH_TOKEN'], 'fixture-reader')
        self.assertEqual(read.call_args.kwargs['environment']['GH_HOST'], 'github.com')
        for token, loopback in [('', ''), ('fixture-reader', 'http://127.0.0.1:1234/api/v3')]:
            with patch.dict(os.environ, {'BIJUX_REVIEW_READ_TOKEN': token, 'BIJUX_GITHUB_READ_URL': loopback}), \
                    patch.object(custody, 'bounded_command') as read:
                with self.assertRaises(ValueError):
                    custody._read_json('repos/bijux/bijux-iac')
                read.assert_not_called()

    def test_only_explicit_protected_preflight_can_publish_a_sanitized_descriptor(self):
        import os
        from pathlib import Path
        import tempfile
        with tempfile.TemporaryDirectory(dir=custody.ROOT / 'artifacts') as directory:
            root = Path(directory)
            event = root / 'event.json'
            event.write_text(json.dumps({'inputs': {'operation': 'preflight'}}))
            environment = {'GITHUB_EVENT_PATH': str(event), 'GITHUB_SHA': SOURCE['sha'],
                           'GITHUB_REPOSITORY': SOURCE['repository'], 'GITHUB_EVENT_NAME': 'workflow_dispatch',
                           'GITHUB_REF': 'refs/heads/main', 'GITHUB_RUN_ID': '101', 'GITHUB_RUN_ATTEMPT': '1',
                           'GITHUB_WORKFLOW_REF': f"{SOURCE['repository']}/{SOURCE['workflow']}@refs/heads/main"}
            with patch.dict(os.environ, environment), patch.object(custody, 'ROOT', root):
                review = custody.publish_review(planned(), now=NOW)
                saved = json.loads((root / 'artifacts/governance/review.json').read_text())
                self.assertEqual(saved, review)
                self.assertEqual(review['source'], SOURCE)
                self.assertNotIn('plan_digest', review['decision'])
                self.assertNotIn('terraform_workspace', review['decision'])
                for operation in ['apply', 'verify-credential', '', None]:
                    event.write_text(json.dumps({'inputs': {'operation': operation}}))
                    with self.assertRaisesRegex(ValueError, 'explicit protected preflight'):
                        custody.publish_review(planned(), now=NOW)
                event.write_text(json.dumps({'inputs': {'operation': 'preflight'}}))
                for key, value in [('GITHUB_REPOSITORY', 'foreign/repository'), ('GITHUB_REF', 'refs/heads/other'),
                                   ('GITHUB_EVENT_NAME', 'pull_request'), ('GITHUB_WORKFLOW_REF', 'foreign.yml')]:
                    with patch.dict(os.environ, {key: value}), self.assertRaises(ValueError):
                        custody.publish_review(planned(), now=NOW)
