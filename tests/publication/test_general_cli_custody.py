"""A retained native refusal does not create an alien history member."""
import contextlib
import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from scripts.execution.receipts import persist_receipt
from scripts.inventory.repositories import ROOT
from scripts.publication import __main__ as entry
from scripts.publication.controller import PublicationFailure, Request
from scripts.publication.requests import operation_identity
from scripts.publication.images.controller_history import receipt_archive
from tests.publication.fixtures import zip_files
from tests.validation.fixtures import modules


class GeneralCLICustodyTests(unittest.TestCase):
    def run_failure(self, corruption=None):
        folder = ROOT / 'artifacts/publication-handover/tests'
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=folder) as directory:
            root = Path(directory).absolute()
            path = root / 'artifacts/publication/control/github-7-1.json'
            request = Request('preflight', 'bijux-core', 'deploy-docs', 'a' * 40)
            identity = operation_identity(request, {'repository': 'bijux-core', 'commit': 'a' * 40, 'path': '/core/'})
            receipt = {'version': 1, 'authority': 'manual-publication-request', 'status': 'blocked',
                       'error_type': 'ValueError', 'failed_stage': 'publisher-admission', 'remote_writes': False,
                       'controller': {'provider': 'github', 'commit_sha': 'c' * 40,
                                      'run_id': 7, 'attempt': 1, 'job_id': 2}, 'operation_identity': identity}
            persist_receipt(path, receipt)
            if corruption == 'history':
                next((path.parent / 'receipt-history').iterdir()).write_text('{}')
            if corruption == 'flag':
                receipt['receipt_retention_failed'] = True
            def execute(request, environment):
                raise PublicationFailure(receipt)
            context = SimpleNamespace(journal=SimpleNamespace(path=path), execute=execute)
            output = io.StringIO()
            with patch.object(entry, 'ROOT', root), patch('sys.argv', ['publication']), \
                 patch.dict('os.environ', {}, clear=True), contextlib.redirect_stdout(output):
                self.assertEqual(entry.main(context), 1)
            self.assertEqual(json.loads(output.getvalue())['status'], 'blocked')
            if corruption is None:
                files = {path.name: path.read_bytes()}
                files.update({'receipt-history/' + item.name: item.read_bytes()
                              for item in (path.parent / 'receipt-history').iterdir()})
                restored = receipt_archive(zip_files(files), run={'id': 7, 'head_sha': 'c' * 40},
                    attempt=1, caller={'id': 2}, artifacts=modules()[3], reserve=lambda size: None)
                self.assertEqual(restored['operation_identity'], identity)
                self.assertFalse(restored['remote_writes'])
            return sorted(item.name for item in path.parent.glob('blocked-*.json'))

    def test_verified_final_receipt_and_history_do_not_create_extra_member(self):
        self.assertEqual(self.run_failure(), [])

    def test_missing_or_failed_custody_retains_a_separate_fallback(self):
        for corruption in ('history', 'flag'):
            with self.subTest(corruption=corruption):
                self.assertEqual(len(self.run_failure(corruption)), 1)


if __name__ == '__main__':
    unittest.main()
