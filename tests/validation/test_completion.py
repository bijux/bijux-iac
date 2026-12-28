"""A signed candidate still requires the actual final successful native signer."""
import copy
import hashlib
import json
import unittest
from scripts.validation.github import completion
from scripts.validation.github.contracts import SIGNER,PUBLIC_READ_AUTHENTICATION
from tests.validation import test_collector


class CompletionTests(unittest.TestCase):
    def setUp(self):
        self.fixture=test_collector.CollectorTests();self.fixture.setUp()
        self.value=self.fixture.collect();self.native=copy.deepcopy(self.fixture.frame)
        for row in self.native['jobs']['jobs']:
            if row['name']==SIGNER:row.update(status='completed',conclusion='success',completed_at='2026-12-01T00:00:03Z')
        for row in self.native['checks']['check_runs']:
            if row['name']==SIGNER:row.update(status='completed',conclusion='success')
        self.body=json.dumps(self.value).encode()
        self.origin={'status':'verified','subject_sha256':hashlib.sha256(self.body).hexdigest(),
            'closure':{'status':'verified'},'tested_source':{**self.value['tested_source'],'relationship':'accepted-executed-root-checkout-contract'},
            'context_source':{'revision':'a'*40},'execution':{'run_id':9,'attempt':1,'native_head_sha':'b'*40},
            'signer':{'job_id':106,'check_run_url':self.value['signer']['check_run_url']}}

    def complete(self):
        return completion.completed(self.body,self.native,self.origin,self.fixture.config,population=self.fixture.modules[0])

    def test_complete_exact_signed_family_has_no_application_authority(self):
        value=self.complete();self.assertEqual(value['signer_completion'],'verified-success')
        self.assertEqual(len(value['native_owners']),7);self.assertFalse(value['application_ready'])

    def test_missing_or_unverified_origin_refuses(self):
        for origin in [{},{'status':'verified'}]:
            self.origin=origin
            with self.assertRaises(ValueError):self.complete()

    def test_completed_native_family_cannot_borrow_authenticated_legacy_plan(self):
        self.fixture.config.update(schema=2,public_read_authentication=PUBLIC_READ_AUTHENTICATION)
        with self.assertRaises(ValueError):self.complete()
        self.value['plan_summary'].update(github_authentication=PUBLIC_READ_AUTHENTICATION,
            public_reads={'version':2,'authentication':PUBLIC_READ_AUTHENTICATION,'remote_writes':False,'failures':0})
        def bind():
            self.body=json.dumps(self.value).encode()
            self.origin['subject_sha256']=hashlib.sha256(self.body).hexdigest()
        bind();self.assertEqual(self.complete()['validation'],'passed')
        original=copy.deepcopy(self.value['plan_summary']['public_reads'])
        for changes in [{'version':1},{'authentication':'anonymous'},{'failures':1},{'remote_writes':True}]:
            self.value['plan_summary']['public_reads']={**original,**changes};bind()
            with self.subTest(changes=changes),self.assertRaises(ValueError):self.complete()

    def test_failed_cancelled_queued_or_missing_signer_refuses(self):
        for conclusion in ['failure','cancelled',None]:
            self.native['jobs']['jobs'][-1]['conclusion']=conclusion
            with self.assertRaises(ValueError):self.complete()
        self.native['jobs']['jobs'].pop();self.native['jobs']['total_count']=6
        with self.assertRaises(ValueError):self.complete()

    def test_changed_attempt_context_checkout_or_source_refuses(self):
        for field in ['execution','context_source','tested_source']:
            original=self.origin[field];self.origin[field]={}
            with self.subTest(field=field),self.assertRaises(ValueError):self.complete()
            self.origin[field]=original

    def test_changed_family_or_subject_bytes_refuses(self):
        self.native['jobs']['jobs'][0]['id']=999
        with self.assertRaises(ValueError):self.complete()
        self.body+=b' '
        with self.assertRaises(ValueError):self.complete()
