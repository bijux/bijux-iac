"""Reuse immutable source bytes while provider roles and source heads stay fresh."""
import copy
import unittest
from unittest.mock import patch
from scripts.governance.transition.operator import execution_observers,observers
from tests.governance.transition.test_preflight import Fixture


class OperatorObserverTests(unittest.TestCase):
    def setUp(self):
        self.broker=Fixture()
        self.request={'repository':{'name':'bijux/bijux-iac'},'before':{'validation_source':{'schema':1}}}
        self.source={'schema':1,'repository':'bijux/bijux-iac','revision':'a'*40,'files':{}}

    def test_only_immutable_source_inspection_is_cached_not_provider_roles(self):
        current,_,_=observers(self.broker,self.request,None)
        original=self.broker.read_response;changed=False
        def response(provider,path):
            value=original(provider,path)
            if changed and path.split('?')[0].endswith('/collaborators'):
                value['body']=[{'id':7,'role_name':'admin'}]
            return value
        self.broker.read_response=response
        with patch('scripts.governance.transition.operator.validation_source.observe',return_value=self.source) as inspect:
            before=current();changed=True;after=current()
            self.assertEqual(inspect.call_count,1)
        self.assertEqual(before['github']['collaborators'],[])
        self.assertEqual(after['github']['collaborators'],[{'id':7,'role_name':'admin'}])
        self.assertEqual(before['validation_source'],after['validation_source'])

    def test_advanced_provider_head_cannot_reuse_old_inspected_source(self):
        current,_,_=observers(self.broker,self.request,None)
        original=self.broker.read_response;changed=False
        def response(provider,path):
            value=original(provider,path)
            if changed and path=='repos/bijux/bijux-iac/git/ref/heads/main':value['body']['object']['sha']='f'*40
            return value
        self.broker.read_response=response
        with patch('scripts.governance.transition.operator.validation_source.observe',return_value=copy.deepcopy(self.source)):
            current();changed=True
            with self.assertRaisesRegex(ValueError,'source advanced'):current()

    def test_narrowed_resource_callbacks_cannot_select_another_repository(self):
        _,rulesets,staging=observers(self.broker,self.request,None)
        for callback in (rulesets,staging):
            with self.subTest(callback=callback.__name__),self.assertRaises(ValueError):
                callback('bijux/bijux-std')
        self.assertEqual(self.broker.paths,[])

    def test_execution_resource_callbacks_preserve_exact_namespace_and_project(self):
        callbacks=execution_observers(self.broker,self.request,None)
        for name in ('observe_rulesets','observe_validation','observe_workflows','observe_event_policies','observe_isolated'):
            with self.subTest(callback=name),self.assertRaises(ValueError):
                callbacks[name]('bijux/bijux-std')
        with self.assertRaises(ValueError):callbacks['observe_runtime'](88948041)
        self.assertEqual(self.broker.paths,[])
