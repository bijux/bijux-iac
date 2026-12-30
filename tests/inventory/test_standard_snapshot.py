"""One bounded standard snapshot must feed a whole governance validation."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts.inventory.repositories import ROOT, load_inventory
from scripts.inventory.validate import validate_inventory


class StandardSnapshotTests(unittest.TestCase):
    def test_one_validation_reads_the_projected_manifest_once(self):
        target = ROOT / '.github/standards/repo-config.manifest.json'
        reads = []
        original_open = Path.open
        original_os_open = os.open
        def observe_open(path, *args, **kwargs):
            if path == target:
                reads.append('open')
            return original_open(path, *args, **kwargs)
        def observe_os_open(path, *args, **kwargs):
            if path == target:
                reads.append('os.open')
            return original_os_open(path, *args, **kwargs)
        inventory = load_inventory()
        with patch.object(Path, 'open', observe_open), patch.object(os, 'open', observe_os_open):
            validate_inventory(inventory)
        self.assertEqual(len(reads), 1, reads)

    def test_backing_file_replacement_does_not_mix_validation_snapshots(self):
        from scripts.inventory import standard_snapshot as standards
        with tempfile.TemporaryDirectory(dir=ROOT / 'artifacts') as directory:
            path = Path(directory) / 'standard.json'
            path.write_bytes((ROOT / '.github/standards/repo-config.manifest.json').read_bytes())
            original = standards.load_standard
            calls = []
            def load_once():
                calls.append(True)
                snapshot = original(path)
                path.write_text('{"version":999,"repositories":[]}')
                return snapshot
            with patch.object(standards, 'load_standard', side_effect=load_once):
                validate_inventory(load_inventory())
            self.assertEqual(len(calls), 1)

    def test_duplicate_nested_members_and_oversized_documents_are_refused(self):
        from scripts.inventory import standard_snapshot as standards
        with tempfile.TemporaryDirectory(dir=ROOT / 'artifacts') as directory:
            path = Path(directory) / 'standard.json'
            data = (ROOT / '.github/standards/repo-config.manifest.json').read_text()
            self.assertIn('"workflow_inventory": {', data)
            duplicate = data.replace('"workflow_inventory": {', '"workflow_inventory": {"version": 1,', 1)
            path.write_text(duplicate)
            with self.assertRaisesRegex(ValueError, 'duplicate'):
                standards.load_standard(path)
            path.write_bytes(b' ' * (standards.MAX_JSON_BYTES + 1))
            with self.assertRaises(ValueError):
                standards.load_standard(path)

    def test_aliases_to_the_manifest_are_refused(self):
        from scripts.inventory import standard_snapshot as standards
        with tempfile.TemporaryDirectory(dir=ROOT / 'artifacts') as directory:
            target = Path(directory) / 'standard.json'
            target.write_bytes((ROOT / '.github/standards/repo-config.manifest.json').read_bytes())
            link = Path(directory) / 'link.json'
            link.symlink_to(target)
            with self.assertRaisesRegex(ValueError, 'unaliased'):
                standards.load_standard(link)
            hardlink = Path(directory) / 'hardlink.json'
            os.link(target, hardlink)
            with self.assertRaisesRegex(ValueError, 'unaliased'):
                standards.load_standard(hardlink)

    def test_non_regular_manifest_does_not_block_validation(self):
        from scripts.inventory import standard_snapshot as standards
        with tempfile.TemporaryDirectory(dir=ROOT / 'artifacts') as directory:
            path = Path(directory) / 'fifo'
            os.mkfifo(path)
            with self.assertRaisesRegex(ValueError, 'regular'):
                standards.load_standard(path)

    def test_snapshot_does_not_mutate_under_governance_validation(self):
        from scripts.inventory import standard_snapshot as standards
        value = standards.load_standard()
        before = json.dumps(value, sort_keys=True)
        with patch.object(standards, 'load_standard', return_value=value):
            validate_inventory(load_inventory())
        self.assertEqual(json.dumps(value, sort_keys=True), before)

    def test_publication_request_reuses_snapshot_for_npm_capability(self):
        from scripts.inventory import publication, standard_snapshot as standards
        value = standards.load_standard()
        row = next(entry for entry in value['repositories'] if entry['name'] == 'bijux-core')
        row['workflow_allowlist'].append('release-npm')
        row['workflow_execution_policy']['publication_entrypoints']['release-npm'] = {'mode': 'manual-only', 'controller': 'iac'}
        row.setdefault('release_env', []).append({'key': 'BIJUX_NPM_ENABLED', 'type': 'bool', 'value': True})
        with patch.object(standards, 'load_standard', return_value=value) as load:
            publication.validate_request(load_inventory(), 'bijux-core', 'release-npm', 'a' * 40, 'v1.2.3', candidate_run='1')
        load.assert_called_once_with()

    def test_snapshot_copies_are_isolated_and_scope_does_not_leak(self):
        from scripts.inventory import standard_snapshot as standards
        value = standards.load_standard()
        with patch.object(standards, 'load_standard', return_value=value) as load:
            with standards.snapshot_scope():
                changed = standards.current()
                changed['repositories'].clear()
                self.assertTrue(standards.current()['repositories'])
                with standards.snapshot_scope():
                    self.assertTrue(standards.current()['repositories'])
                load.assert_called_once_with()
            self.assertTrue(standards.current()['repositories'])
            self.assertEqual(load.call_count, 2)
            with self.assertRaisesRegex(RuntimeError, 'stop'):
                with standards.snapshot_scope():
                    raise RuntimeError('stop')
            standards.current()
            self.assertEqual(load.call_count, 4)


if __name__ == '__main__':
    unittest.main()
