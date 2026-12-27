"""Retain complete operation receipts through failed or interrupted publication."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts.execution import application
from scripts.inventory.repositories import ROOT


class GovernanceReceiptTests(unittest.TestCase):
    def setUp(self):
        parent = ROOT / 'artifacts/tests/governance-receipts'
        parent.mkdir(parents=True, exist_ok=True)
        directory = tempfile.TemporaryDirectory(dir=parent)
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.path = self.directory / 'receipt.json'
        patches = patch.multiple(application, ARTIFACTS=self.directory, RECEIPT=self.path)
        patches.start()
        self.addCleanup(patches.stop)

    def test_each_complete_state_survives_in_verified_history(self):
        states = [{'status': 'planned', 'completed': []},
                  {'status': 'applying', 'completed': ['settings:bijux-core']},
                  {'status': 'failed', 'completed': ['settings:bijux-core']}]
        for state in states:
            application.write_receipt(state)
        history = list((self.directory / 'receipt-history').glob('*.json'))
        self.assertEqual(len(history), len(states))
        observed = []
        for path in history:
            self.assertEqual(path.stem, hashlib.sha256(path.read_bytes()).hexdigest())
            observed.append(json.loads(path.read_bytes()))
        self.assertCountEqual(observed, states)
        self.assertEqual(json.loads(self.path.read_bytes()), states[-1])

    def test_failed_pointer_publication_preserves_previous_complete_state(self):
        old = b'{"status":"planned","completed":[]}\n'
        self.path.write_bytes(old)
        original = os.replace
        def interrupt(source, destination, *args, **kwargs):
            if Path(destination) == self.path:
                raise OSError('interrupted receipt publication')
            return original(source, destination, *args, **kwargs)
        with patch('os.replace', side_effect=interrupt):
            with self.assertRaisesRegex(OSError, 'interrupted'):
                application.write_receipt({'status': 'applying'})
        self.assertEqual(self.path.read_bytes(), old)
        retained = self.directory / 'receipt-history' / (hashlib.sha256(old).hexdigest() + '.json')
        self.assertEqual(retained.read_bytes(), old)
        application.write_receipt({'status': 'applying'})
        self.assertEqual(json.loads(self.path.read_bytes()), {'status': 'applying'})
        self.assertEqual(retained.read_bytes(), old)

    def test_failed_durability_barrier_preserves_previous_complete_state(self):
        old = b'{"status":"planned"}\n'
        self.path.write_bytes(old)
        with patch('os.fsync', side_effect=OSError('durability unavailable')):
            with self.assertRaisesRegex(OSError, 'durability unavailable'):
                application.write_receipt({'status': 'applying'})
        self.assertEqual(self.path.read_bytes(), old)

    def test_nonfinite_new_state_is_refused_before_previous_receipt_changes(self):
        old = b'{"status":"planned"}\n'
        self.path.write_bytes(old)
        with self.assertRaises(ValueError):
            application.write_receipt({'status': 'applying', 'duration': float('nan')})
        self.assertEqual(self.path.read_bytes(), old)

    def test_symlink_receipt_cannot_replace_another_input(self):
        target = self.directory / 'protected-input.json'
        target.write_bytes(b'{"protected":true}\n')
        self.path.symlink_to(target)
        with self.assertRaises(ValueError):
            application.write_receipt({'status': 'applying'})
        self.assertEqual(target.read_bytes(), b'{"protected":true}\n')
        self.assertTrue(self.path.is_symlink())

    def test_hardlinked_receipt_cannot_replace_another_input(self):
        target = self.directory / 'protected-input.json'
        target.write_bytes(b'{"protected":true}\n')
        os.link(target, self.path)
        with self.assertRaises(ValueError):
            application.write_receipt({'status': 'applying'})
        self.assertEqual(target.read_bytes(), b'{"protected":true}\n')

    def test_corrupt_previous_receipt_is_preserved_for_recovery(self):
        old = b'{"status":"planned","status":"failed"}\n'
        self.path.write_bytes(old)
        with self.assertRaises(ValueError):
            application.write_receipt({'status': 'preflight'})
        self.assertEqual(self.path.read_bytes(), old)

    def test_changed_history_cannot_be_trusted_by_its_filename(self):
        application.write_receipt({'status': 'planned'})
        old = self.path.read_bytes()
        history = self.directory / 'receipt-history' / (hashlib.sha256(old).hexdigest() + '.json')
        history.parent.mkdir(exist_ok=True)
        history.write_bytes(b'{"changed":true}\n')
        with self.assertRaises(ValueError):
            application.write_receipt({'status': 'applying'})
        self.assertEqual(self.path.read_bytes(), old)
        self.assertEqual(history.read_bytes(), b'{"changed":true}\n')

    def test_operation_workflow_retains_history_on_failure(self):
        from scripts.inventory.publication import workflow_policy
        path = ROOT / '.github/workflows/github-governance-apply.yml'
        document = workflow_policy().parse_workflow(path.read_bytes(), path.name)
        uploads = [step for step in document['jobs']['execution']['steps']
                   if step.get('uses', '').startswith('actions/upload-artifact@')]
        self.assertEqual(len(uploads), 1)
        self.assertEqual(uploads[0]['if'], '${{ always() }}')
        self.assertIn('artifacts/governance/receipt-history/', uploads[0]['with']['path'].splitlines())
