"""Exercise actual subprocess limits without a network or stored credentials."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from scripts.github import api
from scripts.inventory.repositories import ROOT


class BoundedCliTests(unittest.TestCase):
    def setUp(self):
        folder = ROOT / 'artifacts/github-cli-tests'; folder.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=folder); self.addCleanup(self.temp.cleanup)
        binary = Path(self.temp.name) / 'gh'
        binary.write_text(f'#!{sys.executable}\n'
            'import os,sys,time\n'
            'mode=os.environ["TEST_GH_MODE"]\n'
            'if mode=="slow": time.sleep(3)\n'
            'elif mode=="large": sys.stdout.write("x" * (1024*1024+1))\n'
            'elif mode=="stderr": sys.stderr.write("x" * (64*1024+1))\n'
            'elif mode=="failure": sys.stderr.write("private detail"); sys.exit(7)\n'
            'else: sys.stdout.write("[[],[1]]")\n')
        binary.chmod(0o755)
        self.environment = patch.dict(os.environ, {'PATH': self.temp.name, 'TEST_GH_MODE': 'ok'})
        self.environment.start(); self.addCleanup(self.environment.stop)

    def test_valid_multi_page_json_is_preserved(self):
        self.assertEqual(api.bounded_gh_output(['--paginate', '--slurp', 'example']), b'[[],[1]]')

    def test_oversized_stdout_stderr_and_deadline_refuse(self):
        for mode, message in [('large', 'response'), ('stderr', 'error output'), ('slow', 'time budget')]:
            with self.subTest(mode=mode), patch.dict(os.environ, {'TEST_GH_MODE': mode}), \
                    patch.object(api, 'GH_TIMEOUT_SECONDS', 0.3):
                with self.assertRaisesRegex(ValueError, message):
                    api.bounded_gh_output(['example'])

    def test_cli_failure_does_not_expose_provider_stderr(self):
        with patch.dict(os.environ, {'TEST_GH_MODE': 'failure'}):
            with self.assertRaises(subprocess.CalledProcessError) as caught:
                api.bounded_gh_output(['example'])
        self.assertEqual(caught.exception.returncode, 7)
        self.assertNotIn('private detail', str(caught.exception))
