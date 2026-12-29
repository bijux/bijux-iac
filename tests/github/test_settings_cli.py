"""The documented settings CLI observes drift without any settings writer."""
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from scripts.github import settings
from scripts.inventory.authority import GITHUB_IDENTITIES
from scripts.inventory.repositories import ROOT, load_inventory, merged_repository_settings
from scripts.inventory.roles import github_development_inventory


class SettingsCliTests(unittest.TestCase):
    def setUp(self):
        owner = ROOT / 'artifacts/tests/family-settings'
        owner.mkdir(parents=True, exist_ok=True)
        self.directory = tempfile.TemporaryDirectory(dir=owner)
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.inventory = load_inventory()
        self.live = {row['name']: {'id': GITHUB_IDENTITIES[row['name']], 'full_name': 'bijux/' + row['name'],
                     'default_branch': 'main', **merged_repository_settings(self.inventory, row)}
                     for row in github_development_inventory(self.inventory)['repositories']}
        self.log = self.root / 'calls.jsonl'
        executable = self.root / 'bin/gh'
        executable.parent.mkdir()
        executable.write_text(f'#!{sys.executable}\n' + '''import json,os,sys
from pathlib import Path
root=Path(os.environ['BIJUX_SETTINGS_FIXTURE'])
arguments=sys.argv[1:]
with (root/'calls.jsonl').open('a') as stream:stream.write(json.dumps(arguments)+'\\n')
if len(arguments)!=2 or arguments[0]!='api' or not arguments[1].startswith('repos/bijux/'):
 raise SystemExit('fixture refuses every non-GET repository observation')
name=arguments[1].removeprefix('repos/bijux/')
print(json.dumps(json.loads((root/'live.json').read_text())[name]))
''')
        executable.chmod(0o755)

    def cli(self, *arguments):
        (self.root / 'live.json').write_text(json.dumps(self.live))
        self.log.unlink(missing_ok=True)
        environment = dict(os.environ, PATH=str(self.root / 'bin') + os.pathsep + os.environ['PATH'],
                           BIJUX_SETTINGS_FIXTURE=str(self.root), PYTHONDONTWRITEBYTECODE='1')
        environment.pop('BIJUX_GITHUB_READ_URL', None)
        result = subprocess.run([sys.executable, '-B', '-m', 'scripts.github.settings', *arguments],
                                cwd=ROOT, env=environment, capture_output=True, text=True)
        calls = [json.loads(line) for line in self.log.read_text().splitlines()] if self.log.exists() else []
        self.assertTrue(all(len(row)==2 and row[0]=='api' and row[1].startswith('repos/bijux/') for row in calls))
        return result, calls

    def test_plan_retains_drift_and_never_uses_an_application_receipt_or_writer(self):
        self.live['bijux-canon']['has_wiki'] = False
        before = copy.deepcopy(self.live)
        for arguments in [('plan',), ()]:
            result, calls = self.cli(*arguments)
            self.assertEqual(result.returncode, 0, result.stderr)
            receipt = json.loads(result.stdout)
            self.assertEqual(receipt['status'], 'drift')
            self.assertFalse(receipt['remote_writes'])
            self.assertFalse(receipt['application_ready'])
            self.assertFalse(receipt['settings_writes_supported'])
            self.assertTrue(any('has_wiki' in row for row in receipt['repositories']['bijux-canon']['drift']))
            self.assertEqual(len(calls), 11)
            self.assertEqual(self.live, before)
            self.assertEqual(set(receipt['excluded_current_authority']), {'bijux-iac', 'bijux-std'})

    def test_check_distinguishes_matched_drift_and_reader_hidden_fields(self):
        result, _ = self.cli('check')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)['status'], 'matched')
        self.live['bijux-canon']['has_wiki'] = False
        result, _ = self.cli('check')
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(json.loads(result.stdout)['status'], 'drift')
        del self.live['bijux-canon']['allow_auto_merge']
        result, _ = self.cli('plan')
        self.assertEqual(result.returncode, 2, result.stderr)
        receipt = json.loads(result.stdout)
        self.assertEqual(receipt['status'], 'unavailable')
        self.assertEqual(receipt['repositories']['bijux-canon']['unavailable_to_reader'], ['allow_auto_merge'])
        self.assertFalse(receipt['application_ready'])

    def test_wrong_repository_identity_or_malformed_visible_setting_cannot_be_a_matched_plan(self):
        original = copy.deepcopy(self.live)
        for field, value in [('id', GITHUB_IDENTITIES['bijux-canon'] + 1), ('has_wiki', 'true')]:
            self.live = copy.deepcopy(original)
            self.live['bijux-canon'][field] = value
            result, _ = self.cli('plan')
            self.assertEqual(result.returncode, 2)
            receipt = json.loads(result.stdout)
            self.assertEqual(receipt['status'], 'blocked')
            self.assertFalse(receipt['remote_writes'])

    def test_standalone_settings_function_has_no_independent_patch_path(self):
        row = next(row for row in self.inventory['repositories'] if row['name'] == 'bijux-canon')
        with patch.object(settings.subprocess, 'run') as write, self.assertRaisesRegex(ValueError, 'settings writes are unsupported'):
            settings.apply_settings('bijux', row['name'], merged_repository_settings(self.inventory, row))
        write.assert_not_called()

    def test_apply_or_review_flags_are_not_advertised_as_a_supported_writer(self):
        for arguments in [('apply',), ('--reviewed-run', '1'), ('--owner', 'outside', 'plan')]:
            with self.subTest(arguments=arguments):
                result, calls = self.cli(*arguments)
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(calls)
