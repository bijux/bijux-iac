"""Every duty, source, command and plan boundary must qualify independently."""
import copy
import hashlib
from pathlib import Path
import subprocess
import tempfile
import unittest
from scripts.execution.application import input_digests
from scripts.execution.gitlab_plan import complete_receipt
from scripts.inventory.repositories import ROOT,validated_inventory
from scripts.inventory.roles import github_development_inventory
from scripts.validation.github import receipts,planning,duties
from scripts.validation.github.contracts import DUTIES,COMMANDS


class DutyReceiptTests(unittest.TestCase):
    def setUp(self):
        self.sha=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip()
        self.inputs=input_digests();self.names={row['name'] for row in github_development_inventory(validated_inventory())['repositories']}
        self.native={'execution_repository':'bijux/bijux-iac-qualification','run_id':9,'attempt':1,'tested_source':{'revision':self.sha}}
        self.plan={'status':'planned','privileged':False,'remote_writes':False,'commit':self.sha,'input_digests':self.inputs,
                   'authority_roles':{'github_development':sorted(self.names),'gitlab_development':['bijux-iac','bijux-std']},'ruleset_plan':[]}
    def value(self,duty):
        value={'schema':1,'duty':duty,'status':'passed','native':{**self.native,'job_name':DUTIES[duty]},'input_digests':self.inputs,
               'commands':[dict(argv=argv,returncode=0,stdout_sha256='a'*64,stderr_sha256='b'*64) for argv in COMMANDS[duty]],
               'application_ready':False,'remote_writes':False}
        if duty in {'terraform-format','terraform-validate','plan'}:value['terraform']={'controlled':'reviewed-installation'}
        if duty=='plan':value['plan']=planning.qualify(self.native,self.plan,self.names,{'failures':0})
        return value
    def test_complete_five_duties_and_identical_legacy_candidate_plan_interpretation(self):
        for duty in DUTIES:self.assertEqual(receipts.validate(self.value(duty),duty,self.native)['status'],'passed')
        legacy=complete_receipt({'commit':self.sha},self.plan)
        candidate=planning.qualify(self.native,self.plan,self.names,{'failures':0})
        self.assertEqual(legacy['plan'],candidate['plan']);self.assertFalse(candidate['application_ready'])
    def test_breaking_each_duty_preserves_required_failure(self):
        for duty in DUTIES:
            value=self.value(duty);value['commands'][0]['returncode']=1
            with self.subTest(duty=duty),self.assertRaises(ValueError):receipts.validate(value,duty,self.native)
    def test_missing_receipt_stale_source_attempt_empty_input_and_arbitrary_command_refuse(self):
        for mutate in (lambda x:x.clear(),lambda x:x['native'].update(attempt=2),lambda x:x['native']['tested_source'].update(revision='f'*40),
                       lambda x:x.update(input_digests={}),lambda x:x['commands'][0].update(argv=['echo','passed']),lambda x:x.update(raw_state={})):
            value=self.value('contracts');value['native']=copy.deepcopy(value['native']);mutate(value)
            with self.assertRaises(ValueError):receipts.validate(value,'contracts',self.native)
    def test_same_failed_fixture_refuses_both_plan_wrappers(self):
        for fields in ({'privileged':True},{'remote_writes':True},{'input_digests':{}},{'commit':'f'*40},{'status':'preflight'}):
            plan={**self.plan,**fields}
            with self.subTest(fields=fields),self.assertRaises(ValueError):complete_receipt({'commit':self.sha},plan)
            with self.subTest(fields=fields),self.assertRaises(ValueError):planning.qualify(self.native,plan,self.names,{'failures':0})
    def test_actual_failed_command_records_nonzero_and_hashes_without_suppressing_output(self):
        folder=ROOT/'artifacts/native-infrastructure/tests';folder.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=folder) as directory:
            value=duties.command(['/bin/sh','-c','echo controlled; exit 7'],Path(directory),{'PATH':'/usr/bin:/bin'})
            self.assertEqual(value['returncode'],7);self.assertEqual(value['stdout_sha256'],hashlib.sha256(b'controlled\n').hexdigest())
