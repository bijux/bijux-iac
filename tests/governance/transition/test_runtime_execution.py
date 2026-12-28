"""Fence execution while preserving hidden retained grants and explicit recovery."""
import copy
import unittest
from scripts.governance.transition.gitlab import runtime
from tests.governance.transition.test_runtime import project,environments


def queue():return {'pipelines':{status:[] for status in runtime.ACTIVE_PIPELINES},'schedules':[]}


class RuntimeExecutionTests(unittest.TestCase):
    def setUp(self):
        self.identifier=88949971;self.current=project(self.identifier)
        self.environments=environments(self.identifier);self.queue=queue()
        self.records=[];self.writes=[];self.claims=set()

    def observe(self,identifier):
        self.assertEqual(identifier,self.identifier)
        disabled=self.current['builds_access_level']=='disabled'
        return {'project':runtime.project_view(self.current,identifier),
                'environments':None if disabled else copy.deepcopy(self.environments),
                'queue':None if disabled else copy.deepcopy(self.queue)}

    def write(self,method,path,body):
        self.writes.append((method,path,copy.deepcopy(body)));self.current.update(body)

    def claim(self,proposal):
        if proposal['sha256'] in self.claims:return False
        self.claims.add(proposal['sha256']);return True

    def proposal(self):return runtime.plan(self.identifier,self.current,
        environments=self.environments,queue=self.queue)

    def apply(self,proposal=None,*,admit=lambda value:True,write=None):
        return runtime.execute(proposal or self.proposal(),read=lambda path:self.current,
            write=write or self.write,observe_current=self.observe,admit=admit,
            claim=self.claim,retain=self.records.append)

    def test_fence_and_restore_preserve_all_environment_grant_identities(self):
        proposal=self.proposal();original=copy.deepcopy(self.environments)
        frozen=self.apply(proposal)
        self.assertEqual(frozen['builds_access_level'],'disabled')
        self.assertEqual(self.environments,original)
        recovery=runtime.plan(self.identifier,self.current,restore=proposal['retained'],restored_queue=proposal['queue'])
        restored=self.apply(recovery)
        self.assertEqual(restored,proposal['before'])
        self.assertEqual(self.environments,original)
        self.assertEqual([row['state'] for row in self.records],['intent','observed','intent','observed'])
        self.assertNotIn('credential-marker',str(self.records))

    def test_active_queue_or_schedule_and_missing_population_refuse(self):
        for mutation in ('pipeline','canceling','schedule','missing'):
            self.queue=queue()
            if mutation=='pipeline':self.queue['pipelines']['running']=[{'id':9}]
            elif mutation=='canceling':self.queue['pipelines']['canceling']=[{'id':9,'status':'canceling'}]
            elif mutation=='schedule':self.queue['schedules']=[{'id':9,'active':True}]
            else:del self.queue['pipelines']['pending']
            with self.subTest(mutation=mutation),self.assertRaises(ValueError):self.proposal()
        self.assertEqual(self.writes,[])

    def test_late_environment_or_runtime_change_after_admission_refuses(self):
        for mutation in ('environment','runtime'):
            self.setUp();proposal=self.proposal()
            def changed(value):
                if mutation=='environment':self.environments[0]['deploy_access_levels'][0]['id']+=1
                else:self.current['group_runners_enabled']=False
                return True
            with self.subTest(mutation=mutation),self.assertRaises(ValueError):self.apply(proposal,admit=changed)
            self.assertEqual(self.writes,[])

    def test_missing_admission_cannot_claim_or_request(self):
        with self.assertRaises(ValueError):self.apply(admit=lambda value:False)
        self.assertEqual(self.claims,set());self.assertEqual(self.writes,[])

    def test_lost_ack_retains_unknown_and_cannot_replay_same_intent(self):
        proposal=self.proposal()
        def lost(*unused):raise TimeoutError('unknown')
        with self.assertRaises(TimeoutError):self.apply(proposal,write=lost)
        self.assertEqual(self.records[-1]['state'],'unknown')
        with self.assertRaises(ValueError):self.apply(proposal)
        self.assertEqual(self.writes,[])

    def test_personal_disabled_runtime_cannot_be_promoted_to_mutation(self):
        with self.assertRaises(ValueError):runtime.plan(88950131,project(88950131,True),restore={})

    def test_restore_refuses_changed_hidden_grant_after_reenable(self):
        proposal=self.proposal();self.apply(proposal)
        recovery=runtime.plan(self.identifier,self.current,restore=proposal['retained'],restored_queue=proposal['queue'])
        self.environments[0]['deploy_access_levels'][0]['id']+=1
        with self.assertRaises(ValueError):self.apply(recovery)
        self.assertEqual(self.records[-1]['state'],'unknown')

    def test_restore_cannot_infer_hidden_queue_or_accept_changed_inactive_schedule(self):
        proposal=self.proposal();self.apply(proposal)
        with self.assertRaises(ValueError):
            runtime.plan(self.identifier,self.current,restore=proposal['retained'])
        recovery=runtime.plan(self.identifier,self.current,restore=proposal['retained'],restored_queue=proposal['queue'])
        self.queue['schedules']=[{'id':7,'active':False}]
        with self.assertRaises(ValueError):self.apply(recovery)
        self.assertEqual(self.records[-1]['state'],'unknown')
