"""Read immutable Git workflow bytes while refusing active writer capabilities."""
import copy
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from scripts.governance.transition.github import validation_source as source
from scripts.inventory.repositories import ROOT

REPOSITORY='bijux/bijux-iac'
ROOT_PATH='.github/workflows/infrastructure-common.yml'
CALLEE_PATH='.github/workflows/common-origin.yml'


def signer():
    return {'on':{'workflow_call':{}},'permissions':{'contents':'read'},'jobs':{'origin':{
        'name':'execution origin','runs-on':'ubuntu-24.04',
        'permissions':{'contents':'read','actions':'read','attestations':'write','id-token':'write'},
        'steps':[{'run':'python3 -B reviewed_collector.py'}]}}}


def caller(revision='a'*40):
    return {'on':{'pull_request':{},'workflow_dispatch':{}},'permissions':{'contents':'read','actions':'read'},
            'jobs':{'origin':{'uses':REPOSITORY+'/'+CALLEE_PATH+'@'+revision,
                'permissions':{'contents':'read','actions':'read','attestations':'write','id-token':'write'}}}}


class ValidationSourceTests(unittest.TestCase):
    def inspect(self,value,kind='root'):
        return source.inspect(value,repository=REPOSITORY,path=ROOT_PATH if kind=='root' else CALLEE_PATH,
            kind=kind,expected_events=['pull_request','workflow_dispatch'] if kind=='root' else ['workflow_call'],
            callees={CALLEE_PATH})

    def test_only_signer_identity_writes_are_admitted(self):
        self.assertEqual(self.inspect(caller())['callees'],[REPOSITORY+'/'+CALLEE_PATH+'@'+'a'*40])
        self.assertEqual(self.inspect(signer(),'callee')['job_permissions']['origin']['attestations'],'write')
        for field in ('contents','actions','packages','deployments','checks','statuses','pull-requests'):
            value=caller();value['jobs']['origin']['permissions'][field]='write'
            with self.subTest(field=field),self.assertRaises(ValueError):self.inspect(value)

    def test_plain_workload_cannot_borrow_signer_identity_permissions(self):
        value=signer();value['jobs']['origin']['name']='workload'
        with self.assertRaises(ValueError):self.inspect(value,'callee')
        value=caller();value['permissions']['id-token']='write'
        with self.assertRaises(ValueError):self.inspect(value)

    def test_secret_inheritance_and_environment_grants_refuse(self):
        for change in ({'secrets':'inherit'},{'environment':'publication'},
                       {'env':{'TOKEN':'${{ secrets.OWNER_TOKEN }}'}}):
            value=caller();value['jobs']['origin'].update(change)
            with self.subTest(change=change),self.assertRaises(ValueError):self.inspect(value)
        value=caller();value['jobs']['origin']['env']={'GH_TOKEN':'${{ secrets.GITHUB_TOKEN }}'}
        self.inspect(value)

    def test_mutable_or_foreign_reusable_and_callee_candidate_checkout_refuse(self):
        for reference in (REPOSITORY+'/'+CALLEE_PATH+'@main','other/owner/'+CALLEE_PATH+'@'+'a'*40):
            value=caller();value['jobs']['origin']['uses']=reference
            with self.subTest(reference=reference),self.assertRaises(ValueError):self.inspect(value)
        value=signer();value['jobs']['origin']['steps']=[{'uses':'actions/checkout@'+'a'*40}]
        with self.assertRaises(ValueError):self.inspect(value,'callee')

    def test_unadmitted_events_and_self_hosted_execution_refuse(self):
        value=caller();value['on']['push']={}
        with self.assertRaises(ValueError):self.inspect(value)
        for runner in ('self-hosted',['ubuntu-24.04']):
            value=signer();value['jobs']['origin']['runs-on']=runner
            with self.subTest(runner=runner),self.assertRaises(ValueError):self.inspect(value,'callee')

    def test_real_git_source_records_current_roots_and_exact_pinned_callee_bytes(self):
        parent=ROOT/'artifacts/transition-validation-source';parent.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=parent) as directory:
            root=Path(directory)
            def git(*args):return subprocess.check_output(['git',*args],cwd=root,stderr=subprocess.PIPE).decode().strip()
            git('init','--quiet');git('config','user.name','fixture');git('config','user.email','fixture@example.invalid')
            git('remote','add','origin','https://github.com/'+REPOSITORY+'.git')
            helper=root/CALLEE_PATH;helper.parent.mkdir(parents=True);helper.write_text(json.dumps(signer()))
            git('add',CALLEE_PATH);git('commit','--quiet','-m','retain signer source');callee=git('rev-parse','HEAD')
            (root/ROOT_PATH).write_text(json.dumps(caller(callee)))
            legacy='.github/workflows/legacy-publication.yml'
            (root/legacy).write_text(json.dumps({'permissions':{'contents':'write'}}))
            git('add',ROOT_PATH,legacy);git('commit','--quiet','-m','bind caller source');revision=git('rev-parse','HEAD')
            declared={'standard':'c'*40,'contract_sha256':'d'*64,'declaration':{
                'workflows':{'common':{'path':ROOT_PATH,'events':['pull_request','workflow_dispatch']}},
                'producer_bindings':{'roles':{'common':{'root':ROOT_PATH,'callee':CALLEE_PATH}}}}}
            with patch.object(source,'contract',return_value=declared):
                value=source.observe(REPOSITORY,revision,root=root,parser=json.loads)
                self.assertEqual(value['files'][legacy]['execution'],'quarantined')
                self.assertEqual(value['files'][ROOT_PATH]['execution'],'validation-only')
                reference=REPOSITORY+'/'+CALLEE_PATH+'@'+callee
                self.assertEqual(value['pinned_signers'][reference]['sha256'],hashlib.sha256(helper.read_bytes()).hexdigest())
                helper.write_text('changed')
                with self.assertRaises(ValueError):source.observe(REPOSITORY,revision,root=root,parser=json.loads)
