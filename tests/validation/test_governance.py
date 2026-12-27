"""Final governance requires every successful duty and its original evidence."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from scripts.validation.github import governance
from scripts.validation.github.contracts import DUTIES,GOVERNANCE,SIGNER
from tests.validation import test_collector
from tests.validation.fixtures import modules


class GovernanceTests(unittest.TestCase):
    def setUp(self):
        self.fixture=test_collector.CollectorTests();self.fixture.setUp();self.frame=copy.deepcopy(self.fixture.frame)
        self.frame['jobs']['jobs']=[row for row in self.frame['jobs']['jobs'] if row['name']!=SIGNER]
        self.frame['jobs']['total_count']=6
        for row in self.frame['jobs']['jobs']:
            if row['name']==GOVERNANCE:row.update(status='in_progress',conclusion=None,completed_at=None)
        for row in self.frame['checks']['check_runs']:
            if row['name']==GOVERNANCE:row.update(status='in_progress',conclusion=None)
        self.environment={**self.fixture.environment,'GITHUB_JOB':'governance',
            'BIJUX_VALIDATION_NEEDS':json.dumps({key:{'result':'success'} for key in DUTIES})}
        self.directory=tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[2]/'artifacts/native-infrastructure/collector-tests')
        self.addCleanup(self.directory.cleanup)

    def run_report(self):
        def observe(*args,**kwargs):return self.fixture.native(GOVERNANCE),copy.deepcopy(self.frame)
        self.fixture.api.current=self.frame
        with patch('scripts.validation.github.evidence.source_inputs.observe',return_value=self.fixture.inputs):
            return governance.run(self.environment,root=Path(self.directory.name),modules=modules(),
                api=self.fixture.api,observe=observe,config=self.fixture.config)

    def test_complete_duties_emit_only_unsigned_pending_governance(self):
        value=self.run_report()
        self.assertEqual(value,self.fixture.governance)

    def test_each_failed_cancelled_or_skipped_prerequisite_refuses(self):
        for duty in DUTIES:
            for result in ['failure','cancelled','skipped','pending']:
                with self.subTest(duty=duty,result=result):
                    self.environment['BIJUX_VALIDATION_NEEDS']=json.dumps({key:{'result':result if key==duty else 'success'} for key in DUTIES})
                    with self.assertRaises(ValueError):self.run_report()
                    value=json.loads((Path(self.directory.name)/'artifacts/validation/governance/governance.json').read_text())
                    self.assertEqual(value['validation'],'failed')

    def test_forged_success_needs_cannot_hide_failed_native_duty(self):
        self.frame['jobs']['jobs'][0]['conclusion']='failure'
        with self.assertRaises(ValueError):self.run_report()

    def test_missing_original_receipt_refuses(self):
        self.fixture.inventory.pop(0)
        with self.assertRaises(ValueError):self.run_report()

    def test_future_signer_may_be_absent_but_running_signer_refuses(self):
        signer=copy.deepcopy(next(row for row in self.fixture.frame['jobs']['jobs'] if row['name']==SIGNER))
        self.frame['jobs']['jobs'].append(signer)
        with self.assertRaises(ValueError):self.run_report()

    def test_queued_future_signer_does_not_replace_any_prerequisite(self):
        signer=copy.deepcopy(next(row for row in self.fixture.frame['jobs']['jobs'] if row['name']==SIGNER))
        signer.update(status='queued',started_at=None);self.frame['jobs']['jobs'].append(signer)
        self.assertEqual(self.run_report(),self.fixture.governance)
