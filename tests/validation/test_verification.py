"""The public consumer invokes its maintained owner before admitting a report."""
import copy
import hashlib
import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
import zipfile
from scripts.validation.github import verification
from tests.validation import test_completion
from tests.validation.fixtures import modules


class VerificationTests(unittest.TestCase):
    def setUp(self):
        self.fixture=test_completion.CompletionTests();self.fixture.setUp();self.calls=[]
        self.native=self.fixture.native;self.native['run'].update(status='completed',conclusion='success',run_number=1)
        self.sidecar=b'{"reviewed":"source"}\n'
        self.fixture.value.update(source_inputs=json.loads(self.sidecar),source_inputs_sha256=hashlib.sha256(self.sidecar).hexdigest())
        self.body=json.dumps(self.fixture.value).encode();self.fixture.origin['subject_sha256']=hashlib.sha256(self.body).hexdigest()
        native_modules=modules();self.modules=(None,SimpleNamespace(verify=self.maintained),native_modules[2],native_modules[3],None)
        source=self.fixture.fixture;api=type(source.api)();api.frames=[copy.deepcopy(self.native),copy.deepcopy(self.native)]
        prior=api.request
        def request(path,**kwargs):
            if path.startswith('/actions/workflows/7/runs?'):
                api.reserve();return {'total_count':1,'workflow_runs':[copy.deepcopy(self.native['run'])]}
            return prior(path,**kwargs)
        api.request=request;self.api=api
        stream=io.BytesIO()
        with zipfile.ZipFile(stream,'w') as archive:
            archive.writestr('subject.json',self.body);archive.writestr('source-inputs.json',self.sidecar)
            archive.writestr('attestation.sigstore.json',b'{"public":"bundle"}\n')
        body=stream.getvalue();row={'id':999,'name':'iac-origin-9-1','expired':False,'digest':'sha256:'+hashlib.sha256(body).hexdigest(),
            'workflow_run':{'id':9,'repository_id':1513781654,'head_sha':'b'*40}}
        source.inventory.append(row);source.metadata[999]=row;source.bodies[999]=body
        directory=Path(__file__).resolve().parents[2]/'artifacts/native-infrastructure/verification-tests';directory.mkdir(parents=True,exist_ok=True)
        self.directory=tempfile.TemporaryDirectory(dir=directory);self.addCleanup(self.directory.cleanup)
        self.root=Path(self.directory.name);trust=self.root/'trusted-root.json';trust.write_text('{"reviewed":"root"}')
        self.profile={'admission':'isolated-qualification-only','trusted_root':str(trust),'policy':{
            'repository':'bijux/bijux-iac-qualification','repository_id':1513781654,'owner_id':222414480,
            'root_path':'.github/workflows/github-governance-plan.yml','signer_job_name':'iac / origin / execution origin',
            'role':'accepted-pull-request','source_ref':'refs/pull/1/merge','workflow_id':7,'context_source_revision':'a'*40}}

    def maintained(self,*args,**kwargs):
        self.calls.append((args,kwargs));self.assertEqual(kwargs['reobserve'](),{key:self.native[key] for key in ['run','jobs','checks']})
        self.assertEqual(kwargs['reobserve'](),{key:self.native[key] for key in ['run','jobs','checks']})
        return self.fixture.origin

    def verify(self,attempt=1):
        return verification.verify(self.root,self.profile,9,attempt,api=self.api,source_bytes=lambda *args:b'reviewed',
            metadata=lambda name:{'reviewed':name},config=self.fixture.fixture.config,modules=self.modules)

    def test_entrypoint_calls_maintained_owner_then_completes_actual_family(self):
        value=self.verify();self.assertEqual(value['signer_completion'],'verified-success');self.assertEqual(len(self.calls),1)
        self.assertTrue(self.calls[0][0][0].is_file());self.assertTrue(self.calls[0][1]['trusted_root'].is_file())

    def test_old_attempt_refuses_before_verifier(self):
        with self.assertRaises(ValueError):self.verify(2)
        self.assertEqual(self.calls,[])

    def test_isolated_namespace_cannot_be_installed_as_production(self):
        self.profile['admission']='independently-qualified-production'
        with self.assertRaises(ValueError):self.verify()
        self.assertEqual(self.calls,[])

    def test_signature_failure_cannot_be_replaced_by_successful_jobs(self):
        def refuse(*args,**kwargs):raise ValueError('maintained verifier refused')
        self.modules=(None,SimpleNamespace(verify=refuse),self.modules[2],self.modules[3],None)
        with self.assertRaises(ValueError):self.verify()
