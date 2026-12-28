"""Keep packet preparation read-only, source bound and privately retained."""
import contextlib
import copy
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from scripts.governance.transition import cli
from scripts.inventory.repositories import ROOT
from tests.governance.transition.test_requests import payload


class PreflightCommandTests(unittest.TestCase):
    def setUp(self):
        parent=ROOT/'artifacts/transition-cli';parent.mkdir(parents=True,exist_ok=True)
        self.directory=tempfile.TemporaryDirectory(dir=parent)
        self.addCleanup(self.directory.cleanup);self.root=Path(self.directory.name)

    def test_prepared_packet_has_no_execution_grant_and_binds_all_sources(self):
        original=payload()
        observed={'repository':'bijux/bijux-iac','sources':original['sources'],
                  'unavailable':[],'application_ready':False}
        value=cli.prepare(observed,selected_runner=original['runner'],standard=original['standard'],
                          scope='foundation-qualification',operations=['freeze-admission'],now=100)
        self.assertEqual(value['expires_at'],3700)
        self.assertEqual(value['before'],observed)
        self.assertNotIn('approved',value)
        for changed in ([{'status':403}],):
            bad=copy.deepcopy(observed);bad['unavailable']=changed
            with self.assertRaises(ValueError):
                cli.prepare(bad,selected_runner=original['runner'],standard=original['standard'],
                    scope='foundation-qualification',operations=['freeze-admission'],now=100)

    def test_runner_must_be_clean_official_physical_source_despite_ambient_redirection(self):
        def git(*args):
            return subprocess.run(['git',*args],cwd=self.root,capture_output=True,check=True).stdout.decode().strip()
        git('init','--quiet');git('config','user.name','fixture');git('config','user.email','fixture@example.invalid')
        git('remote','add','origin','https://github.com/bijux/bijux-iac.git')
        (self.root/'owned').write_text('source\n');git('add','owned');git('commit','--quiet','-m','fixture source')
        with patch.dict(os.environ,{'GIT_DIR':'/invalid','GIT_WORK_TREE':'/invalid','GIT_COMMON_DIR':'/invalid'}):
            actual=cli.runner(self.root)
        self.assertEqual(actual['revision'],git('rev-parse','HEAD'))
        self.assertEqual(actual['tree'],git('rev-parse','HEAD^{tree}'))
        (self.root/'owned').write_text('changed\n')
        with self.assertRaises(ValueError):cli.runner(self.root)
        git('checkout','--','owned');git('remote','set-url','origin','https://example.invalid/other.git')
        with self.assertRaises(ValueError):cli.runner(self.root)

    def test_private_output_is_exclusive_and_does_not_follow_links(self):
        output=self.root/'request.json';cli.retain_output(output,{'private':'fixture'})
        self.assertEqual(output.stat().st_mode&0o777,0o600)
        with self.assertRaises(FileExistsError):cli.retain_output(output,{'changed':True})
        self.assertEqual(json.loads(output.read_text()),{'private':'fixture'})
        alias=self.root/'alias';alias.symlink_to(self.root,target_is_directory=True)
        with self.assertRaises(ValueError):cli.retain_output(alias/'other.json',{})

    def test_command_has_no_approval_or_apply_switch_and_errors_do_not_expose_body(self):
        args=['--repository','bijux/bijux-iac','--broker-pins',str(self.root/'pins.json'),
              '--output',str(self.root/'result.json'),'--scope','foundation-qualification',
              '--operation','freeze-admission']
        output=io.StringIO()
        with patch.object(cli,'runner',side_effect=ValueError('secret-fixture-body')),contextlib.redirect_stdout(output):
            self.assertEqual(cli.main(args),1)
        self.assertNotIn('secret-fixture-body',output.getvalue())
        self.assertFalse(json.loads(output.getvalue())['remote_writes'])
        with contextlib.redirect_stderr(io.StringIO()),self.assertRaises(SystemExit):
            cli.main(args+['--approve'])
