"""Preserve actual current intents without substituting unavailable legacy history."""
import copy
import hashlib
import json
from types import SimpleNamespace
import unittest

from scripts.publication.images import controller_history
from tests.publication.fixtures import zip_files
from tests.publication import test_image_history as history_fixtures
from tests.validation.fixtures import modules


class ControllerHistoryTests(unittest.TestCase):
    def setUp(self):
        fixture = history_fixtures.ImageHistoryTests(); fixture.setUp(); self.fixture = fixture
        self.run = {'id': 51, 'run_attempt': 1, 'head_sha': 'a' * 40, 'event': 'workflow_dispatch',
                    'head_branch': 'main', 'path': controller_history.CONTROLLER['workflow']}
        self.caller = {'id': 61, 'run_id': 51, 'run_attempt': 1, 'head_sha': 'a' * 40,
                       'name': 'publication / control', 'status': 'completed', 'conclusion': 'success',
                       'started_at': '2026-12-28T12:00:00Z'}
        self.receipt = fixture.row()['receipt']
        self.receipt['controller'] = {'provider': 'github', 'commit_sha': 'a' * 40,
                                     'run_id': 51, 'attempt': 1, 'job_id': 61}
        self.intent = {**copy.deepcopy(self.receipt), 'status': 'dispatching',
                       'remote_write_attempted': True, 'remote_writes': None}
        self.intent.pop('dispatch')
        self.artifacts = modules()[3]; self.body = self.archive(self.receipt, self.intent)
        self.meta = {'id': 71, 'name': 'publication-control-51-1', 'expired': False}
        self.rows = [copy.deepcopy(self.run)]; self.downloads = 0; self.pages_count = 0
        self.sources = {'a' * 40: json.dumps({'env': {
            'PUBLICATION_FOUNDATION_IMAGE_REQUEST': '${{ inputs.foundation_image_request }}'}}).encode(),
            'b' * 40: b'{"env":{}}'}
        self.history = controller_history.History(api=self,
            controller={'workflow_id': 41, 'run_id': 52, 'attempt': 1},
            source_bytes=lambda repo, sha, path: self.sources[sha], parser=json.loads, artifacts=self.artifacts)

    def test_explicit_controller_epoch_excludes_old_source_without_reading_receipts(self):
        self.history.source_filter = lambda revision: False
        self.assertEqual(self.history(), {'complete': True, 'executions': []})
        self.assertEqual(self.downloads, 0)
        self.assertEqual(self.history.observation()['legacy_controller_runs'][0]['receipt_observation'],
                         'outside current controller epoch')

    def archive(self, *states, final=None, extra=None):
        final = states[0] if final is None else final
        encode = lambda value: (json.dumps(value, sort_keys=True, indent=2) + '\n').encode()
        files = {'github-51-1.json': encode(final)}
        for state in states:
            raw = encode(state); files['receipt-history/' + hashlib.sha256(raw).hexdigest() + '.json'] = raw
        files.update(extra or {})
        return zip_files(files)

    def request(self, route):
        self.assertEqual(route, '/actions/runs/51/attempts/1')
        return copy.deepcopy(self.run)

    def pages(self, route, collection):
        if collection == 'workflow_runs':
            self.pages_count += 1
            return {'workflow_runs': copy.deepcopy(self.rows)}
        if collection == 'jobs': return {'jobs': [copy.deepcopy(self.caller)]}
        if collection == 'artifacts': return {'artifacts': [copy.deepcopy(self.meta)] if self.meta else []}
        raise AssertionError(route)

    def artifact(self, identifier, **kwargs):
        self.assertEqual(identifier, 71); self.downloads += 1
        return self.meta, self.body

    def reserve_expansion(self, size): pass

    def test_current_ack_retains_original_intent_and_only_immutable_bytes_are_cached(self):
        result = self.history()
        self.assertEqual(result['executions'], [{'execution': 'github:51:1', 'receipt': self.receipt}])
        self.assertEqual(self.history(), result)
        self.assertEqual(self.downloads, 1); self.assertEqual(self.pages_count, 4)
        self.meta['expired'] = True
        with self.assertRaisesRegex(ValueError, 'artifact changed'): self.history()

    def test_original_unknown_cannot_be_erased_by_confirmed_no_write(self):
        erased = {**copy.deepcopy(self.receipt), 'status': 'blocked',
                  'remote_write_attempted': False, 'remote_writes': False}
        erased.pop('dispatch')
        self.body = self.archive(erased, self.intent)
        with self.assertRaisesRegex(ValueError, 'erases its original possible write'): self.history()
        self.body = self.archive(self.intent)
        result = self.history()
        with self.assertRaisesRegex(ValueError, 'independent readback'):
            self.fixture.reduce(*result['executions'])

    def test_missing_current_receipt_active_caller_and_foreign_owner_refuse(self):
        for corruption in ('missing', 'active', 'foreign'):
            with self.subTest(corruption=corruption):
                self.setUp()
                if corruption == 'missing': self.meta = None
                elif corruption == 'active': self.caller['status'] = 'in_progress'
                else:
                    wrong = copy.deepcopy(self.receipt); wrong['controller']['job_id'] = 62
                    self.body = self.archive(wrong)
                with self.assertRaises(ValueError): self.history()

    def test_legacy_source_is_explicit_unavailable_and_never_a_successful_execution(self):
        self.rows = [{**self.run, 'id': 40, 'head_sha': 'b' * 40}]
        self.assertEqual(self.history(), {'complete': True, 'executions': []})
        observation = self.history.observation()
        self.assertEqual(observation['legacy_history'], 'unavailable')
        self.assertEqual(observation['legacy_controller_runs'][0]['run_id'], 40)
        self.assertEqual(self.downloads, 0)
        self.sources['b' * 40] = b'{"workflow":"release-foundation-image"}'
        self.history.sources.clear()
        with self.assertRaisesRegex(ValueError, 'unrecognized foundation'): self.history()

    def test_whole_run_census_drift_duplicate_or_omitted_original_history_refuses(self):
        for corruption in ('duplicate', 'drift', 'unretained', 'unknown-member', 'changed-ack'):
            with self.subTest(corruption=corruption):
                self.setUp()
                if corruption == 'duplicate': self.rows.append(copy.deepcopy(self.run))
                elif corruption == 'drift':
                    original = self.pages
                    def changed(route, collection):
                        result = original(route, collection)
                        if collection == 'workflow_runs' and self.pages_count == 2:
                            result['workflow_runs'][0]['run_attempt'] = 2
                        return result
                    self.history.api = SimpleNamespace(pages=changed, request=self.request,
                        artifact=self.artifact, reserve_expansion=self.reserve_expansion)
                elif corruption == 'unretained': self.body = self.archive(self.intent, final=self.receipt)
                elif corruption == 'unknown-member': self.body = self.archive(self.receipt, extra={'credentials': b'forbidden'})
                else:
                    wrong = copy.deepcopy(self.receipt); wrong['dispatch']['workflow_run_id'] = 42
                    self.body = self.archive(self.receipt, wrong)
                with self.assertRaises(ValueError): self.history()
