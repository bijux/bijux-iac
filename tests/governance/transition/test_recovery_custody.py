"""Recover historical observations while refusing renewed or manufactured consent."""
import copy
import hashlib
import json
from pathlib import Path
import unittest
from unittest.mock import patch
from scripts.governance.transition import decisions,recovery_custody,requests
from scripts.governance.transition.custody import IntentStore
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
        self.assertEqual(value['environments']['88949971']['environments'],original)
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
        key=hashlib.sha256(b'bijux/bijux-iac').hexdigest()+'.unresolved.json'
        path=self.operator/'intents'/key;path.write_text('{}');path.chmod(0o600)
        with self.assertRaises(ValueError):self.observe()

    def test_no_observed_runtime_fence_cannot_invent_hidden_environment_custody(self):
        self.freeze(runtime=False)
        with self.assertRaises(ValueError):self.observe()
