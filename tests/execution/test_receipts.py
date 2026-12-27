"""Retain complete operation receipts through failed or interrupted publication."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts.execution import application
from scripts.execution import receipts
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
                   if step.get('uses', '').startswith('actions/upload-artifact@')
                   and step.get('with', {}).get('name', '').startswith('governance-application-receipt-')]
        self.assertEqual(len(uploads), 1)
        self.assertEqual(uploads[0]['if'], '${{ always() }}')
        self.assertIn('artifacts/governance/receipt-history/', uploads[0]['with']['path'].splitlines())
        self.assertIn('artifacts/governance/receipt-staging/', uploads[0]['with']['path'].splitlines())
        self.assertIs(uploads[0]['with'].get('include-hidden-files'), True)

    def test_retry_reestablishes_replaced_snapshot_directory_barrier(self):
        application.write_receipt({'status': 'planned'})
        history = self.directory / 'receipt-history'
        proposed = {'status': 'applying'}
        body = (json.dumps(proposed, indent=2, sort_keys=True) + '\n').encode()
        snapshot = history / (hashlib.sha256(body).hexdigest() + '.json')
        original = receipts.sync_directory
        interrupted = False
        def interrupt(directory):
            nonlocal interrupted
            if directory == history and snapshot.exists() and not interrupted:
                interrupted = True
                raise OSError('snapshot directory barrier interrupted')
            return original(directory)
        with patch.object(receipts, 'sync_directory', side_effect=interrupt):
            with self.assertRaisesRegex(OSError, 'snapshot directory barrier'):
                application.write_receipt(proposed)
        self.assertEqual(json.loads(self.path.read_bytes()), {'status': 'planned'})
        with patch.object(receipts, 'sync_directory', wraps=original) as barriers:
            application.write_receipt(proposed)
        self.assertIn(((history,), {}), [(c.args, c.kwargs) for c in barriers.call_args_list])

    def test_retry_syncs_new_history_entry_before_pointer_publication(self):
        history = self.directory / 'receipt-history'
        original_sync, original_replace = receipts.sync_directory, os.replace
        def interrupt(directory):
            if directory == self.directory and history.exists():
                raise OSError('history creation barrier interrupted')
            return original_sync(directory)
        with patch.object(receipts, 'sync_directory', side_effect=interrupt):
            with self.assertRaisesRegex(OSError, 'history creation barrier'):
                application.write_receipt({'status': 'planned'})
        self.assertFalse(self.path.exists())
        events = []
        def sync(directory):
            events.append(('sync', directory))
            return original_sync(directory)
        def replace(source, destination):
            events.append(('replace', Path(destination)))
            return original_replace(source, destination)
        with patch.object(receipts, 'sync_directory', side_effect=sync), patch('os.replace', side_effect=replace):
            application.write_receipt({'status': 'planned'})
        self.assertLess(events.index(('sync', self.directory)), events.index(('replace', self.path)))

    def test_corrupt_older_snapshot_blocks_later_publication(self):
        application.write_receipt({'status': 'planned'})
        earlier = self.path.read_bytes()
        snapshot = self.directory / 'receipt-history' / (hashlib.sha256(earlier).hexdigest() + '.json')
        application.write_receipt({'status': 'applying'})
        current = self.path.read_bytes()
        snapshot.write_bytes(b'{"corrupt":true}\n')
        with self.assertRaises(ValueError):
            application.write_receipt({'status': 'failed'})
        self.assertEqual(self.path.read_bytes(), current)
        self.assertEqual(snapshot.read_bytes(), b'{"corrupt":true}\n')

    def test_aliased_older_snapshot_is_not_admitted_as_verified_history(self):
        application.write_receipt({'status': 'planned'})
        earlier = self.path.read_bytes()
        snapshot = self.directory / 'receipt-history' / (hashlib.sha256(earlier).hexdigest() + '.json')
        application.write_receipt({'status': 'applying'})
        current = self.path.read_bytes()
        target = self.directory / 'retained-input.json'
        target.write_bytes(earlier)
        snapshot.unlink()
        snapshot.symlink_to(target)
        with self.assertRaises(ValueError):
            application.write_receipt({'status': 'failed'})
        self.assertEqual(self.path.read_bytes(), current)
        self.assertEqual(target.read_bytes(), earlier)

    def test_history_population_bound_refuses_before_publication(self):
        with patch.object(receipts, 'MAX_HISTORY_ENTRIES', 1):
            application.write_receipt({'status': 'planned'})
            old = self.path.read_bytes()
            with self.assertRaisesRegex(ValueError, 'bound'):
                application.write_receipt({'status': 'applying'})
        self.assertEqual(self.path.read_bytes(), old)
        self.assertEqual(len(list((self.directory / 'receipt-history').iterdir())), 1)

    def test_history_byte_bound_refuses_before_publication(self):
        application.write_receipt({'status': 'planned'})
        old = self.path.read_bytes()
        with patch.object(receipts, 'MAX_HISTORY_BYTES', len(old)):
            with self.assertRaisesRegex(ValueError, 'bound'):
                application.write_receipt({'status': 'applying'})
        self.assertEqual(self.path.read_bytes(), old)

    def test_unpublished_partial_staging_is_preserved_outside_complete_history(self):
        application.write_receipt({'status': 'planned'})
        partial = self.directory / 'receipt-staging' / '.receipt-interrupted.json'
        partial.write_bytes(b'{"status":"apply')
        application.write_receipt({'status': 'applying'})
        self.assertEqual(partial.read_bytes(), b'{"status":"apply')
        self.assertEqual(json.loads(self.path.read_bytes()), {'status': 'applying'})
        self.assertEqual(len(list((self.directory / 'receipt-history').iterdir())), 2)

    def test_unrecognized_history_input_is_refused_without_discarding_it(self):
        application.write_receipt({'status': 'planned'})
        old = self.path.read_bytes()
        unknown = self.directory / 'receipt-history' / 'operator-notes.txt'
        unknown.write_bytes(b'preserve operator input\n')
        with self.assertRaisesRegex(ValueError, 'unrecognized'):
            application.write_receipt({'status': 'applying'})
        self.assertEqual(self.path.read_bytes(), old)
        self.assertEqual(unknown.read_bytes(), b'preserve operator input\n')
