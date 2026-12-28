"""A later current effect cannot be confused with replay or an original success."""
import copy
import unittest
from unittest.mock import patch

from scripts.governance.transition import requests
from scripts.governance.transition.outcomes import inspection as dispositions
from scripts.governance.transition.github import native_creation,native_policy
from tests.governance.transition import test_rehearsal as isolated
from tests.governance.transition import test_recovery_custody as foundations
from tests.governance.transition.test_native_policy import declared


class NativeCreationEffectTests(unittest.TestCase):
    def setUp(self):
        self.host=isolated.RehearsalCustodyTests();self.host.setUp()
        self.addCleanup(self.host.doCleanups)
        self.fixture=self.host.fixture;self.operator=self.host.host.operator
        patcher=patch.object(dispositions,'ROOT',self.host.host.candidate)
        patcher.start();self.addCleanup(patcher.stop)
        self.host.legacy();self.host.act('freeze-rehearsal-legacy')
        self.interrupt('install-rehearsal-native')
        self.custody=dispositions.inspect(self.operator,self.fixture.request['sha256'],
            self.fixture.current['repository'],operator=self.fixture.current['operator'])
        self.current=self.fixture.observe()

    def interrupt(self,operation):
        write=self.fixture.broker.write
        def lost(*args,**kwargs):
            write(*args,**kwargs)
            raise TimeoutError('controlled acknowledgement loss')
        with patch.object(self.fixture.broker,'write',side_effect=lost):
            with self.assertRaises(TimeoutError):self.fixture.apply(operation)

    def effect(self,current=None,custody=None):
        current=self.current if current is None else current
        return native_creation.effect(self.custody if custody is None else custody,current,
                                      sources=current['sources'])

    def test_unique_actual_isolated_effect_retains_unknown_and_never_replays_creation(self):
        writes=len(self.fixture.broker.writes)
        result=self.effect()
        self.assertEqual(result['after'],self.current['isolated'])
        self.assertFalse(result['retry_allowed']);self.assertFalse(result['writer_grants'])
        self.assertEqual(self.custody['observations'][-1]['record']['state'],'unknown')
        self.assertEqual(len(self.fixture.broker.writes),writes)
        with self.assertRaises(ValueError):self.host.act('install-rehearsal-native')

    def test_missing_ambiguous_or_reused_created_identity_refuses(self):
        native=self.effect()['resource']
        for mutation in ('missing','ambiguous','reused'):
            current=copy.deepcopy(self.current);rows=current['isolated']['rulesets']
            if mutation=='missing':rows.remove(native)
            elif mutation=='ambiguous':rows.append({**copy.deepcopy(native),'id':native['id']+1})
            else:next(row for row in rows if row['id']==native['id'])['id']=rows[0]['id']
            with self.subTest(mutation=mutation),self.assertRaises(ValueError):self.effect(current)

    def test_changed_main_branch_workflow_setting_fence_or_operator_refuses(self):
        for mutation in ('main','branch','workflow','actions','fence','operator'):
            current=copy.deepcopy(self.current);snapshot=current['isolated']
            if mutation=='main':snapshot['main_sha']='f'*40
            elif mutation=='branch':snapshot['branch_sha']='f'*40
            elif mutation=='workflow':snapshot['workflows'][0]['state']='disabled_manually'
            elif mutation=='actions':snapshot['actions']['enabled']=not snapshot['actions']['enabled']
            elif mutation=='fence':snapshot['rulesets'][0]['bypass_actors']=[{'actor_type':'User','actor_id':1,'bypass_mode':'always'}]
            else:current['operator']['github']['id']=1
            with self.subTest(mutation=mutation),self.assertRaises(ValueError):self.effect(current)

    def test_other_foundation_advancement_is_explicit_in_the_new_source_binding(self):
        current=copy.deepcopy(self.current)
        current['sources']['bijux/bijux-std']['github']='f'*40
        self.assertEqual(self.effect(current)['resource'],self.effect()['resource'])
        with self.assertRaises(ValueError):native_creation.effect(self.custody,current,sources=self.current['sources'])

    def test_changed_inspection_or_noncreation_operation_cannot_be_substituted(self):
        changed=copy.deepcopy(self.custody);changed['operation']['method']='PUT'
        with self.assertRaises(ValueError):self.effect(custody=changed)
        changed['sha256']=requests.digest({k:v for k,v in changed.items() if k!='sha256'})
        with self.assertRaises(ValueError):self.effect(custody=changed)


class FoundationCreationEffectTests(unittest.TestCase):
    def test_actual_lost_foundation_creation_requires_unchanged_target_and_fences(self):
        host=foundations.HistoricalCustodyTests();host.setUp();self.addCleanup(host.doCleanups)
        host.freeze();fixture=host.fixture
        with patch.object(dispositions,'ROOT',host.candidate),patch.object(native_policy,'contract',return_value=declared()):
            write=fixture.broker.write
            def lost(*args,**kwargs):
                write(*args,**kwargs)
                raise TimeoutError('controlled acknowledgement loss')
            with patch.object(fixture.broker,'write',side_effect=lost):
                with self.assertRaises(TimeoutError):fixture.apply('install-native-policy')
            custody=dispositions.inspect(host.operator,fixture.request['sha256'],'bijux/bijux-iac',
                                          operator=fixture.current['operator'])
            current=fixture.observe()
            result=native_creation.effect(custody,current,sources=current['sources'])
            self.assertEqual(result['resource']['id'],900)
            self.assertEqual(result['after'],result['resource'])
            for mutation in ('source','rules','effective','runtime'):
                changed=copy.deepcopy(current)
                if mutation=='source':changed['sources']['bijux/bijux-iac']['github']='f'*40
                elif mutation=='rules':changed['github']['rulesets'][0]['name']='changed old fence'
                elif mutation=='effective':changed['github']['effective_rules'].pop()
                else:changed['gitlab']['88949971']['project']['builds_access_level']='enabled'
                with self.subTest(mutation=mutation),self.assertRaises(ValueError):
                    native_creation.effect(custody,changed,sources=changed['sources'])
