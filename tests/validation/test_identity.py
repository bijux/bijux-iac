"""PR merge context, current attempts and manual main remain separate identities."""
import copy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock
from scripts.inventory.repositories import ROOT
from scripts.validation.github import identity
from tests.validation.fixtures import checkout,frame,modules


class NativeIdentityTests(unittest.TestCase):
    def setUp(self):
        folder=ROOT/'artifacts/native-infrastructure/tests';folder.mkdir(parents=True,exist_ok=True)
        self.directory=tempfile.TemporaryDirectory(dir=folder);self.addCleanup(self.directory.cleanup)
        self.root=Path(self.directory.name)/'source';self.sha=checkout(self.root);self.modules=modules()
        self.native=frame();self.api=Mock();self.api.snapshot.side_effect=lambda _:copy.deepcopy(self.native)
        self.env=dict(GITHUB_ACTIONS='true',GITHUB_REPOSITORY='bijux/bijux-iac-qualification',GITHUB_REPOSITORY_ID='1513781654',GITHUB_REPOSITORY_OWNER_ID='222414480',GITHUB_RUN_ID='9',GITHUB_RUN_ATTEMPT='1',GITHUB_SHA='a'*40,BIJUX_TESTED_SOURCE_REVISION=self.sha,GITHUB_EVENT_NAME='pull_request',GITHUB_REF='refs/pull/1/merge',GITHUB_ACTOR_ID='222414480',GITHUB_JOB='contracts')
        self.pr=dict(number=1,state='open',head=dict(sha='b'*40,repo=dict(id=1513781654)),base=dict(sha='c'*40,ref='main',repo=dict(id=1513781654)))
        self.event=dict(repository=self.native['repository'],sender=dict(id=222414480),number=1,pull_request=copy.deepcopy(self.pr))
        self.rows={'/pulls/1':self.pr,'/git/commits/'+'a'*40:dict(sha='a'*40,parents=[dict(sha='c'*40),dict(sha='b'*40)]),'/commits/main':dict(sha='a'*40)}
        self.api.request.side_effect=lambda path:copy.deepcopy(self.rows[path])
        self.declared=dict(standard='d'*40,events=['pull_request','workflow_dispatch'])
    def observe(self):return identity.observe(self.root,self.env,'iac / contracts',api=self.api,declared=self.declared,event=self.event,modules=self.modules)
    def test_actual_isolated_pr_separates_tested_source_context_merge_and_check_head(self):
        result=self.observe();self.assertEqual(result['tested_source']['revision'],self.sha)
        self.assertEqual(result['source']['context_source_revision'],'a'*40);self.assertEqual(result['source']['native_head_sha'],'b'*40)
        self.assertEqual(result['source']['relationship'],'independently-read-test-merge')
        self.assertEqual(result['scope'],'isolated-qualification-only');self.assertFalse(result['application_ready']);self.assertFalse(result['remote_writes'])
    def test_wrong_provider_namespace_numeric_actor_job_and_attempt_refuse(self):
        for key,value in [('GITLAB_CI','true'),('GITHUB_REPOSITORY','bijux/bijux-std-qualification'),('GITHUB_REPOSITORY_ID','1513781568'),('GITHUB_REPOSITORY_OWNER_ID','1'),('GITHUB_RUN_ATTEMPT','2'),('GITHUB_ACTOR_ID','1'),('GITHUB_JOB','plan')]:
            original=self.env.copy();self.env[key]=value
            with self.subTest(key=key),self.assertRaises(ValueError):self.observe()
            self.env=original
    def test_stale_head_wrong_test_merge_and_foreign_pr_refuse(self):
        for target,key,value in [(self.pr['head'],'sha','d'*40),(self.pr['head']['repo'],'id',1),(self.pr['base'],'sha','d'*40),(self.rows['/git/commits/'+'a'*40],'parents',[dict(sha='b'*40),dict(sha='c'*40)])]:
            original=copy.deepcopy(target[key]);target[key]=value
            with self.subTest(key=key),self.assertRaises(ValueError):self.observe()
            target[key]=original
    def test_manual_requires_native_current_owner_main_not_an_event_label(self):
        self.env.update(GITHUB_EVENT_NAME='workflow_dispatch',GITHUB_REF='refs/heads/main')
        self.native['run'].update(event='workflow_dispatch',head_sha='a'*40);self.native['attempt'].update(event='workflow_dispatch',head_sha='a'*40)
        self.native['jobs']['jobs'][0]['head_sha']='a'*40;self.native['checks']['check_runs'][0]['head_sha']='a'*40
        self.assertEqual(self.observe()['source']['relationship'],'current-main')
        self.rows['/commits/main']['sha']='b'*40
        with self.assertRaisesRegex(ValueError,'current owner-run main'):self.observe()
    def test_cancelled_duplicate_or_wrong_app_native_caller_cannot_issue_receipt(self):
        for mutate in (lambda x:x['jobs']['jobs'][0].update(status='completed',conclusion='cancelled'),lambda x:x['jobs']['jobs'].append(copy.deepcopy(x['jobs']['jobs'][0])),lambda x:x['checks']['check_runs'][0]['app'].update(id=1)):
            original=copy.deepcopy(self.native);mutate(self.native)
            with self.assertRaises(ValueError):self.observe()
            self.native=original
    def test_actual_native_payload_path_and_bounded_identifiers_are_required(self):
        with self.assertRaises(ValueError):identity.event_document({})
        for value in ('0','01','١','1\n','1'*21):
            with self.assertRaises(ValueError):identity.positive(value)
