"""Inspection preserves real unknown journals and never clears their repository holds."""
import copy
import hashlib
import unittest
from unittest.mock import patch

from scripts.governance.transition import requests
from scripts.governance.transition.outcomes import inspection as dispositions
from scripts.governance.transition.custody import encoded
from scripts.governance.transition.execution import repository_lock
from scripts.governance.transition.journal import RequestStore
from tests.governance.transition import test_recovery_custody as fixtures


class UnresolvedInspectionTests(unittest.TestCase):
    def setUp(self):
        self.history=fixtures.HistoricalCustodyTests();self.history.setUp()
        self.addCleanup(self.history.doCleanups)
        self.fixture=self.history.fixture
        patcher=patch.object(dispositions,'ROOT',self.history.candidate)
        patcher.start();self.addCleanup(patcher.stop)
        self.marker=self.history.operator/'intents'/(
            hashlib.sha256(b'bijux/bijux-iac').hexdigest()+'.unresolved.json')

    def interrupt(self,operation='freeze-admission',**kwargs):
        original=self.fixture.broker.write
        def lost(*args,**values):
            original(*args,**values)
            raise OSError('controlled lost acknowledgement after actual fixture effect')
        with patch.object(self.fixture.broker,'write',side_effect=lost):
            with self.assertRaises(OSError):self.fixture.apply(operation,**kwargs)

    def inspect(self):
        return dispositions.inspect(self.history.operator,self.fixture.request['sha256'],
            'bijux/bijux-iac',operator=self.fixture.current['operator'])

    def bytes(self):
        return {str(path.relative_to(self.history.operator)):path.read_bytes()
                for path in self.history.operator.rglob('*') if path.is_file()}

    def test_real_lost_acknowledgement_is_inspected_without_success_or_hold_removal(self):
        self.interrupt();before=self.bytes();writes=len(self.fixture.broker.writes)
        value=self.inspect()
        self.assertEqual(value['status'],'unresolved');self.assertFalse(value['retry_allowed'])
        self.assertFalse(value['application_ready'])
        self.assertEqual(value['operation']['operation'],'freeze-admission')
        self.assertEqual([row['record']['state'] for row in value['observations']],['intent','unknown'])
        self.assertEqual(value['completed_prefix'],[])
        self.assertEqual(value['sha256'],requests.digest({k:v for k,v in value.items() if k!='sha256'}))
        self.assertEqual(self.bytes(),before)
        with self.assertRaises(ValueError):self.fixture.apply('freeze-admission')
        self.assertEqual(len(self.fixture.broker.writes),writes)
        with self.assertRaises(ValueError):
            RequestStore(self.fixture.store,self.fixture.request,now=150).completed()

    def test_prior_completed_effect_stays_distinct_from_the_terminal_unknown(self):
        self.fixture.apply('freeze-admission')
        self.interrupt('freeze-gitlab-writers',project_id=88949971)
        value=self.inspect()
        self.assertEqual([row['descriptor']['operation'] for row in value['completed_prefix']],
                         ['freeze-admission'])
        self.assertEqual(value['operation']['operation'],'freeze')
        self.assertEqual(value['operation']['provider'],'gitlab')
        self.assertEqual(value['operation']['project_id'],88949971)
        self.assertEqual(value['prior_decision']['reviewer']['identity'],'fixture-user')
        with self.assertRaises(ValueError):requests.validate(value['request'],now=200)
        self.assertEqual(self.inspect(),value)

    def test_missing_claim_changed_marker_or_historical_decision_cannot_be_adopted(self):
        self.interrupt()
        claim=next((self.history.operator/'intents').glob('*.intent.json'))
        original=claim.read_bytes();claim.unlink()
        with self.assertRaises(FileNotFoundError):self.inspect()
        claim.write_bytes(original);claim.chmod(0o600)
        original=self.marker.read_bytes();self.marker.write_bytes(encoded({'state':'unresolved'}))
        with self.assertRaises(ValueError):self.inspect()
        self.marker.write_bytes(original)
        self.history.decision_path.write_text('{}')
        with self.assertRaises(ValueError):self.inspect()
        self.assertEqual(self.marker.read_bytes(),original)

    def test_live_repository_lock_blocks_competing_inspection(self):
        self.interrupt()
        with repository_lock(self.fixture.store,'bijux/bijux-iac'):
            with self.assertRaisesRegex(ValueError,'Another operator'):self.inspect()

    def test_shared_inspection_cannot_borrow_a_missing_or_mismatched_process_lock(self):
        self.interrupt();sha=self.fixture.request['sha256']
        def capture(key):
            return dispositions.capture(self.fixture.store,self.host_ledger,sha,'bijux/bijux-iac',
                operator=self.fixture.current['operator'],key=key)
        self.host_ledger=self.history.ledger
        key=hashlib.sha256(b'bijux/bijux-iac').hexdigest()
        with self.assertRaisesRegex(ValueError,'process-held'):capture(key)
        with repository_lock(self.fixture.store,'bijux/bijux-iac'):
            with self.assertRaisesRegex(ValueError,'process-held'):capture('0'*64)
            self.assertEqual(capture(key)['status'],'unresolved')

    def test_a_fictional_success_after_unknown_is_not_reconciled(self):
        self.interrupt()
        journal=RequestStore(self.fixture.store,self.fixture.request,now=150)
        rows=journal.observations();last=copy.deepcopy(rows[-1]);last['sequence']+=1
        last['record']={'state':'observed','sha256':last['operation_sha256'],'after':{}}
        self.fixture.store.retain(last)
        with self.assertRaises(ValueError):self.inspect()
        self.assertTrue(self.marker.exists())

    def test_abrupt_exit_before_unknown_still_reports_no_observed_effect(self):
        self.interrupt();journal=RequestStore(self.fixture.store,self.fixture.request,now=150)
        row=journal.observations()[-1]
        path=self.history.operator/'intents'/(hashlib.sha256(encoded(row)).hexdigest()+'.observation.json')
        path.unlink()
        value=self.inspect()
        self.assertEqual([row['record']['state'] for row in value['observations']],['intent'])
        self.assertFalse(value['retry_allowed']);self.assertTrue(self.marker.exists())
