"""The common-context wrapper proves only its explicit isolated namespace."""
import copy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import Mock,patch
from tests.validation import test_collector
from tests.validation.qualification import common
from tests.validation.qualification.common.workflow import render_origin
from tests.validation import test_origin
from scripts.validation.github.contracts import PUBLIC_READ_AUTHENTICATION


class CommonQualificationTests(unittest.TestCase):
    def setUp(self):
        self.fixture=test_collector.CollectorTests();self.fixture.setUp();self.frame=copy.deepcopy(self.fixture.frame)
        names=[*common.OWNERS,common.SIGNER]
        self.frame['run']['path']=self.frame['attempt']['path']=common.PATH
        self.frame['jobs']['jobs']=self.frame['jobs']['jobs'][:4];self.frame['checks']['check_runs']=self.frame['checks']['check_runs'][:4]
        self.frame['jobs']['total_count']=self.frame['checks']['total_count']=4
        for job,check,name in zip(self.frame['jobs']['jobs'],self.frame['checks']['check_runs'],names):
            job['name']=check['name']=name
            if name==common.SIGNER:
                job.update(status='in_progress',conclusion=None,completed_at=None);check.update(status='in_progress',conclusion=None)
        self.fixture.api.frames=[copy.deepcopy(self.frame),copy.deepcopy(self.frame)]

    def collect(self):
        with patch('tests.validation.qualification.common.collector.source_inputs.observe',return_value=self.fixture.inputs):
            return common.collect(self.fixture.api,self.fixture.environment,self.fixture.config,modules=self.fixture.modules,event=self.fixture.event)

    def test_complete_three_owner_pr_is_explicitly_isolated(self):
        value=self.collect();self.assertEqual(len(value['native_owners']),3)
        self.assertFalse(value['production_admission']);self.assertEqual(value['native']['root_path'],common.PATH)

    def test_collecting_signer_cannot_borrow_its_completed_execution(self):
        for frame in self.fixture.api.frames:
            frame['jobs']['jobs'][-1].update(status='completed',conclusion='success',completed_at='2026-12-01T00:00:03Z')
            frame['checks']['check_runs'][-1].update(status='completed',conclusion='success')
        with self.assertRaises(ValueError):self.collect()

    def test_each_broken_common_owner_refuses(self):
        for index in range(3):
            for conclusion in ['failure','cancelled','skipped']:
                self.fixture.api=type(self.fixture.api)()
                self.fixture.api.frames=[copy.deepcopy(self.frame)]*2
                self.fixture.api.frames[0]['jobs']['jobs'][index]['conclusion']=conclusion
                with self.subTest(index=index,conclusion=conclusion),self.assertRaises(ValueError):self.collect()

    def test_wrong_provider_namespace_root_or_attempt_refuses(self):
        for key,value in [('GITLAB_CI','true'),('GITHUB_REPOSITORY','bijux/bijux-iac'),('GITHUB_RUN_ATTEMPT','2')]:
            environment=self.fixture.environment.copy();self.fixture.environment[key]=value
            with self.subTest(key=key),self.assertRaises(ValueError):self.collect()
            self.fixture.environment=environment;self.fixture.api=type(self.fixture.api)()

    def test_common_root_override_refuses_before_reads_for_production_or_unknown_paths(self):
        from scripts.validation.github.identity import execution
        for repository,path in [('bijux/bijux-iac',common.PATH),('bijux/bijux-iac-qualification','.github/workflows/other.yml')]:
            api=Mock();environment={**self.fixture.environment,'GITHUB_REPOSITORY':repository}
            with self.subTest(repository=repository,path=path),self.assertRaises(ValueError):
                execution(environment,api,self.fixture.config,self.fixture.event,root_path=path)
            api.snapshot.assert_not_called()

    def test_manual_standard_contexts_keep_pr_policy_explicitly_inapplicable(self):
        self.fixture.environment.update(GITHUB_EVENT_NAME='workflow_dispatch',GITHUB_REF='refs/heads/main')
        self.frame['run'].update(event='workflow_dispatch',head_sha='a'*40)
        self.frame['attempt'].update(event='workflow_dispatch',head_sha='a'*40)
        for job,check in zip(self.frame['jobs']['jobs'],self.frame['checks']['check_runs']):
            job['head_sha']=check['head_sha']='a'*40
            if job['name']=='policy / github':job['conclusion']=check['conclusion']='skipped'
        self.fixture.api.frames=[copy.deepcopy(self.frame),copy.deepcopy(self.frame)]
        prior=self.fixture.api.request
        def request(path,**kwargs):
            if path=='/commits/main':self.fixture.api.reserve();return {'sha':'a'*40}
            return prior(path,**kwargs)
        self.fixture.api.request=request
        self.assertEqual(len(self.collect()['native_owners']),2)

    def test_common_final_admission_requires_actual_signature_and_successful_signer(self):
        value=self.collect();body=json.dumps(value).encode();native=copy.deepcopy(self.frame)
        signer=native['jobs']['jobs'][-1];check=native['checks']['check_runs'][-1]
        signer.update(status='completed',conclusion='success',completed_at='2026-12-01T00:00:03Z');check.update(status='completed',conclusion='success')
        origin={'status':'verified','repository_id':1513781654,'owner_id':222414480,
            'closure':{'status':'verified'},'subject_sha256':hashlib.sha256(body).hexdigest(),
            'execution':{'run_id':9,'attempt':1,'native_head_sha':'b'*40},'context_source':{'revision':'a'*40},
            'tested_source':{**value['tested_source'],'relationship':'accepted-executed-root-checkout-contract'},
            'signer':{'job_id':signer['id'],'check_run_url':signer['check_run_url']}}
        self.assertEqual(common.completed(body,native,origin,family=self.fixture.modules[0])['status'],'verified')
        with self.assertRaises(ValueError):
            common.completed(body,native,origin,family=self.fixture.modules[0],authentication=PUBLIC_READ_AUTHENTICATION)
        native_value={**value,'schema':2,'public_read_authentication':PUBLIC_READ_AUTHENTICATION}
        native_body=json.dumps(native_value).encode()
        native_origin={**origin,'subject_sha256':hashlib.sha256(native_body).hexdigest()}
        self.assertEqual(common.completed(native_body,native,native_origin,family=self.fixture.modules[0],
            authentication=PUBLIC_READ_AUTHENTICATION)['status'],'verified')
        with self.assertRaises(ValueError):
            common.completed(native_body,native,native_origin,family=self.fixture.modules[0])
        signer['conclusion']='failure'
        with self.assertRaises(ValueError):common.completed(body,native,origin,family=self.fixture.modules[0])
        with self.assertRaises(ValueError):common.completed(body,native,{},family=self.fixture.modules[0])

    def test_wrapper_has_exact_common_contexts_without_replacing_native_identity(self):
        root=common.render_root('a'*40,'b'*40,'c'*40)
        self.assertEqual(set(root['jobs']),{'standard','policy','report','origin'})
        for job in root['jobs'].values():self.assertFalse(any(key.startswith('GITHUB_') for key in job.get('env',{})))
        self.assertIn('infrastructure-common-origin.yml@'+'a'*40,root['jobs']['origin']['uses'])

    def test_real_packet_imports_no_test_or_workload_modules_in_signer(self):
        fixture=test_origin.OriginTests();fixture.setUp();self.addCleanup(fixture.doCleanups)
        packet,body=render_origin();value=json.loads(body)
        self.assertEqual(fixture.extract(value).returncode,0)
        source=Path(fixture.directory.name)/'artifacts/native-infrastructure/origin/source'
        result=subprocess.run([sys.executable,'-B','-c',
            'import common_collector,sys; from scripts.validation.github.collector import embedded; embedded(); assert not any(name=="tests" or name.startswith("tests.") or name in {"scripts.execution.application","scripts.validation.github.duties","scripts.validation.github.planning"} for name in sys.modules)'],
            cwd=source,capture_output=True)
        self.assertEqual(result.returncode,0,result.stderr.decode())
        self.assertIn('common_collector.py',json.loads(packet)['files'])
