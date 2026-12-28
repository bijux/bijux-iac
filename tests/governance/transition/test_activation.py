"""Only admitted current proof may retire the retained legacy integration fence."""
import copy
from pathlib import Path
import unittest
from unittest.mock import patch
from scripts.governance.transition.github import activation,native_policy
from scripts.governance.transition.qualification.verification import Capability,_TOKEN
from tests.governance.transition import test_native_policy as fixture


class ActivationTests(unittest.TestCase):
    def setUp(self):
        self.host=fixture.ProspectivePolicyTests();self.host.setUp();self.addCleanup(self.host.doCleanups)
        self.native=self.host.apply();self.host.writes=[];self.host.claims=set();self.host.records=[]
        self.summary={'repository':self.host.repository,'repository_id':1223469411,
            'current_production_proof':True,'accepted_main':self.host.source,'writer_grants':False,'required_contexts':fixture.declared()['contexts']}
        owner=self
        class Qualified:
            admitted=type('Admitted',(),{'current':lambda self,**kwargs:None})()
            def fresh(self):
                if owner.revoked:raise ValueError('controlled revoked review')
        self.revoked=False;self.cap=Capability(Qualified(),self.summary,_TOKEN)
        self.proposal=self.plan()
    def plan(self,cap=None):
        return activation.plan(self.host.repository,1223469411,self.host.source,self.host.retained,
            self.host.frozen,self.host.history,self.native,self.host.rows,qualification=cap or self.cap)
    def apply(self,*,write=None,admit=lambda value:True):
        return activation.execute(self.proposal,qualification=self.cap,read=self.host.read,
            write=write or self.host.write,observe_current=lambda repository:copy.deepcopy(self.host.rows),
            admit=admit,claim=self.host.claim,retain=self.host.records.append)

    def test_retirement_deletes_only_legacy_and_keeps_native_history_and_full_pr_parameters(self):
        result=self.apply();self.assertEqual(result['native_id'],self.native['id'])
        self.assertEqual(self.host.rows,[self.host.history,self.native])
        self.assertEqual(self.host.writes,[('DELETE',self.proposal['endpoint'],{})])
        self.assertNotEqual(self.native['id'],self.host.retained['id'])
        pr=next(row for row in self.native['rules'] if row['type']=='pull_request')
        self.assertIn('retained_provider_extension',pr['parameters'])

    def test_json_flags_incomplete_contexts_and_unretained_ids_never_supply_admission(self):
        with self.assertRaises(ValueError):self.plan(self.summary)
        self.cap._summary['required_contexts']=self.summary['required_contexts'][:-1]
        with self.assertRaises(ValueError):self.plan()
        self.cap._summary=copy.deepcopy(self.summary);self.host.rows.remove(self.native)
        with self.assertRaises(ValueError):self.plan()

    def test_changed_source_history_or_missing_user_decision_prevents_delete(self):
        with self.assertRaises(ValueError):self.apply(admit=lambda value:False)
        self.host.source='f'*40
        with self.assertRaises(ValueError):self.apply()
        self.host.source=self.proposal['source_revision'];self.host.rows[1]['bypass_actors']=[{'actor_id':1}]
        with self.assertRaises(ValueError):self.apply()
        self.assertEqual(self.host.writes,[])

    def test_lost_delete_ack_retains_unknown_and_does_not_replay(self):
        def lost(*args):self.host.write(*args);raise TimeoutError('controlled lost ack')
        with self.assertRaises(TimeoutError):self.apply(write=lost)
        with self.assertRaises(ValueError):self.apply()
        self.assertEqual(len(self.host.writes),1);self.assertEqual(self.host.records[-1]['state'],'unknown')

    def test_changed_descriptor_cannot_broaden_after_recomputed_hash(self):
        from scripts.governance.transition.requests import digest
        self.proposal['endpoint']='repos/'+self.host.repository+'/rulesets/'+str(self.native['id'])
        self.proposal['sha256']=digest({key:value for key,value in self.proposal.items() if key!='sha256'})
        with self.assertRaises(ValueError):self.apply()
        self.assertEqual(self.host.writes,[])


class AdmittedActivationControllerTests(unittest.TestCase):
    def setUp(self):
        from tests.governance.transition import test_controller as host
        from tests.governance.transition import test_validation_activation as stage
        from scripts.governance.transition import requests
        from scripts.governance.transition.gitlab import runtime
        self.host=host.AdmittedControllerTests();self.host.setUp();self.addCleanup(self.host.doCleanups)
        self.stage=stage.ValidationActivationTests();self.stage.setUp();self.addCleanup(self.stage.doCleanups)
        original=copy.deepcopy(self.host.request['before']);self.host.apply('freeze-admission')
        for number in (88949971,88950131):self.host.apply('freeze-gitlab-writers',project_id=number)
        def observe_runtime(number):
            value=self.host.current['gitlab'][str(number)]
            return {'project':copy.deepcopy(value['project']),'environments':copy.deepcopy(value.get('environments')),
                'queue':{'pipelines':value['pipelines'],'schedules':value['schedules']}}
        self.host.apply('fence-ci-runtime',project_id=88949971,observe_runtime=observe_runtime)
        patcher=patch.object(native_policy,'contract',side_effect=lambda repository:fixture.declared())
        patcher.start();self.addCleanup(patcher.stop)
        native=self.host.apply('install-native-policy')['after']
        state=copy.deepcopy(self.stage.current);state['actions']['enabled']=True
        state['workflow_permissions']={'default_workflow_permissions':'read','can_approve_pull_request_reviews':False}
        for row in state['workflows']:row['state']='disabled_manually' if row['id']==9 else 'active'
        self.host.current['github'].update({key:value for key,value in state.items() if key!='validation_source'})
        self.host.current['validation_source']=state['validation_source']
        old=original['gitlab']['88949971']
        self.host.current['retained_custody']={'retained_admission':original['github']['rulesets'][0],
            'retained_gitlab':original['gitlab'],'native_policy':native,
            'runtime_custody':{'88949971':{'retained_environments':runtime.retain_environments(88949971,old['project'],old['environments']),
                'drained_queue':{'pipelines':old['pipelines'],'schedules':old['schedules']}}}}
        self.revoked=False;owner=self
        class Qualified:
            admitted=type('Admitted',(),{'current':lambda self,**kwargs:None})()
            def fresh(self):
                if owner.revoked:raise ValueError('controlled late review revocation')
        self.cap=Capability(Qualified(),{'repository':'bijux/bijux-iac','repository_id':1223469411,
            'accepted_main':'a'*40,'current_production_proof':True,'writer_grants':False,
            'required_contexts':fixture.declared()['contexts']},_TOKEN)
        self.host.current['native_qualification']=self.cap.summary()
        raw=copy.deepcopy(self.host.request);raw.pop('sha256');raw.update(request_id='9'*32,
            scope='foundation-transition',allowed_operations=[activation.OPERATION],before=self.host.observe())
        self.host.request=requests.seal(raw,now=150);self.host.broker.writes=[]

    def test_real_controller_custody_retirement_keeps_native_and_disabled_gitlab(self):
        result=self.host.apply(activation.OPERATION,qualification=self.cap)
        self.assertEqual(result['after']['native_id'],900)
        self.assertEqual(len(self.host.broker.writes),1)
        self.assertEqual(self.host.broker.writes[0][1],'DELETE')
        self.assertEqual(self.host.current['gitlab']['88949971']['project']['builds_access_level'],'disabled')

    def test_late_review_revocation_cannot_lift_last_fence(self):
        self.host.broker.before_guard=lambda:setattr(self,'revoked',True)
        with self.assertRaises(ValueError):self.host.apply(activation.OPERATION,qualification=self.cap)
        self.assertEqual(self.host.broker.writes,[])
        self.assertEqual(len(list(Path(self.host.directory.name).glob('*.unresolved.json'))),1)

    def test_late_role_or_source_change_still_refuses_after_proof_refresh(self):
        self.host.broker.before_guard=lambda:self.host.current['github'].update(collaborators=[{'id':7,'role_name':'admin'}])
        with self.assertRaises(ValueError):self.host.apply(activation.OPERATION,qualification=self.cap)
        self.assertEqual(self.host.broker.writes,[])
