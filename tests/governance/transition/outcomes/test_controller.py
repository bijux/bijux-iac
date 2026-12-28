"""New authenticated decisions reconcile current effects without replacing unknown history."""
import copy
import hashlib
import json
import unittest
from unittest.mock import patch

from scripts.governance.transition import recovery_custody,rehearsal,requests
from scripts.governance.transition.custody import encoded
from scripts.governance.transition.journal import RequestStore
from scripts.governance.transition.execution import repository_lock
from scripts.governance.transition.outcomes import controller,custody,inspection
from scripts.governance.transition.github import native_policy
from tests.governance.transition import test_native_creation as effects
from tests.governance.transition import test_recovery_custody as foundations
from tests.governance.transition.test_native_policy import declared


class ReconciliationControllerTests(unittest.TestCase):
    def setUp(self):
        self.effects=effects.NativeCreationEffectTests();self.effects.setUp()
        self.addCleanup(self.effects.doCleanups)
        self.fixture=self.effects.fixture;self.root=self.effects.operator
        self.repository=self.fixture.current['repository'];self.original=self.fixture.request
        self.now=210
        (self.root/'outcomes').mkdir(mode=0o700)
        self.outcomes=self.root/'outcomes'/'1513781568';self.outcomes.mkdir(mode=0o700)
        self.marker=self.root/'intents'/(hashlib.sha256(self.repository.encode()).hexdigest()+'.unresolved.json')
        self.marker_bytes=self.marker.read_bytes()
        patcher=patch.object(controller,'ROOT',self.effects.host.host.candidate)
        patcher.start();self.addCleanup(patcher.stop)
        self.request,self.inspection=self.prepare()
        self.now=225

    def prepare(self):
        return controller.prepare(self.root,self.original['sha256'],self.repository,
            observe=self.fixture.observe,runner=lambda:self.original['runner'],
            standard=lambda:self.original['standard'],clock=lambda:self.now,lifetime=300)

    def approve(self,request=None):
        request=self.request if request is None else request
        value={**copy.deepcopy(self.effects.host.host.record),'request_sha256':request['sha256'],
               'runner_revision':request['runner']['revision'],'repository_id':request['repository']['id'],
               'recorded_at':request['issued_at']+10,'expires_at':request['expires_at']-10,
               'provenance':{'surface':'authenticated-user-conversation','reference':'represented-new-decision'}}
        path=self.root/'decisions'/(request['sha256']+'.decision.json')
        path.write_text(json.dumps(value));path.chmod(0o600)

    def adopt(self):
        return controller.adopt(self.request,self.root,broker=self.fixture.broker,
            observe=self.fixture.observe,runner=lambda:self.original['runner'],
            standard=lambda:self.original['standard'],clock=lambda:self.now)

    def original_history(self):
        return {path.name:path.read_bytes() for path in (self.root/'intents').iterdir()
                if path.is_file() and not path.name.endswith(('.lock','.unresolved.json'))}

    def test_preparation_does_not_create_new_consent_or_change_original_unknown(self):
        self.assertEqual(self.request['allowed_operations'],[custody.OPERATION])
        self.assertEqual(self.request['before']['observations'][0],self.request['before']['observations'][1])
        self.assertEqual(self.request['before']['uncertain_custody_sha256'],self.inspection['sha256'])
        self.assertEqual(list(self.outcomes.iterdir()),[])
        self.assertFalse((self.root/'decisions'/(self.request['sha256']+'.decision.json')).exists())
        with self.assertRaises(ValueError):self.adopt()
        self.assertEqual(self.marker.read_bytes(),self.marker_bytes)

    def test_new_genuine_decision_records_later_effect_and_preserves_every_original_record(self):
        self.approve();before=self.original_history();writes=len(self.effects.host.provider.writes)
        result=self.adopt()
        self.assertEqual(result['status'],'reconciled-current-effect');self.assertFalse(result['remote_writes'])
        self.assertFalse(self.marker.exists())
        for name,body in before.items():self.assertEqual((self.root/'intents'/name).read_bytes(),body)
        self.assertEqual(len(self.effects.host.provider.writes),writes)
        record=json.loads((self.outcomes/(result['reconciliation_sha256']+'.observation.json')).read_bytes())
        self.assertEqual(encoded(record['original_marker']),self.marker_bytes)
        self.assertEqual(record['inspection']['observations'][-1]['record']['state'],'unknown')
        with self.assertRaises(ValueError):
            RequestStore(self.fixture.store,self.original,now=self.original['issued_at']).completed()
        historical=rehearsal.retained(self.root,self.original['sha256'],self.repository,
                                      operator=self.fixture.current['operator'])
        self.assertIsNotNone(historical['facts']['legacy_before_freeze'])
        self.assertFalse(historical['writer_grants'])

    def test_stale_source_or_observed_effect_cannot_use_an_earlier_new_decision(self):
        self.approve();self.effects.host.provider.head='f'*40
        with self.assertRaises(ValueError):self.adopt()
        self.assertEqual(self.marker.read_bytes(),self.marker_bytes)
        self.assertEqual(list(self.outcomes.iterdir()),[])

    def test_expired_decision_cannot_clear_the_original_hold(self):
        self.approve();self.now=self.request['expires_at']
        with self.assertRaises(ValueError):self.adopt()
        self.assertTrue(self.marker.exists());self.assertEqual(list(self.outcomes.iterdir()),[])

    def test_expiry_after_durable_new_claim_retains_both_claim_and_original_hold(self):
        self.approve();original=self.fixture.observe;calls=0
        def delayed():
            nonlocal calls
            value=original();calls+=1
            if calls==2:self.now=self.request['expires_at']
            return value
        with patch.object(self.fixture,'observe',side_effect=delayed):
            with self.assertRaises(ValueError):self.adopt()
        self.assertTrue((self.outcomes/(self.request['sha256']+'.intent.json')).exists())
        self.assertTrue(self.marker.exists())
        self.assertEqual(list(self.outcomes.glob('*.observation.json')),[])

    def test_interrupted_later_record_needs_another_new_decision_then_permits_recovery(self):
        self.approve();retain=custody.retain
        def interrupted(*args):retain(*args);raise KeyboardInterrupt('controlled after durable append')
        with patch.object(custody,'retain',side_effect=interrupted):
            with self.assertRaises(KeyboardInterrupt):self.adopt()
        records=list(self.outcomes.glob('*.observation.json'));self.assertEqual(len(records),1)
        original_record=records[0].read_bytes();self.assertTrue(self.marker.exists())
        with self.assertRaises(ValueError):self.adopt()
        with self.assertRaises(ValueError):rehearsal.retained(self.root,self.original['sha256'],self.repository,
                                                            operator=self.fixture.current['operator'])
        with controller.host(self.root,self.repository) as (intents,ledger,_):
            with repository_lock(intents,self.repository) as key:
                value=inspection.capture(intents,ledger,self.original['sha256'],self.repository,
                                         operator=self.fixture.current['operator'],key=key)
                inspection.bind_read_custody(intents,value)
                with self.assertRaisesRegex(ValueError,'not yet reconciled'):
                    rehearsal.retained(self.root,self.original['sha256'],self.repository,
                                       operator=self.fixture.current['operator'])
        self.now=600;self.request,_=self.prepare()
        self.assertEqual(self.request['before']['previous_reconciliation'],records[0].name[:64])
        self.approve();self.now=625;self.adopt()
        self.assertEqual(records[0].read_bytes(),original_record);self.assertFalse(self.marker.exists())
        self.assertEqual(len(list(self.outcomes.glob('*.observation.json'))),2)
        self.recover()

    def recover(self):
        retained=rehearsal.retained(self.root,self.original['sha256'],self.repository,
                                    operator=self.fixture.current['operator'])
        self.fixture.current['retained_custody']=retained
        before=self.fixture.observe();value=copy.deepcopy(self.original);value.pop('sha256')
        value.update(request_id='3'*32,issued_at=700,expires_at=1000,before=before)
        self.fixture.request=requests.seal(value,now=725);self.fixture.now=725
        self.effects.host.write_decision(710,990)
        creation_count=sum(method=='POST' for method,_,_ in self.effects.host.provider.writes)
        self.effects.host.act('remove-rehearsal-native')
        self.effects.host.act('restore-rehearsal-legacy')
        self.assertEqual(sum(method=='POST' for method,_,_ in self.effects.host.provider.writes),creation_count)
        self.assertEqual(self.fixture.observe()['isolated']['branch_sha'],before['isolated']['branch_sha'])
        rows=RequestStore(self.fixture.store,self.original,now=self.original['issued_at']).observations()
        self.assertEqual(rows[-1]['record']['state'],'unknown')

    def test_corrupt_authentication_claim_or_later_record_never_restores_custody(self):
        self.approve();result=self.adopt()
        path=self.outcomes/(result['reconciliation_sha256']+'.observation.json')
        original=path.read_bytes();path.write_bytes(original+b' ')
        with self.assertRaises(ValueError):rehearsal.retained(self.root,self.original['sha256'],self.repository,
                                                            operator=self.fixture.current['operator'])
        path.write_bytes(original)
        (self.outcomes/(self.request['sha256']+'.intent.json')).unlink()
        with self.assertRaises((ValueError,FileNotFoundError)):
            rehearsal.retained(self.root,self.original['sha256'],self.repository,
                              operator=self.fixture.current['operator'])

    def test_conflicting_genuinely_decided_record_roots_are_not_silently_selected(self):
        self.approve();result=self.adopt()
        record=json.loads((self.outcomes/(result['reconciliation_sha256']+'.observation.json')).read_bytes())
        with controller.host(self.root,self.repository) as (_,ledger,store):
            payload=copy.deepcopy(self.request);payload.pop('sha256')
            payload.update(request_id='4'*32,issued_at=230,expires_at=530)
            payload['before']['outcome_files']=custody.manifest(store,self.repository)
            conflicting=requests.seal(payload,now=245);self.approve(conflicting)
            self.assertTrue(store.claim(conflicting))
            record.update(request=conflicting,recorded_at=245,
                          decision=ledger.verify(conflicting,operator=self.fixture.current['operator'],now=245))
            custody.retain(store,record)
        with self.assertRaisesRegex(ValueError,'conflicting|ambiguous'):
            rehearsal.retained(self.root,self.original['sha256'],self.repository,
                              operator=self.fixture.current['operator'])


class FoundationReconciliationTests(unittest.TestCase):
    def test_new_decision_reconciles_then_another_new_decision_restores_retained_foundation(self):
        host=foundations.HistoricalCustodyTests();host.setUp();self.addCleanup(host.doCleanups)
        host.freeze();fixture=host.fixture;original=fixture.request
        (host.operator/'outcomes').mkdir(mode=0o700)
        (host.operator/'outcomes'/'1223469411').mkdir(mode=0o700)
        with patch.object(controller,'ROOT',host.candidate),patch.object(native_policy,'contract',return_value=declared()):
            write=fixture.broker.write
            def lost(*args,**kwargs):write(*args,**kwargs);raise TimeoutError('controlled creation ACK loss')
            with patch.object(fixture.broker,'write',side_effect=lost):
                with self.assertRaises(TimeoutError):fixture.apply('install-native-policy')
            request,_=controller.prepare(host.operator,original['sha256'],'bijux/bijux-iac',
                observe=fixture.observe,runner=lambda:original['runner'],standard=lambda:original['standard'],
                clock=lambda:210,lifetime=300)
            decision={**copy.deepcopy(host.record),'request_sha256':request['sha256'],
                      'recorded_at':220,'expires_at':500}
            path=host.operator/'decisions'/(request['sha256']+'.decision.json')
            path.write_text(json.dumps(decision));path.chmod(0o600)
            writes=len(fixture.broker.writes)
            controller.adopt(request,host.operator,broker=fixture.broker,observe=fixture.observe,
                runner=lambda:original['runner'],standard=lambda:original['standard'],clock=lambda:225)
            self.assertEqual(len(fixture.broker.writes),writes)
            retained=recovery_custody.observe(host.operator,original['sha256'],'bijux/bijux-iac',
                                               operator=fixture.current['operator'])
            self.assertEqual(retained['native_policy']['id'],900)
            fixture.current['retained_custody']=retained
            before=fixture.observe();payload=copy.deepcopy(original);payload.pop('sha256')
            payload.update(request_id='3'*32,issued_at=310,expires_at=610,before=before)
            fixture.request=requests.seal(payload,now=325);fixture.now=325
            record={**copy.deepcopy(host.record),'request_sha256':fixture.request['sha256'],
                    'recorded_at':315,'expires_at':600}
            path=host.operator/'decisions'/(fixture.request['sha256']+'.decision.json')
            path.write_text(json.dumps(record));path.chmod(0o600)
            observe=fixture.observe
            def current():
                fixture.current['retained_custody']=recovery_custody.observe(host.operator,
                    original['sha256'],'bijux/bijux-iac',operator=fixture.current['operator'])
                return observe()
            fixture.observe=current
            fixture.apply('remove-prospective-native-policy')
            def runtime(identifier):
                value=fixture.current['gitlab'][str(identifier)]
                return {'project':copy.deepcopy(value['project']),
                    'environments':copy.deepcopy(value.get('environments')),
                    'queue':None if 'execution' in value else
                        {'pipelines':copy.deepcopy(value['pipelines']),'schedules':copy.deepcopy(value['schedules'])}}
            fixture.apply('restore-ci-runtime',project_id=88949971,observe_runtime=runtime)
            for identifier in (88950131,88949971):fixture.apply('restore-gitlab-writers',project_id=identifier)
            fixture.apply('restore-admission')
            self.assertEqual(fixture.current['gitlab'],original['before']['gitlab'])
            self.assertEqual(next(row for row in fixture.current['github']['rulesets'] if row['id']==15864678)['rules'],
                next(row for row in original['before']['github']['rulesets'] if row['id']==15864678)['rules'])
            self.assertEqual(RequestStore(fixture.store,original,now=original['issued_at']).observations()[-1]['record']['state'],
                             'unknown')
