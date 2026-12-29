"""Duty launchers preserve command failures and clean child authority."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from scripts.inventory.repositories import ROOT
from scripts.validation.github import duties
from scripts.validation.github.contracts import DUTIES,COMMANDS,PUBLIC_READ_AUTHENTICATION,ORIGINAL_PLAN_SCOPE
from tests.validation.fixtures import checkout


class DutyExecutionTests(unittest.TestCase):
    def setUp(self):
        folder=ROOT/'artifacts/native-infrastructure/tests';folder.mkdir(parents=True,exist_ok=True)
        self.temp=tempfile.TemporaryDirectory(dir=folder);self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)/'source';self.sha=checkout(self.root)
        self.inputs={'README.md':hashlib.sha256((self.root/'README.md').read_bytes()).hexdigest()}
        self.native={'tested_source':{'revision':self.sha},'run_id':9,'attempt':1}
        self.runtime={'tools':{'python':{'executable':sys.executable},'ruby':{'executable':'/usr/bin/ruby','environment':{'LD_LIBRARY_PATH':'/controlled/lib','RUBYLIB':'/controlled/ruby','RUBYOPT':'--disable-gems'}}}}
        self.environment={key:'forbidden' for key in ('GH_TOKEN','BIJUX_NATIVE_READ_TOKEN','TF_VAR_github_token','CI_JOB_TOKEN','SSH_AUTH_SOCK')}
        self.calls=[]
    def install(self,root,*args):
        folder=root/'artifacts/tools';folder.mkdir(parents=True,exist_ok=True);(folder/'terraform-installation.json').write_text('{}');return folder/'terraform'
    def execute(self,argv,**keywords):
        self.calls.append((argv,keywords['env']));self.assertFalse(any(value=='forbidden' for value in keywords['env'].values()))
        keywords['stdout'].write(b'controlled command\n');return SimpleNamespace(returncode=self.code)
    def plan(self,native,environment,*,execute,runtime,native_token):
        self.assertEqual(native_token,self.environment['BIJUX_NATIVE_READ_TOKEN'])
        execute(COMMANDS['plan'][0],env=environment)
        scope=list(ORIGINAL_PLAN_SCOPE)
        return dict(github_authentication=PUBLIC_READ_AUTHENTICATION,scope=scope,
            public_reads={'version':2,'authentication':PUBLIC_READ_AUTHENTICATION,'failures':0,'remote_writes':False},
            application_ready=False,remote_writes=False,
            plan=dict(status='planned',privileged=False,remote_writes=False,commit=self.sha,input_digests=self.inputs,
            authority_roles=dict(github_development=scope,gitlab_development=['bijux-iac','bijux-std'])))
    def invoke(self,duty):
        with patch.object(duties,'ROOT',self.root),patch.object(duties,'input_digests',return_value=self.inputs),patch.object(duties.installer,'install',side_effect=self.install):
            return duties.run(duty,self.environment,observe=lambda *a:{**self.native,'job_name':DUTIES[duty]},execute=self.execute,runtime=self.runtime,plan=self.plan)
    def test_each_duty_executes_exact_recipe_and_retains_only_sanitized_record(self):
        self.code=0
        for duty in DUTIES:
            value=self.invoke(duty);self.assertEqual(value['status'],'passed');self.assertNotIn('forbidden',json.dumps(value))
            self.assertEqual(value['commands'][0]['argv'],COMMANDS[duty][0])
    def test_each_failed_duty_keeps_nonzero_and_cannot_emit_passing_record(self):
        self.code=7
        for duty in DUTIES:
            with self.subTest(duty=duty),self.assertRaises(ValueError):self.invoke(duty)
            value=json.loads((self.root/'artifacts/validation/duties'/duty/(duty+'.json')).read_text())
            self.assertEqual(value['status'],'failed');self.assertEqual(value['commands'][0]['returncode'],7)
            self.assertFalse(value['application_ready']);self.assertFalse(value['remote_writes'])
