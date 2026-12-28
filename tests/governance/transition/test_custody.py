"""Exercise actual exclusive files and restart refusal without provider writes."""
import hashlib
import json
import multiprocessing
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts.governance.transition.custody import IntentStore
from scripts.inventory.repositories import ROOT


def proposal():
    value = {'operation': 'freeze-admission', 'repository': 'bijux/bijux-std'}
    body = json.dumps(value, sort_keys=True, separators=(',', ':')).encode()
    return {**value, 'sha256': hashlib.sha256(body).hexdigest()}


def competing_claim(root, output):
    with IntentStore(root) as store:
        output.put(store.claim(proposal()))


class DurableIntentTests(unittest.TestCase):
    def setUp(self):
        self.parent = ROOT / 'artifacts/transition-custody'
        self.parent.mkdir(parents=True, exist_ok=True)
        self.directory = tempfile.TemporaryDirectory(prefix='intent-', dir=self.parent)
        self.root = Path(self.directory.name)
        self.addCleanup(self.directory.cleanup)

    def test_closed_store_cannot_create_intents_or_observations(self):
        store = IntentStore(self.root)
        store.close()
        previous = Path.cwd()
        os.chdir(self.root)
        try:
            with self.assertRaises(ValueError):
                store.claim(proposal())
            with self.assertRaises(ValueError):
                store.retain({'state': 'unknown'})
        finally:
            os.chdir(previous)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_restart_refuses_already_claimed_descriptor(self):
        with IntentStore(self.root) as store:
            self.assertTrue(store.claim(proposal()))
        with IntentStore(self.root) as store:
            self.assertFalse(store.claim(proposal()))
        path = self.root / (proposal()['sha256'] + '.intent.json')
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(json.loads(path.read_bytes())['descriptor'], proposal())

    def test_two_real_processes_cannot_both_claim(self):
        context = multiprocessing.get_context('spawn')
        output = context.Queue()
        processes = [context.Process(target=competing_claim, args=(str(self.root), output)) for _ in range(2)]
        for process in processes:
            process.start()
        for process in processes:
            process.join(10)
            self.assertEqual(process.exitcode, 0)
        self.assertEqual(sorted(output.get(timeout=2) for _ in processes), [False, True])
        output.close()

    def test_fsync_failure_leaves_intent_nonreplayable(self):
        with IntentStore(self.root) as store:
            with patch('scripts.governance.transition.custody.os.fsync', side_effect=OSError('unavailable')):
                with self.assertRaises(OSError):
                    store.claim(proposal())
        with IntentStore(self.root) as store:
            self.assertFalse(store.claim(proposal()))

    def test_symlink_existing_intent_is_refused_without_reading_target(self):
        target = self.root / 'private'
        target.write_text('unchanged')
        (self.root / (proposal()['sha256'] + '.intent.json')).symlink_to(target)
        with IntentStore(self.root) as store:
            self.assertFalse(store.claim(proposal()))
        self.assertEqual(target.read_text(), 'unchanged')

    def test_wrong_digest_or_public_root_refuses(self):
        bad = proposal()
        bad['repository'] = 'elsewhere'
        with IntentStore(self.root) as store, self.assertRaises(ValueError):
            store.claim(bad)
        self.root.chmod(0o755)
        with self.assertRaises(ValueError):
            IntentStore(self.root)
        self.root.chmod(0o700)

    def test_observations_are_durable_and_idempotent_but_tampering_refuses(self):
        record = {'state': 'unknown', 'sha256': proposal()['sha256'], 'retry_allowed': False}
        with IntentStore(self.root) as store:
            store.retain(record)
            store.retain(record)
            files = list(self.root.glob('*.observation.json'))
            self.assertEqual(len(files), 1)
            files[0].write_text('changed')
            with self.assertRaises(ValueError):
                store.retain(record)


if __name__ == '__main__':
    unittest.main(verbosity=2)
