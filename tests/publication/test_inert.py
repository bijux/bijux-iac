"""The isolated receiver never broadens production publication admission."""
import base64
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from scripts.inventory.repositories import ROOT
from scripts.publication import inert, credentials
from scripts.publication.controller import PublicationFailure
from tests.publication.fixtures import NativeFixture

SHA='a'*40
SELECTED=dict(schema=1,admission=inert.AUTHORITY,repository='bijux/bijux-std-qualification',repository_id=1513781568,owner_id=222414480,commit=SHA,workflow_sha256=hashlib.sha256((ROOT/'configs/publication/inert-receiver.yml').read_bytes()).hexdigest())
ENV=dict(BIJUX_PUBLICATION_APP_ID='5265926',BIJUX_PUBLICATION_ACTOR_ID='340710222',BIJUX_PUBLICATION_INSTALLATION_ID='912',BIJUX_PUBLICATION_APP_PRIVATE_KEY='/controlled/key')

class InertControllerTests(unittest.TestCase):
    def setUp(self):
        owner=ROOT/'artifacts/tests/historical-inert-controller';owner.mkdir(parents=True,exist_ok=True)
        directory=tempfile.TemporaryDirectory(dir=owner);self.addCleanup(directory.cleanup)
        self.root=Path(directory.name)
        (self.root/'inventory').mkdir();(self.root/'configs/publication').mkdir(parents=True)
        (self.root/'inventory/publication-qualification.json').write_text(json.dumps(SELECTED))
        (self.root/'configs/publication/inert-receiver.yml').write_bytes((ROOT/'configs/publication/inert-receiver.yml').read_bytes())
    def run_request(self,operation,**changes):
        self.receipts=[];self.posts=[];self.owners=[]
        class Client:
            def dispatch(_,inputs):self.posts.append(inputs);return {'workflow_run_id':84}
            def read(_,path):return dict(id=84,run_attempt=1,head_sha=SHA,head_branch='main',event='workflow_dispatch',workflow_id=21,repository={'id':1513781568},actor={'id':340710222})
        def admit(root,environment,role):
            self.assertEqual(role,'inert');self.owners.append(1);return dict(status='admitted',commit_sha='b'*40,pipeline_id=301,job_id=901)
        def target(root,selected,client):return 21
        arguments=dict(admit=admit,factory=lambda *a,**kw:Client(),history=lambda *a:dict(complete=True,executions=[]),target_reader=target,selected=SELECTED,retain_receipt=lambda x:self.receipts.append(copy.deepcopy(x)))
        arguments.update(changes)
        return inert.execute(self.root,operation,ENV,**arguments)
    def test_verify_and_default_preflight_are_read_only(self):
        self.assertEqual(self.run_request('verify-credential')['status'],'credential-verified');self.assertFalse(self.posts)
        self.assertEqual(self.run_request('preflight')['status'],'admitted');self.assertFalse(self.posts)
    def test_explicit_dispatch_binds_inputs_and_reobserves_owner(self):
        receipt=self.run_request('dispatch');self.assertTrue(receipt['remote_writes']);self.assertEqual(len(self.posts),1);self.assertEqual(len(self.owners),2)
        self.assertEqual(self.posts[0],dict(accepted_commit=SHA,expected_repository_id='1513781568',expected_owner_id='222414480'))
    def test_missing_existing_installation_access_never_posts(self):
        def factory(*a,**kw):raise ValueError('unavailable')
        with self.assertRaises(PublicationFailure) as caught:self.run_request('dispatch',factory=factory)
        self.assertEqual(caught.exception.receipt['failed_stage'],'credential');self.assertFalse(self.posts)
    def test_history_ownership_change_and_uncertain_write_never_post(self):
        calls=[]
        def target(*a):
            calls.append(1)
            if len(calls)>1:raise ValueError('current main changed')
            return 21
        with self.assertRaises(PublicationFailure):self.run_request('dispatch',target_reader=target)
        self.assertFalse(self.posts)
        def history(*a):
            receipt=copy.deepcopy(self.receipts[-1]);receipt.update(status='dispatch-failed',remote_write_attempted=True,remote_writes=None)
            return dict(complete=True,executions=[dict(execution='gitlab:1:2',receipt=receipt)])
        with self.assertRaises(PublicationFailure):self.run_request('dispatch',history=history)
        self.assertFalse(self.posts)
    def test_repeated_acknowledged_intent_does_not_dispatch_again(self):
        receipt=self.run_request('dispatch')
        repeated=self.run_request('dispatch',history=lambda *a:dict(complete=True,executions=[dict(execution='gitlab:1:2',receipt=receipt)]))
        self.assertEqual(repeated['status'],'already-dispatched');self.assertFalse(self.posts)
    def test_isolated_client_only_dispatches_named_main_with_closed_inputs(self):
        class API:
            def request(_,method,path,payload,**kwargs):
                self.assertEqual(method,'POST');self.assertTrue(path.endswith('/publication-inert.yml/dispatches'));self.assertEqual(payload['ref'],'main');return {'workflow_run_id':84},{}
        client=inert.Client('bijux-std-qualification',API(),1513781568)
        client.dispatch(dict(accepted_commit=SHA,expected_repository_id='1513781568',expected_owner_id='222414480'))
        with self.assertRaises(ValueError):client.dispatch(dict(accepted_commit=SHA))
        with self.assertRaises(ValueError):inert.installation_client({**SELECTED,'repository':'bijux/bijux.github.io'},'/controlled',installation_id=1)

    def test_actual_policy_rejects_production_identity_and_changed_receiver(self):
        import json
        selected=inert.policy(self.root)
        with tempfile.TemporaryDirectory(dir=self.root) as folder:
            root=Path(folder);(root/'inventory').mkdir();(root/'configs/publication').mkdir(parents=True)
            (root/'configs/publication/inert-receiver.yml').write_bytes((ROOT/'configs/publication/inert-receiver.yml').read_bytes())
            path=root/'inventory/publication-qualification.json'
            for fields in ({'repository':'bijux/bijux.github.io'}, {'repository_id':1223469411}, {'owner_id':1}, {'workflow_sha256':'0'*64}):
                path.write_text(json.dumps({**selected,**fields}))
                with self.subTest(fields=fields),self.assertRaises(ValueError):inert.policy(root)

    def test_complete_receiver_blob_and_numeric_metadata_must_all_match(self):
        selected=SELECTED;body=(ROOT/'configs/publication/inert-receiver.yml').read_bytes()
        sha=hashlib.sha1(b'blob '+str(len(body)).encode()+b'\0'+body).hexdigest()
        rows={
            '':dict(id=1513781568,full_name=selected['repository'],owner=dict(id=222414480,login='bijux'),default_branch='main',private=False,archived=False,disabled=False),
            '/commits/main':dict(sha=SHA),
            '/git/trees/'+SHA+'?recursive=1':dict(truncated=False,tree=[dict(path='.github/workflows/publication-inert.yml',type='blob',mode='100644',sha=sha)]),
            '/contents/.github/workflows/publication-inert.yml?ref='+SHA:dict(type='file',encoding='base64',path='.github/workflows/publication-inert.yml',sha=sha,content=base64.b64encode(body).decode()),
            '/actions/workflows/publication-inert.yml':dict(id=21,state='active',path='.github/workflows/publication-inert.yml')}
        class Reader:
            def read(_,path):
                if path.startswith('users/'):return dict(id=340710222,login='bijux-publication[bot]',type='Bot')
                return rows[path.removeprefix('repos/'+selected['repository'])]
        self.assertEqual(inert.target(ROOT,selected,Reader()),21)
        for key,field,value in [('', 'id',1),('/commits/main','sha','b'*40),('/git/trees/'+SHA+'?recursive=1','truncated',True),('/contents/.github/workflows/publication-inert.yml?ref='+SHA,'content',base64.b64encode(b'changed').decode())]:
            original=rows[key][field];rows[key][field]=value
            with self.subTest(field=field),self.assertRaises(ValueError):inert.target(ROOT,selected,Reader())
            rows[key][field]=original
