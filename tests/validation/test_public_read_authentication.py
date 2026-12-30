"""Bind native public reads without lending credentials or relabeling legacy proof."""
from io import BytesIO
import json
from pathlib import Path
import tempfile
import unittest
import urllib.error
import urllib.request

from scripts.execution.gitlab_plan import anonymous_environment
from scripts.github.public_reads import ReadGateway
from scripts.inventory.repositories import ROOT
from scripts.validation.github import collector, planning, receipts, source_inputs
from scripts.validation.github.contracts import PUBLIC_READ_AUTHENTICATION
from tests.validation import test_receipts, test_collector


class Response(BytesIO):
    status=200
    headers={}
    def __init__(self,body,url):super().__init__(body);self.url=url
    def geturl(self):return self.url


class PublicAuthenticationTests(unittest.TestCase):
    def test_native_parent_attaches_only_its_explicit_token_and_child_has_none(self):
        calls=[]
        def upstream(request,timeout):
            calls.append(request)
            return Response(b'{"private":false,"full_name":"bijux/owned"}',request.full_url)
        with tempfile.TemporaryDirectory(dir=ROOT/'artifacts') as directory:
            folder=Path(directory)
            with ReadGateway({'owned'},folder/'reads.json',authentication=PUBLIC_READ_AUTHENTICATION,
                             token='controlled-native-token',opener=upstream) as gateway:
                environment=anonymous_environment({'PATH':'/usr/bin','BIJUX_NATIVE_READ_TOKEN':'controlled-native-token',
                    'GH_TOKEN':'unowned','GITHUB_TOKEN':'unowned','TF_VAR_github_token':'unowned'},gateway.url,folder/'runtime')
                self.assertEqual(environment['TF_VAR_github_token'],'')
                self.assertFalse(any(value in {'controlled-native-token','unowned'} for value in environment.values()))
                with urllib.request.urlopen(gateway.url+'/repos/bijux/owned') as response:
                    self.assertFalse(json.load(response)['private'])
                with self.assertRaises(urllib.error.HTTPError):
                    urllib.request.urlopen(urllib.request.Request(gateway.url+'/repos/bijux/owned',headers={'Authorization':'Bearer child'}))
            self.assertEqual(len(calls),1)
            self.assertEqual(calls[0].get_header('Authorization'),'Bearer controlled-native-token')
            self.assertEqual(calls[0].full_url,'https://api.github.com/repos/bijux/owned')
            value=json.loads((folder/'reads.json').read_text())
            self.assertEqual((value['version'],value['authentication']),(2,PUBLIC_READ_AUTHENTICATION))
            self.assertNotIn('controlled-native-token',json.dumps(value))

    def test_modes_are_explicit_and_never_fall_back_after_refusal(self):
        with tempfile.TemporaryDirectory(dir=ROOT/'artifacts') as directory:
            path=Path(directory)/'reads.json'
            for arguments in [{'token':'unowned'}, {'authentication':'automatic'},
                              {'authentication':PUBLIC_READ_AUTHENTICATION},
                              {'authentication':PUBLIC_READ_AUTHENTICATION,'token':'header\ninjection'}]:
                with self.subTest(arguments=arguments),self.assertRaises(ValueError):
                    ReadGateway({'owned'},path,**arguments)
            calls=[]
            def refuse(request,timeout):
                calls.append(request)
                raise urllib.error.HTTPError(request.full_url,403,'private-body-marker',{},None)
            with ReadGateway({'owned'},path,authentication=PUBLIC_READ_AUTHENTICATION,
                             token='native-token',opener=refuse) as gateway:
                with self.assertRaises(ValueError):gateway.fetch('/repos/bijux/owned')
            self.assertEqual(len(calls),1)
            self.assertEqual(calls[0].get_header('Authorization'),'Bearer native-token')
            self.assertNotIn('native-token',path.read_text())
            self.assertEqual(gateway.receipt['authentication'],PUBLIC_READ_AUTHENTICATION)

    def test_native_metadata_cannot_broaden_the_public_repository_scope(self):
        for value in [{'private':True,'full_name':'bijux/owned'},
                      {'private':False,'full_name':'bijux/unowned'},{}]:
            with self.subTest(value=value),tempfile.TemporaryDirectory(dir=ROOT/'artifacts') as directory:
                with ReadGateway({'owned'},Path(directory)/'reads.json',authentication=PUBLIC_READ_AUTHENTICATION,
                    token='native-token',opener=lambda request,timeout:Response(json.dumps(value).encode(),request.full_url)) as gateway:
                    with self.assertRaises(ValueError):gateway.fetch('/repos/bijux/owned')

    def test_immutable_source_token_never_reaches_storage_or_another_origin(self):
        class API:
            token='native-token'
            seconds=180
            requests=0
            bytes=0
            started=__import__('time').monotonic()
            def reserve(self):self.requests+=1
            def reserve_expansion(self,count):self.bytes+=count
        calls=[]
        class Opener:
            def open(self,request,timeout):
                calls.append(request);return Response(b'{}',request.full_url)
        api=API();api.opener=Opener()
        source_inputs.read(api,source_inputs.API,authentication=PUBLIC_READ_AUTHENTICATION)
        source_inputs.read(api,'https://codeload.github.com/bijux/bijux-iac/tar.gz/'+'a'*40,authentication=PUBLIC_READ_AUTHENTICATION)
        source_inputs.read(api,source_inputs.API)
        self.assertEqual([request.get_header('Authorization') for request in calls],['Bearer native-token',None,None])
        for url in ['https://example.invalid/source',source_inputs.API+'-other']:
            with self.subTest(url=url),self.assertRaises(ValueError):
                source_inputs.read(api,url,authentication=PUBLIC_READ_AUTHENTICATION)
        self.assertEqual(len(calls),3)

    def test_native_and_legacy_receipts_keep_identical_plan_but_distinct_authentication(self):
        fixture=test_receipts.DutyReceiptTests();fixture.setUp()
        legacy=planning.qualify(fixture.native,fixture.plan,fixture.names,{'failures':0})
        reads={'version':2,'authentication':PUBLIC_READ_AUTHENTICATION,'failures':0,'remote_writes':False}
        native=planning.qualify(fixture.native,fixture.plan,fixture.names,reads,authentication=PUBLIC_READ_AUTHENTICATION)
        self.assertEqual(native['plan'],legacy['plan'])
        self.assertFalse(native['plan']['privileged']);self.assertFalse(native['remote_writes'])
        value=fixture.value('plan');value['plan']=native
        receipts.validate(value,'plan',fixture.native,authentication=PUBLIC_READ_AUTHENTICATION)
        with self.assertRaises(ValueError):receipts.validate(value,'plan',fixture.native)
        value['plan']=legacy
        with self.assertRaises(ValueError):receipts.validate(value,'plan',fixture.native,authentication=PUBLIC_READ_AUTHENTICATION)
        for changes in [{'version':1},{'authentication':'anonymous'},{'failures':1},{'remote_writes':True},
                        {'complete':False},{'complete':0},{'complete':'false'}]:
            with self.subTest(changes=changes),self.assertRaises(ValueError):
                planning.qualify(fixture.native,fixture.plan,fixture.names,{**reads,**changes},authentication=PUBLIC_READ_AUTHENTICATION)
        value['plan']=native
        value['plan']['public_reads']['complete']=False
        with self.assertRaises(ValueError):receipts.validate(value,'plan',fixture.native,authentication=PUBLIC_READ_AUTHENTICATION)

    def test_collector_embeds_the_expected_mode_in_its_closed_versioned_contract(self):
        fixture=test_collector.CollectorTests();fixture.setUp()
        legacy=fixture.config
        self.assertEqual(collector.contract(legacy),legacy)
        native={**legacy,'schema':2,'public_read_authentication':PUBLIC_READ_AUTHENTICATION}
        self.assertEqual(collector.contract(native),native)
        for value in [{**legacy,'public_read_authentication':PUBLIC_READ_AUTHENTICATION},
                      {**native,'schema':True}, {**legacy,'schema':2},
                      {**native,'public_read_authentication':'anonymous'},
                      {**native,'public_read_authentication':'owner-token'}]:
            with self.subTest(value=value),self.assertRaises(ValueError):collector.contract(value)
