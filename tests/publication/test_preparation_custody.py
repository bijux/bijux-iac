"""Preserve bounded pre-writer invocation custody without inventing an intent."""
import contextlib
import copy
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts.inventory.repositories import ROOT
from scripts.publication import __main__ as entry
from scripts.publication.github.general import Controller
from scripts.publication.images.controller_history import History, receipt_archive, trusted_preparation_source
from scripts.publication.images.lifecycle import Journal
from tests.publication.fixtures import zip_files
from tests.validation.fixtures import modules


class PreparationCustodyTests(unittest.TestCase):
    def setUp(self):
        folder = ROOT / 'artifacts/publication-handover/tests'
        folder.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=folder)
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).absolute()
        self.path = self.root / 'artifacts/publication/control/github-7-1.json'
        self.controller = Controller.__new__(Controller)
        self.controller.root = self.root
        self.controller.initial = {'provider': 'github', 'commit_sha': 'c' * 40,
                                   'run_id': 7, 'attempt': 1, 'job_id': 2}
        self.controller.journal = Journal(self.path)
        self.controller.preparation = None
        self.controller.entered_execution = False
        self.controller.prepared_identity = None
        self.env = {'PUBLICATION_OPERATION': 'preflight', 'PUBLICATION_TARGET_REPOSITORY': 'bijux-core',
                    'PUBLICATION_TARGET_WORKFLOW': 'deploy-docs', 'PUBLICATION_TARGET_COMMIT': 'a' * 40}

    def archive(self):
        files = {self.path.name: self.path.read_bytes()}
        files.update({'receipt-history/' + item.name: item.read_bytes()
                      for item in (self.path.parent / 'receipt-history').iterdir()})
        return zip_files(files)

    def decode(self, body, allowed=True):
        return receipt_archive(body, run={'id': 7, 'head_sha': 'c' * 40}, attempt=1,
                               caller={'id': 2}, artifacts=modules()[3], reserve=lambda size: None,
                               preparation_allowed=lambda: allowed)

    def test_read_failure_retains_preparation_without_extra_fallback(self):
        with patch.object(entry, 'ROOT', self.root), patch('sys.argv', ['publication']), \
             patch.dict('os.environ', self.env, clear=True), \
             patch('scripts.publication.github.general.validated_inventory', return_value={}), \
             patch('scripts.publication.controller.Request.validate'), \
             patch('scripts.publication.github.general.documentation_destination',
                   return_value={'repository': 'bijux-core', 'path': '/core/'}), \
             patch('scripts.publication.github.general.publication.default_public_reader', side_effect=ValueError('unavailable')), \
             contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(entry.main(self.controller), 1)
        self.assertEqual(json.loads(output.getvalue())['failed_stage'], 'request-preparation')
        self.assertFalse(list(self.path.parent.glob('blocked-*.json')))
        self.assertEqual(self.decode(self.archive()), {'preparation_refusal': True})
        with self.assertRaisesRegex(ValueError, 'source contract'):
            self.decode(self.archive(), allowed=False)

    def test_preparation_transitions_to_the_matching_retained_operation(self):
        self.controller.prepare(self.env)
        from scripts.publication.controller import Request
        request = Request.from_environment(self.env)
        def execute(request, **kwargs):
            receipt = {'status': 'admitted', 'operation': request.operation,
                       'controller': self.controller.initial, 'remote_writes': False}
            kwargs['retain'](receipt)
            return receipt
        with patch('scripts.publication.github.general.validated_inventory', return_value={}), \
             patch.object(Request, 'validate'), \
             patch('scripts.publication.github.general.documentation_destination',
                   return_value={'repository': 'bijux-core', 'path': '/core/'}), \
             patch('scripts.publication.github.general.publication.default_public_reader',
                   return_value={'sha': 'a' * 40}), \
             patch('scripts.publication.github.general.publication.execute', side_effect=execute):
            result = self.controller.execute(request, {})
        self.assertEqual(self.decode(self.archive())['operation_identity'], result['operation_identity'])

    def test_transition_cannot_borrow_another_invocation(self):
        self.controller.prepare(self.env)
        from scripts.publication.controller import Request
        from scripts.publication.requests import operation_identity
        request = Request('preflight', 'bijux-core', 'deploy-docs', 'b' * 40)
        self.controller.journal({'controller': self.controller.initial, 'status': 'blocked',
            'remote_writes': False, 'operation_identity': operation_identity(request,
                {'repository': 'bijux-core', 'commit': 'b' * 40, 'path': '/core/'})})
        with self.assertRaisesRegex(ValueError, 'differs from its completed operation'):
            self.decode(self.archive())

    def test_controller_admission_refusal_retains_bound_no_write_receipt(self):
        from scripts.publication.controller import PublicationFailure, Request
        request = Request.from_environment(self.env)
        self.controller.prepare(self.env)
        failure = PublicationFailure({'status': 'blocked', 'failed_stage': 'controller-admission',
                                      'remote_writes': False, 'error_type': 'ValueError'})
        with patch('scripts.publication.github.general.validated_inventory', return_value={}), \
             patch.object(Request, 'validate'), \
             patch('scripts.publication.github.general.documentation_destination',
                   return_value={'repository': 'bijux-core', 'path': '/core/'}), \
             patch('scripts.publication.github.general.publication.default_public_reader',
                   return_value={'sha': 'a' * 40}), \
             patch('scripts.publication.github.general.publication.execute', side_effect=failure):
            with self.assertRaises(PublicationFailure) as caught:
                self.controller.execute(request, {})
        self.assertEqual(caught.exception.receipt['failed_stage'], 'controller-admission')
        self.assertEqual(self.decode(self.archive())['operation_identity'], caught.exception.receipt['operation_identity'])

    def test_history_census_accepts_only_the_bound_source_for_early_refusal(self):
        from types import SimpleNamespace
        self.controller.prepare(self.env)
        self.controller.refuse_preparation(ValueError())
        sha = 'c' * 40
        run = {'id': 7, 'run_attempt': 1, 'head_sha': sha, 'event': 'workflow_dispatch',
               'head_branch': 'main', 'path': '.github/workflows/publication-control.yml'}
        caller = {'id': 2, 'run_id': 7, 'run_attempt': 1, 'head_sha': sha,
                  'name': 'publication / control', 'status': 'completed', 'started_at': '2026-01-01T00:00:00Z'}
        meta = {'id': 9, 'name': 'publication-control-7-1', 'expired': False}
        api = SimpleNamespace(
            pages=lambda route, collection: {collection: ([run] if collection == 'workflow_runs'
                else [caller] if collection == 'jobs' else [meta])},
            request=lambda route: run, artifact=lambda *args, **kwargs: (meta, self.archive()),
            reserve_expansion=lambda size: None)
        def source(repo, revision, path):
            return (ROOT / path).read_bytes()
        def parser(body):
            return {'env': {'PUBLICATION_FOUNDATION_IMAGE_REQUEST': '${{ inputs.foundation_image_request }}'}}
        history = History(api=api, controller={'workflow_id': 1, 'run_id': 8, 'attempt': 1},
                          source_bytes=source, parser=parser, artifacts=modules()[3])
        self.assertEqual(history(), {'complete': True, 'executions': []})
        self.assertEqual(history.observation()['legacy_controller_runs'][0]['receipt_observation'],
                         'source-bound preparation refused before writer')
        history = History(api=api, controller={'workflow_id': 1, 'run_id': 8, 'attempt': 1},
                          source_bytes=lambda *args: b'foreign', parser=parser, artifacts=modules()[3])
        with self.assertRaisesRegex(ValueError, 'source contract'):
            history()

    def test_preparation_with_possible_write_is_rejected(self):
        self.controller.prepare(self.env)
        receipt = copy.deepcopy(self.controller.preparation)
        receipt.update(status='blocked', remote_writes=True)
        self.controller.journal(receipt)
        with self.assertRaisesRegex(ValueError, 'suggests a write'):
            self.decode(self.archive())

    def test_source_contract_matches_only_exact_producer_bytes(self):
        def source(repo, sha, path):
            return (ROOT / path).read_bytes()
        self.assertTrue(trusted_preparation_source(source, 'a' * 40))
        self.assertFalse(trusted_preparation_source(lambda *args: b'changed', 'a' * 40))

    def test_accepted_historical_preparation_source_remains_supported(self):
        import subprocess
        from functools import lru_cache
        revision = '6be4553fff686630a7406560c22263e6875a454a'
        @lru_cache(maxsize=None)
        def source(repo, sha, path):
            return subprocess.check_output(['git', 'show', sha + ':' + path], cwd=ROOT)
        self.assertTrue(trusted_preparation_source(source, revision))
