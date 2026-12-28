"""Prepare and apply use the same separately admitted structural parser supply."""
import copy
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from scripts.governance.transition import preflight,operator,requests
from scripts.governance.transition.observations import Census
from scripts.governance.transition.github import validation_source
from scripts.governance.transition.qualification import session,parser
from scripts.standards.source import git
from tests.governance.transition.qualification import test_policy as private
from tests.governance.transition.test_preflight import Fixture
from tests.governance.transition import test_validation_source as sources
from scripts.governance.transition.gitlab.custody import PROJECTS


class AdmittedSourceParserTests(unittest.TestCase):
    def setUp(self):
        self.host=private.ProductionPolicyTests();self.host.setUp();self.addCleanup(self.host.doCleanups)
        self.supply=private.StructuralParserTests();self.supply.setUp();self.addCleanup(self.supply.doCleanups)
        self.host.policy['parser']=self.supply.value
        self.root=self.host.host.root/'source';self.root.mkdir()
        git(self.root,'init','--quiet');git(self.root,'config','user.name','Bijux parser fixture')
        git(self.root,'config','user.email','fixture@example.invalid')
        git(self.root,'remote','add','origin','https://github.com/bijux/bijux-iac.git')
        helper=self.root/sources.CALLEE_PATH;helper.parent.mkdir(parents=True)
        helper.write_text(json.dumps(sources.signer()));git(self.root,'add','--',sources.CALLEE_PATH)
        git(self.root,'commit','--quiet','-m','test(governance): retain parser signer fixture');callee=git(self.root,'rev-parse','HEAD')
        (self.root/sources.ROOT_PATH).write_text(json.dumps(sources.caller(callee)))
        git(self.root,'add','--',sources.ROOT_PATH);git(self.root,'commit','--quiet','-m','test(governance): bind parser caller fixture')
        self.revision=git(self.root,'rev-parse','HEAD')
        raw={key:value for key,value in self.host.request.items() if key!='sha256'}
        raw['runner']['revision']=self.revision
        raw['sources']['bijux/bijux-iac']=dict(github=self.revision,canonical=self.revision,personal=self.revision)
        raw['before']={'production_policy':self.host.policy};self.host.request=requests.seal(raw,now=150)
        self.host.host.request=self.host.request
        self.host.host.record.update(request_sha256=self.host.request['sha256'],runner_revision=self.revision)
        self.host.path.write_text(json.dumps({'policy':self.host.policy,'admission_request':self.host.request}))
        self.host.host.retain_fixture();self.calls=[]
        def execute(argv,**kwargs):
            self.calls.append(argv)
            self.assertEqual(argv[1:5],['-B','-I','-S','-c']);self.assertEqual(kwargs['env'],{})
            return subprocess.CompletedProcess(argv,0,json.dumps(json.loads(kwargs['input'])).encode(),b'')
        self.parser=session.SourceParser(self.host.load(),parser.Parser(self.supply.value,execute=execute))
        self.broker=Fixture();original=self.broker.read_response
        def response(provider,path):
            value=original(provider,path)
            if path.endswith('/git/ref/heads/main'):
                name='/'.join(path.split('/')[1:3]);value['body']={'object':{'sha':self.host.request['sources'][name]['github']}}
            elif path.endswith('/repository/branches/main'):
                number=int(path.split('/')[1]);spec=PROJECTS[number]
                value['body']={'commit':{'id':self.host.request['sources'][spec['repository']][spec['kind']]}}
            return value
        self.broker.read_response=response
        self.declared={'standard':self.host.policy['standard'],'contract_sha256':'d'*64,'declaration':{
            'workflows':{'common':{'path':sources.ROOT_PATH,'events':['pull_request','workflow_dispatch']}},
            'producer_bindings':{'roles':{'common':{'root':sources.ROOT_PATH,'callee':sources.CALLEE_PATH}}}}}
        patcher=patch.object(validation_source,'contract',return_value=self.declared);patcher.start();self.addCleanup(patcher.stop)
        self.actual=validation_source.observe
        def inspect(repository,revision,**kwargs):return self.actual(repository,revision,root=self.root,**kwargs)
        patcher=patch.object(validation_source,'observe',side_effect=inspect);patcher.start();self.addCleanup(patcher.stop)
        patcher=patch.object(validation_source,'structural_parser',side_effect=AssertionError('Ambient Ruby parser must not execute'))
        patcher.start();self.addCleanup(patcher.stop)

    def prepare(self):
        return preflight.observe(Census(self.broker),'bijux/bijux-iac',validation_source=True,source_parser=self.parser)

    def test_real_git_inspection_uses_admitted_parser_during_prepare_and_apply_observation(self):
        prepared=self.prepare();self.assertEqual(prepared['validation_source']['parser_policy_sha256'],self.parser.sha256)
        self.assertEqual(len(self.calls),3)
        request={'repository':{'name':'bijux/bijux-iac'},'before':prepared}
        observe,_,_=operator.observers(self.broker,request,None,source_parser=self.parser)
        applied=observe();self.assertEqual(prepared,applied);self.assertEqual(len(self.calls),6)
        observe();self.assertEqual(len(self.calls),6)

    def test_source_pins_cannot_select_an_ambient_or_different_parser(self):
        prepared=self.prepare();request={'repository':{'name':'bijux/bijux-iac'},'before':prepared}
        with self.assertRaises(ValueError):operator.observers(self.broker,request,None)
        request['before']['validation_source']['parser_policy_sha256']='f'*64
        with self.assertRaises(ValueError):operator.observers(self.broker,request,None,source_parser=self.parser)

    def test_expired_parser_decision_refuses_before_new_code_executes(self):
        self.host.now=190
        with self.assertRaises(ValueError):self.prepare()
        self.assertEqual(self.calls,[])

    def test_changed_source_during_parser_execution_cannot_form_a_review_packet(self):
        execute=self.parser.parser.execute
        def changed(*args,**kwargs):
            value=execute(*args,**kwargs)
            self.host.request['sources']['bijux/bijux-iac']['github']='f'*40
            return value
        self.parser.parser.execute=changed
        with self.assertRaises(ValueError):self.prepare()
