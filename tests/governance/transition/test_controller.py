"""Join actual filesystem custody with represented actor/source/write boundaries."""
import copy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from scripts.governance.transition import controller,requests
from scripts.governance.transition.custody import IntentStore
from scripts.governance.transition.journal import RequestStore
from scripts.governance.transition.github.admission import TARGETS
from scripts.inventory.repositories import ROOT
from tests.governance.transition.fixtures import admission_rows
from tests.governance.transition.test_requests import payload
from tests.governance.transition import test_gitlab_custody as gitlab_fixtures
from tests.governance.transition.test_preflight import Fixture
from scripts.governance.transition.preflight import capture
from scripts.governance.transition.observations import Census


def effective(rows):
    return [{**copy.deepcopy(rule),'ruleset_id':row['id'],'ruleset_source':row['source'],
             'ruleset_source_type':'Repository'} for row in rows for rule in row['rules']]


class Broker:
    write_enabled=False
    def __init__(self,current):
        self.current=current;self.writes=[];self.before_guard=None
        self.pins={provider:{**value,'path':'/fixture/'+provider}
                   for provider,value in current['operator_transport'].items()}
    def read(self,provider,path):
        parts=path.split('/')
        if provider=='github':
            if len(parts)==3:return {'id':TARGETS[self.current['repository']],
                'full_name':self.current['repository'],'default_branch':'main'}
            if path.endswith('/actions/permissions'):return copy.deepcopy(self.current['github']['actions'])
            if path.endswith('/actions/permissions/workflow'):return copy.deepcopy(self.current['github']['workflow_permissions'])
            if path.endswith('/git/ref/heads/main'):return {'object':{'sha':self.current['sources'][self.current['repository']]['github']}}
            if '/actions/policies/' in path:return copy.deepcopy(controller.one(self.current['github']['action_policies'],int(parts[-1])))
            if '/actions/workflows/' in path:return copy.deepcopy(controller.one(self.current['github']['workflows'],int(parts[-1])))
            return copy.deepcopy(controller.one(self.current['github']['rulesets'],int(parts[-1])))
        project=self.current['gitlab'][parts[1]]
        if len(parts)==2:return copy.deepcopy(project['project'])
        if parts[2]=='protected_branches':return copy.deepcopy(controller.one(project['branches'],'main',key='name'))
        return copy.deepcopy(controller.one(project['deploy_keys'],int(parts[-1])))
    def write(self,provider,method,path,body):
        assert self.write_enabled is True
        if self.before_guard is not None:self.before_guard()
        if self.mutation_guard is not None:assert self.mutation_guard() is True
        self.writes.append((provider,method,path,copy.deepcopy(body)))
        parts=path.split('/')
        if provider=='github':
            if path.endswith('/actions/permissions/workflow'):
                self.current['github']['workflow_permissions'].update(body);return
            if path.endswith('/actions/permissions'):
                self.current['github']['actions'].update(body);return
            if '/actions/policies' in path:
                if method=='POST':
                    resource={**copy.deepcopy(body),'id':901,'target':'actions',
                        'source':self.current['repository'],'source_type':'Repository'}
                    self.current['github']['action_policies'].append(resource);return copy.deepcopy(resource)
                self.current['github']['action_policies']=[row for row in self.current['github']['action_policies']
                                                          if str(row['id'])!=parts[-1]]
                return
            if method=='POST':
                resource={**copy.deepcopy(body),'id':900,'source':self.current['repository'],
                          'source_type':'Repository','created_at':'server-time','updated_at':'server-time'}
                self.current['github']['rulesets'].append(resource)
                self.current['github']['rulesets'].sort(key=lambda row:row['id'])
                return copy.deepcopy(resource)
            if method=='DELETE':
                self.current['github']['rulesets']=[row for row in self.current['github']['rulesets'] if str(row['id'])!=parts[-1]]
                return
            if '/actions/workflows/' in path:
                controller.one(self.current['github']['workflows'],int(parts[-2])).update(
                    state='active' if path.endswith('/enable') else 'disabled_manually')
                return
            resource=controller.one(self.current['github']['rulesets'],int(parts[-1]))
            resource.update(copy.deepcopy(body),updated_at='server-time')
        elif len(parts)==2:
            project=self.current['gitlab'][parts[1]];project['project'].update(body)
            if body['builds_access_level']=='disabled':
                project.pop('environments');project.pop('pipelines');project.pop('schedules')
                project['execution']={'status':'runtime-disabled','environment':'unavailable',
                                      'queues':'unavailable','schedules':'unavailable'}
            else:
                from tests.governance.transition.test_runtime import environments
                from tests.governance.transition.test_runtime_execution import queue
                project.pop('execution');project.update(environments=environments(int(parts[1])),**queue())
        elif parts[2]=='protected_branches':
            branch=controller.one(self.current['gitlab'][parts[1]]['branches'],'main',key='name')
            branch['merge_access_levels'][0].update(access_level=body['allowed_to_merge'][0]['access_level'],
                                                   access_level_description='No one' if body['allowed_to_merge'][0]['access_level']==0 else 'Maintainers')
        else:controller.one(self.current['gitlab'][parts[1]]['deploy_keys'],int(parts[-1])).update(body)


class Ledger:
    def verify(self,request,*,operator,now):
        if now>=190:raise ValueError('Expired external decision')
        return {'request_sha256':request['sha256'],'decision_sha256':'d'*64,'expires_at':190}


class AdmittedControllerTests(unittest.TestCase):
    def setUp(self):
        parent=ROOT/'artifacts/transition-controller';parent.mkdir(parents=True,exist_ok=True)
        self.directory=tempfile.TemporaryDirectory(dir=parent);self.addCleanup(self.directory.cleanup)
        self.store=IntentStore(self.directory.name);self.addCleanup(self.store.close)
        self.current=capture(Census(Fixture()),'bijux/bijux-iac')
        rows=next(row for row in admission_rows() if row['repository']=='bijux/bijux-iac')
        self.current['github']['rulesets']=[copy.deepcopy(rows['observed_before']),copy.deepcopy(rows['history_guard_before'])]
        self.current['github']['effective_rules']=effective(self.current['github']['rulesets'])
        for identifier in (88949971,88950131):
            fixture=gitlab_fixtures.GitLabFreezeTests();fixture.setUp();fixture.select(identifier)
            project=self.current['gitlab'][str(identifier)]
            project['branches']=[fixture.branch_before]
            project['deploy_keys']=[] if identifier==88949971 else [fixture.before]
        value=payload();self.current['sources']=copy.deepcopy(value['sources'])
        value['before']=copy.deepcopy(self.current)
        value['allowed_operations']=['freeze-admission','restore-admission','freeze-gitlab-writers',
                                     'restore-gitlab-writers','fence-ci-runtime','restore-ci-runtime','quarantine-workflows',
                                     'install-native-policy','remove-prospective-native-policy']
        value['allowed_operations']+=['restrict-validation-permissions','enable-validation-workflow',
                                      'enable-read-only-validation','disable-validation-execution','freeze-native-policy',
                                      'install-validation-event-policy','remove-validation-event-policy']
        self.request=requests.seal(value,now=150)
        self.broker=Broker(self.current);self.ledger=Ledger();self.now=150;self.observations=0

    def observe(self):
        self.observations+=1
        self.current['github']['effective_rules']=effective(self.current['github']['rulesets'])
        return copy.deepcopy(self.current)

    def apply(self,operation,**kwargs):
        return controller.apply(self.request,operation,store=self.store,ledger=self.ledger,
            broker=self.broker,observe=self.observe,runner=lambda:self.request['runner'],
            standard=lambda:self.request['standard'],clock=lambda:self.now,**kwargs)

    def test_freeze_and_recovery_bind_one_reviewed_request_and_actual_journal(self):
        frozen=self.apply('freeze-admission')
        self.assertEqual(frozen['after']['bypass_actors'],[])
        self.assertTrue(controller.is_frozen(self.observe()))
        restored=self.apply('restore-admission')
        self.assertEqual(restored['after']['rules'],self.request['before']['github']['rulesets'][0]['rules'])
        self.assertFalse(self.broker.write_enabled)
        self.assertEqual(len(RequestStore(self.store,self.request,now=150).completed()),2)

    def test_gitlab_writer_route_requires_global_zero_bypass_fence(self):
        with self.assertRaises(ValueError):self.apply('freeze-gitlab-writers',project_id=88949971)
        self.assertEqual(self.broker.writes,[])
        self.apply('freeze-admission')
        self.apply('freeze-gitlab-writers',project_id=88949971)
        self.apply('freeze-gitlab-writers',project_id=88950131)
        self.assertEqual(len(self.broker.writes),3)
        self.apply('restore-gitlab-writers',project_id=88950131)
        self.apply('restore-gitlab-writers',project_id=88949971)
        self.apply('restore-admission')
        self.assertEqual(len(self.broker.writes),6)

    def test_missing_external_decision_and_changed_sources_cannot_request(self):
        class Missing:
            def verify(self,*args,**kwargs):raise ValueError('Missing actual user decision')
        self.ledger=Missing()
        with self.assertRaises(ValueError):self.apply('freeze-admission')
        self.ledger=Ledger();self.current['sources']['bijux/bijux-iac']['github']='f'*40
        with self.assertRaises(ValueError):self.apply('freeze-admission')
        self.assertEqual(self.broker.writes,[])

    def test_final_prepost_expiry_retains_hold_without_any_mutation(self):
        original=self.ledger.verify;calls=0
        def verify(*args,**kwargs):
            nonlocal calls
            calls+=1
            if calls==2:self.now=190
            return original(*args,**kwargs)
        self.ledger.verify=verify
        with self.assertRaises(ValueError):self.apply('freeze-admission')
        self.assertEqual(self.broker.writes,[])
        self.assertFalse(self.broker.write_enabled)
        self.assertEqual(len(list(Path(self.directory.name).glob('*.unresolved.json'))),1)

    def test_changed_reviewed_roles_before_final_request_are_not_hidden(self):
        original=self.store.claim
        def changed(value):
            claimed=original(value)
            self.current['github']['collaborators']=[{'id':7,'role_name':'admin'}]
            return claimed
        with patch.object(self.store,'claim',side_effect=changed):
            with self.assertRaises(ValueError):self.apply('freeze-admission')
        self.assertEqual(self.broker.writes,[])

    def test_recovery_with_github_execution_enabled_or_changed_effective_rule_refuses(self):
        self.apply('freeze-admission');self.current['github']['actions']['enabled']=True
        with self.assertRaises(ValueError):self.apply('restore-admission')
        self.assertEqual(len(self.broker.writes),1)

    def test_different_pinned_operator_binary_cannot_borrow_user_decision(self):
        self.broker.pins['github']['sha256']='f'*64
        with self.assertRaises(ValueError):self.apply('freeze-admission')
        self.assertEqual(self.broker.writes,[])

    def assert_late_drift(self,field):
        def changed():
            if field=='source':self.current['sources']['bijux/bijux-iac']['github']='f'*40
            else:self.current['github']['collaborators']=[{'id':7,'role_name':'admin'}]
        self.broker.before_guard=changed
        with self.assertRaises(ValueError):self.apply('freeze-admission')
        self.assertEqual(self.broker.writes,[])
        self.assertFalse(self.broker.write_enabled)
        self.assertEqual(len(list(Path(self.directory.name).glob('*.unresolved.json'))),1)

    def test_source_drift_during_broker_latency_refuses_before_mutation(self):
        self.assert_late_drift('source')

    def test_role_drift_during_broker_latency_refuses_before_mutation(self):
        self.assert_late_drift('role')

    def test_complete_recovery_retains_environment_rows_and_all_writer_custody(self):
        original=copy.deepcopy(self.current['gitlab'])
        self.apply('freeze-admission')
        for identifier in (88949971,88950131):self.apply('freeze-gitlab-writers',project_id=identifier)
        def observe_runtime(identifier):
            value=self.current['gitlab'][str(identifier)]
            return {'project':copy.deepcopy(value['project']),
                'environments':copy.deepcopy(value.get('environments')),
                'queue':None if 'execution' in value else
                    {'pipelines':copy.deepcopy(value['pipelines']),'schedules':copy.deepcopy(value['schedules'])}}
        self.apply('fence-ci-runtime',project_id=88949971,observe_runtime=observe_runtime)
        self.assertNotIn('environments',self.current['gitlab']['88949971'])
        self.apply('restore-ci-runtime',project_id=88949971,observe_runtime=observe_runtime)
        for identifier in (88950131,88949971):self.apply('restore-gitlab-writers',project_id=identifier)
        self.apply('restore-admission')
        self.assertEqual(self.current['gitlab'],original)
        self.assertEqual(len(self.broker.writes),8)

    def test_quarantine_requires_global_fence_and_does_not_restore_execution(self):
        self.current['github']['workflows'][0]['state']='active'
        value=copy.deepcopy(self.request);value.pop('sha256');value['before']=copy.deepcopy(self.current)
        self.request=requests.seal(value,now=150)
        with self.assertRaises(ValueError):self.apply('quarantine-workflows',workflow_id=9)
        self.apply('freeze-admission')
        self.apply('quarantine-workflows',workflow_id=9,
                   observe_workflows=lambda repository:copy.deepcopy(self.current['github']['workflows']))
        self.assertEqual(self.current['github']['workflows'][0]['state'],'disabled_manually')
        self.assertFalse(self.current['github']['actions']['enabled'])

    def test_prospective_policy_can_be_removed_before_restoring_legacy_writer(self):
        from tests.governance.transition.test_native_policy import declared
        def observe_runtime(identifier):
            value=self.current['gitlab'][str(identifier)]
            return {'project':copy.deepcopy(value['project']),
                'environments':copy.deepcopy(value.get('environments')),
                'queue':None if 'execution' in value else
                    {'pipelines':copy.deepcopy(value['pipelines']),'schedules':copy.deepcopy(value['schedules'])}}
        self.apply('freeze-admission')
        for identifier in (88949971,88950131):self.apply('freeze-gitlab-writers',project_id=identifier)
        with patch.object(controller.native_policy,'contract',return_value=declared()):
            with self.assertRaises(ValueError):self.apply('install-native-policy')
            self.apply('fence-ci-runtime',project_id=88949971,observe_runtime=observe_runtime)
            created=self.apply('install-native-policy')['after']
            self.assertEqual(created['id'],900)
            self.assertTrue(controller.is_frozen(self.observe()))
            self.apply('remove-prospective-native-policy')
        self.assertFalse(any(row['id']==900 for row in self.current['github']['rulesets']))
        self.assertFalse(self.current['github']['actions']['enabled'])

    def test_read_only_activation_and_recovery_keep_both_provider_writers_fenced(self):
        from tests.governance.transition import test_validation_activation as stage_fixtures
        fixture=stage_fixtures.ValidationActivationTests();fixture.setUp();self.addCleanup(fixture.doCleanups)
        self.current['github'].update({key:copy.deepcopy(fixture.current[key])
                                      for key in ('actions','workflow_permissions','workflows')})
        self.current['validation_source']=copy.deepcopy(fixture.current['validation_source'])
        value=copy.deepcopy(self.request);value.pop('sha256');value['before']=copy.deepcopy(self.current)
        self.request=requests.seal(value,now=150)
        def observe_runtime(identifier):
            value=self.current['gitlab'][str(identifier)]
            return {'project':copy.deepcopy(value['project']),
                'environments':copy.deepcopy(value.get('environments')),
                'queue':None if 'execution' in value else
                    {'pipelines':copy.deepcopy(value['pipelines']),'schedules':copy.deepcopy(value['schedules'])}}
        self.apply('freeze-admission')
        with self.assertRaises(ValueError):self.apply('restrict-validation-permissions')
        for identifier in (88949971,88950131):self.apply('freeze-gitlab-writers',project_id=identifier)
        self.apply('fence-ci-runtime',project_id=88949971,observe_runtime=observe_runtime)
        self.apply('quarantine-workflows',workflow_id=9,
            observe_workflows=lambda repository:copy.deepcopy(self.current['github']['workflows']))
        self.apply('restrict-validation-permissions')
        for identifier in (7,8):self.apply('enable-validation-workflow',workflow_id=identifier)
        with self.assertRaises(ValueError):self.apply('enable-read-only-validation')
        self.apply('install-validation-event-policy')
        self.apply('enable-read-only-validation')
        self.assertTrue(self.current['github']['actions']['enabled'])
        controller.require_global_fence(self.observe())
        controller.require_gitlab_fenced(self.request,self.observe(),runtime_closed=True)
        self.apply('disable-validation-execution')
        self.apply('remove-validation-event-policy')
        self.assertEqual(self.current['github']['action_policies'],[])
        self.apply('restore-ci-runtime',project_id=88949971,observe_runtime=observe_runtime)
        for identifier in (88950131,88949971):self.apply('restore-gitlab-writers',project_id=identifier)
        self.apply('restore-admission')
        self.assertFalse(self.current['github']['actions']['enabled'])

    def test_post_github_commit_freeze_uses_only_historical_native_id_then_disables_execution(self):
        from tests.governance.transition import test_native_fence as native_fixtures
        fixture=native_fixtures.NativeFreezeTests();fixture.setUp();self.addCleanup(fixture.doCleanups)
        original=copy.deepcopy(self.request['before'])
        self.current['github']['rulesets']=copy.deepcopy(fixture.rows)
        self.current['github']['actions']['enabled']=True
        self.current['sources']['bijux/bijux-iac']['github']='f'*40
        self.current['validation_source']={'status':'not-required-for-execution-disable'}
        self.current['retained_custody']={'native_policy':copy.deepcopy(fixture.native),
            'retained_admission':original['github']['rulesets'][0]}
        self.current['github']['effective_rules']=effective(self.current['github']['rulesets'])
        value=copy.deepcopy(self.request);value.pop('sha256');value['runner']['revision']='f'*40
        value.update(sources=copy.deepcopy(self.current['sources']),before=copy.deepcopy(self.current))
        self.request=requests.seal(value,now=150)
        result=self.apply('freeze-native-policy')
        self.assertEqual(result['after']['id'],fixture.native['id'])
        self.assertEqual(self.current['sources']['bijux/bijux-iac']['github'],'f'*40)
        self.assertNotIn(fixture.legacy_id,[row['id'] for row in self.current['github']['rulesets']])
        self.apply('disable-validation-execution')
        self.assertFalse(self.current['github']['actions']['enabled'])
        self.assertEqual(self.current['sources']['bijux/bijux-iac']['github'],'f'*40)
