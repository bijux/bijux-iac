"""Recover historical observations while refusing renewed or manufactured consent."""
import copy
import hashlib
import json
from pathlib import Path
import unittest
from unittest.mock import patch
from scripts.governance.transition import decisions,recovery_custody,requests
from scripts.governance.transition.custody import IntentStore
from scripts.governance.transition.journal import RequestStore
from scripts.governance.transition.github.admission import plan
from scripts.governance.transition.execution import repository_lock
from tests.governance.transition import test_controller as fixtures


class HistoricalCustodyTests(unittest.TestCase):
    def setUp(self):
        self.fixture=fixtures.AdmittedControllerTests();self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        root=Path(self.fixture.directory.name)
        self.candidate=root/'candidate';self.candidate.mkdir()
        self.operator=root/'operator';self.operator.mkdir(mode=0o700)
        (self.operator/'intents').mkdir(mode=0o700);(self.operator/'decisions').mkdir(mode=0o700)
        for module in (decisions,recovery_custody):
            patched=patch.object(module,'ROOT',self.candidate);patched.start();self.addCleanup(patched.stop)
        self.fixture.store.close();self.fixture.store=IntentStore(self.operator/'intents')
        self.addCleanup(self.fixture.store.close)
        self.ledger=decisions.DecisionLedger(self.operator/'decisions');self.addCleanup(self.ledger.close)
        self.fixture.ledger=self.ledger;request=self.fixture.request
        self.record={'schema':1,'request_sha256':request['sha256'],
            'runner_revision':request['runner']['revision'],'repository_id':1223469411,
            'decision':'approve-protected-request','reviewer':{'kind':'authenticated-user','identity':'fixture-user'},
            'operator':self.fixture.current['operator'],
            'provenance':{'surface':'authenticated-user-conversation','reference':'fixture-decision'},
            'recorded_at':120,'expires_at':190}
        self.decision_path=self.operator/'decisions'/(request['sha256']+'.decision.json')
        self.decision_path.write_text(json.dumps(self.record));self.decision_path.chmod(0o600)

    def freeze(self,*,runtime=True):
        fixture=self.fixture;fixture.apply('freeze-admission')
        for identifier in (88949971,88950131):fixture.apply('freeze-gitlab-writers',project_id=identifier)
        def observe_runtime(identifier):
            value=fixture.current['gitlab'][str(identifier)]
            return {'project':copy.deepcopy(value['project']),
                'environments':copy.deepcopy(value.get('environments')),
                'queue':None if 'execution' in value else
                    {'pipelines':copy.deepcopy(value['pipelines']),'schedules':copy.deepcopy(value['schedules'])}}
        if runtime:fixture.apply('fence-ci-runtime',project_id=88949971,observe_runtime=observe_runtime)

    def observe(self,repository='bijux/bijux-iac'):
        return recovery_custody.observe(self.operator,self.fixture.request['sha256'],repository,
                                        operator=self.fixture.current['operator'])

    def test_historical_request_recovers_original_rows_without_renewing_expired_consent(self):
        self.freeze();value=self.observe()
        self.assertFalse(value['application_ready']);self.assertFalse(value['writer_grants'])
        original=self.fixture.request['before']['gitlab']['88949971']['environments']
        self.assertEqual(value['runtime_custody']['88949971']['retained_environments']['environments'],original)
        self.assertEqual({row['type'] for row in value['retained_admission']['rules']},
                         {'pull_request','required_status_checks','update'})
        self.assertEqual(value['prior_decision']['reviewer']['identity'],'fixture-user')
        with self.assertRaises(ValueError):requests.validate(self.fixture.request,now=200)
        self.assertEqual(value['sha256'],requests.digest({key:item for key,item in value.items() if key!='sha256'}))

    def test_missing_claim_or_changed_external_decision_blocks_recovery(self):
        self.freeze();claim=next((self.operator/'intents').glob('*.intent.json'))
        before=claim.read_bytes();claim.unlink()
        with self.assertRaises(FileNotFoundError):self.observe()
        claim.write_bytes(before);claim.chmod(0o600)
        changed=copy.deepcopy(self.record);changed['reviewer']['identity']='another-fixture-user'
        self.decision_path.write_text(json.dumps(changed))
        with self.assertRaises(ValueError):self.observe()

    def test_unresolved_outcome_and_foreign_repository_cannot_borrow_old_success(self):
        self.freeze()
        with self.assertRaises(ValueError):self.observe('bijux/bijux-std')
        current=self.fixture.current
        admission=next(row for row in current['github']['rulesets'] if row['id']==15864678)
        history=next(row for row in current['github']['rulesets'] if row['id']==27309246)
        original=self.fixture.request['before']['github']['rulesets'][0]
        descriptor=plan('bijux/bijux-iac',1223469411,admission,history,restore=original)
        journal=RequestStore(self.fixture.store,self.fixture.request,now=150)
        self.assertTrue(journal.claim(descriptor));journal.retain({'state':'intent','descriptor':descriptor})
        journal.retain({'state':'unknown','sha256':descriptor['sha256'],'retry_allowed':False})
        with self.assertRaises(ValueError):self.observe()

    def test_no_observed_runtime_fence_cannot_invent_hidden_environment_custody(self):
        self.freeze(runtime=False)
        with self.assertRaises(ValueError):self.observe()

    def test_prior_unowned_repository_hold_cannot_borrow_completed_historical_facts(self):
        self.freeze()
        key=hashlib.sha256(b'bijux/bijux-iac').hexdigest()+'.unresolved.json'
        path=self.operator/'intents'/key;path.write_text('{}');path.chmod(0o600)
        with self.assertRaisesRegex(ValueError,'unowned unresolved'):self.observe()
        with repository_lock(self.fixture.store,'bijux/bijux-iac'),self.assertRaisesRegex(ValueError,'unowned unresolved'):
            self.observe()

    def renew_request(self,*,github_advanced=False):
        fixture=self.fixture;original_digest=fixture.request['sha256']
        historical=self.observe()
        if github_advanced:fixture.current['sources']['bijux/bijux-iac']['github']='f'*40
        fixture.current['retained_custody']=historical
        value=copy.deepcopy(fixture.request);value.pop('sha256')
        value.update(request_id='2'*32,issued_at=210,expires_at=310,
                     before=copy.deepcopy(fixture.current),sources=copy.deepcopy(fixture.current['sources']))
        if github_advanced:value['runner']['revision']='f'*40
        fixture.request=requests.seal(value,now=225);fixture.now=225
        record={**copy.deepcopy(self.record),'request_sha256':fixture.request['sha256'],
                'runner_revision':fixture.request['runner']['revision'],'recorded_at':215,'expires_at':300}
        path=self.operator/'decisions'/(fixture.request['sha256']+'.decision.json')
        path.write_text(json.dumps(record));path.chmod(0o600)
        original_observer=fixture.observe
        def observer():
            fixture.current['retained_custody']=recovery_custody.observe(self.operator,original_digest,
                'bijux/bijux-iac',operator=fixture.current['operator'])
            return original_observer()
        fixture.observe=observer

    def test_new_current_consent_can_recover_from_observed_expired_historical_request(self):
        self.freeze();self.renew_request();fixture=self.fixture
        def observe_runtime(identifier):
            value=fixture.current['gitlab'][str(identifier)]
            return {'project':copy.deepcopy(value['project']),
                'environments':copy.deepcopy(value.get('environments')),
                'queue':None if 'execution' in value else
                    {'pipelines':copy.deepcopy(value['pipelines']),'schedules':copy.deepcopy(value['schedules'])}}
        fixture.apply('restore-ci-runtime',project_id=88949971,observe_runtime=observe_runtime)
        for identifier in (88950131,88949971):fixture.apply('restore-gitlab-writers',project_id=identifier)
        fixture.apply('restore-admission')
        self.assertEqual(fixture.current['gitlab'],fixture.current['retained_custody']['retained_gitlab'])
        self.assertFalse(fixture.current['github']['actions']['enabled'])

    def test_new_consent_cannot_restore_legacy_writer_over_a_github_only_commit(self):
        self.freeze();self.renew_request(github_advanced=True)
        before=len(self.fixture.broker.writes)
        with self.assertRaisesRegex(ValueError,'GitHub history advanced'):
            self.fixture.apply('restore-gitlab-writers',project_id=88950131)
        self.assertEqual(len(self.fixture.broker.writes),before)

    def test_current_owned_hold_does_not_authorize_later_unknown_recovery(self):
        self.freeze();original_digest=self.fixture.request['sha256'];self.renew_request()
        before=len(self.fixture.broker.writes)
        def changed():self.fixture.current['sources']['bijux/bijux-iac']['github']='f'*40
        self.fixture.broker.before_guard=changed
        with self.assertRaises(ValueError):self.fixture.apply('restore-gitlab-writers',project_id=88950131)
        self.assertEqual(len(self.fixture.broker.writes),before)
        with self.assertRaisesRegex(ValueError,'unowned unresolved'):
            recovery_custody.observe(self.operator,original_digest,'bijux/bijux-iac',
                                      operator=self.fixture.current['operator'])
