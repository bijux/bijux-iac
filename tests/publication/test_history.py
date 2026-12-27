"""Native archive ownership, complete history and failed outcomes remain separate."""
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts.inventory.repositories import ROOT
from scripts.publication.controller import Request
from scripts.publication.history import gitlab_history
from scripts.publication.requests import operation_identity, reconcile, require_drained
from tests.publication.fixtures import NativeFixture, zip_files


class ControllerHistoryTests(unittest.TestCase):
    def setUp(self):
        folder = ROOT / 'artifacts/publication-handover/tests';folder.mkdir(parents=True, exist_ok=True)
        self.storage = tempfile.TemporaryDirectory(dir=folder);self.addCleanup(self.storage.cleanup)
        self.fixture = NativeFixture(Path(self.storage.name) / 'source')
        self.controller = {'commit_sha': self.fixture.sha, 'pipeline_id': 300, 'job_id': 900}
        self.pipeline = {'id': 301, 'sha': self.fixture.sha, 'ref': 'main', 'status': 'failed'}
        self.job = self.fixture.job(901, 'publication / control', pipeline=301, status='failed')
        request = Request('dispatch', 'bijux-std', 'deploy-docs', self.fixture.sha, source_pipeline_id=99)
        self.identity = operation_identity(request, {'repository': 'bijux.github.io', 'commit': 'b' * 40, 'path': '/standards/'})
        self.receipt = {'controller': {'commit_sha': self.fixture.sha, 'pipeline_id': 301, 'job_id': 901},
            'operation_identity': self.identity, 'status': 'dispatch-failed', 'remote_write_attempted': True, 'remote_writes': None}
        self.path = 'artifacts/publication/control/301-901.json'
        outer = self
        class Reader:
            def pipelines(self):return [copy.deepcopy(outer.pipeline)]
            def jobs(self, pipeline):return [copy.deepcopy(outer.job)]
            def archive(self, job, pipeline, commit):return zip_files({outer.path: outer.receipt})
            def reserve(self, count=1, size=0):pass
        self.reader = Reader()

    def observe(self, **arguments):
        return gitlab_history(self.fixture.root, self.controller, provider=self.fixture.provider,
                              reader=self.reader, **arguments)

    def test_failed_native_job_receipt_is_unknown_outcome_not_success_or_absence(self):
        history = self.observe()
        self.assertTrue(history['complete'])
        self.assertEqual(history['executions'][0]['execution'], 'gitlab:301:901')
        self.assertEqual(reconcile(self.identity, history)['status'], 'readback-required')

    def test_missing_intent_cannot_claim_no_write_by_shape_alone(self):
        for stage in ('controller-admission', 'dispatch', 'receipt'):
            self.receipt = {'controller': self.receipt['controller'], 'status': 'blocked',
                            'failed_stage': stage, 'remote_writes': False, 'remote_write_attempted': False}
            with self.subTest(stage=stage), self.assertRaisesRegex(ValueError, 'qualified pre-request'):
                self.observe()

    def test_physical_archive_owner_cannot_be_replaced_or_omitted(self):
        self.receipt['controller']['job_id'] = 902
        with self.assertRaisesRegex(ValueError, 'physical controller'):
            self.observe()
        self.receipt['controller']['job_id'] = 901;self.path = 'artifacts/publication/control/301-902.json'
        with self.assertRaisesRegex(ValueError, 'receipt is unavailable'):
            self.observe()

    def test_wrong_source_and_running_old_owner_block_replay(self):
        self.job['commit']['id'] = 'c' * 40
        with self.assertRaises(ValueError):self.observe()
        self.job['commit']['id'] = self.fixture.sha;self.job['status'] = 'running'
        with self.assertRaisesRegex(ValueError, 'Running'):
            self.observe()

    def test_queued_old_request_and_active_mirror_pipeline_block_transfer(self):
        self.job.update(started_at=None, status='pending')
        with self.assertRaisesRegex(ValueError, 'Queued'):
            self.observe(drain=True)
        self.pipeline['status'] = 'running';self.job['name'] = 'publish / mirrors'
        with self.assertRaisesRegex(ValueError, 'Active old'):
            self.observe(drain=True)

    def test_native_current_caller_is_excluded_without_waiving_prior_executions(self):
        self.pipeline['id'] = 300;self.job = self.fixture.job(900, 'publication / control', pipeline=300, status='running')
        self.assertEqual(self.observe(), {'complete': True, 'executions': []})

    def test_duplicate_pipeline_population_refuses(self):
        self.reader.pipelines = lambda: [self.pipeline, self.pipeline]
        with self.assertRaisesRegex(ValueError, 'distinct'):
            self.observe()

    def test_known_source_pre_request_refusal_is_accounted_without_fabricating_intent(self):
        paths = ['scripts/publication/__main__.py', 'scripts/publication/controller.py', '.gitlab/publication-control.yml']
        contract = {}
        for name in paths:
            path = self.fixture.root / name;path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('controlled before-request contract\n')
            contract[name] = hashlib.sha256(path.read_bytes()).hexdigest()
        self.fixture.git('add', '--', *paths)
        self.fixture.git('commit', '--quiet', '-m', 'test(publication): bind refusal source contract')
        sha = self.fixture.git('rev-parse', 'HEAD')
        self.controller['commit_sha'] = sha;self.pipeline['sha'] = sha
        self.job['commit']['id'] = sha;self.job['pipeline']['sha'] = sha
        self.path = 'artifacts/publication/control/blocked-' + 'a' * 32 + '.json'
        self.receipt = {'version': 1, 'authority': 'manual-publication-request', 'status': 'blocked',
            'error_type': 'ValueError', 'remote_writes': False, 'failed_stage': 'controller-admission'}
        with patch('scripts.publication.history.BEFORE_REQUEST_CONTRACTS', [contract]):
            history = self.observe()
            self.assertFalse(history['executions'])
            self.assertEqual(len(history['refusals']), 1)
            self.assertNotIn('operation_identity', history['refusals'][0]['receipt'])
            require_drained(history)
            self.assertTrue(reconcile(self.identity, history)['dispatch_allowed'])
            self.receipt['failed_stage'] = 'publisher-admission'
            with self.assertRaisesRegex(ValueError, 'pre-request stop'):
                self.observe()
            self.receipt['failed_stage'] = 'controller-admission'
        with self.assertRaisesRegex(ValueError, 'source contract is unqualified'):
            self.observe()
