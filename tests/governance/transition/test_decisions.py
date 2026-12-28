"""Represent external operator custody without claiming actual user approval."""
import copy
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from scripts.governance.transition import decisions,requests
from scripts.inventory.repositories import ROOT
from tests.governance.transition.test_requests import payload


class ExternalDecisionTests(unittest.TestCase):
    def setUp(self):
        parent=ROOT/'artifacts/transition-decisions';parent.mkdir(parents=True,exist_ok=True)
        self.directory=tempfile.TemporaryDirectory(dir=parent);self.addCleanup(self.directory.cleanup)
        self.root=Path(self.directory.name);self.candidate=self.root/'candidate';self.candidate.mkdir()
        self.operator=self.root/'operator';self.operator.mkdir(mode=0o700)
        self.root_patch=patch.object(decisions,'ROOT',self.candidate);self.root_patch.start()
        self.addCleanup(self.root_patch.stop)
        self.request=requests.seal(payload(),now=150)
        self.actors={'github':{'id':222414480,'login':'bijux'},'gitlab':{'id':29627979,'login':'bijux'}}
        self.record={'schema':1,'request_sha256':self.request['sha256'],
            'runner_revision':self.request['runner']['revision'],'repository_id':1223469411,
            'decision':'approve-protected-request','reviewer':{'kind':'authenticated-user','identity':'fixture-user'},
            'operator':self.actors,'provenance':{'surface':'authenticated-user-conversation','reference':'fixture-reference'},
            'recorded_at':120,'expires_at':190}

    def retain_fixture(self,record=None):
        path=self.operator/(self.request['sha256']+'.decision.json')
        path.write_text(json.dumps(record or self.record));path.chmod(0o600);return path

    def test_missing_external_record_cannot_be_replaced_by_request_approval(self):
        with decisions.DecisionLedger(self.operator) as ledger,self.assertRaises(ValueError):
            ledger.verify(self.request,operator=self.actors,now=150)
        request=copy.deepcopy(self.request);request['approved']=True
        with self.assertRaises(ValueError):requests.validate(request,now=150)

    def test_fixture_binds_user_provenance_operator_source_and_scope(self):
        self.retain_fixture()
        with decisions.DecisionLedger(self.operator) as ledger:
            value=ledger.verify(self.request,operator=self.actors,now=150)
        self.assertEqual(value['request_sha256'],self.request['sha256'])
        self.assertEqual(value['reviewer']['kind'],'authenticated-user')
        self.assertEqual(value['operator'],self.actors)

    def test_candidate_checkout_cannot_supply_its_own_decision_directory(self):
        directory=self.candidate/'decisions';directory.mkdir(mode=0o700)
        with self.assertRaises(ValueError):decisions.DecisionLedger(directory)

    def test_agent_comment_or_source_review_is_not_a_user_decision(self):
        for surface in ('agent-comment','github-self-signoff','source-review'):
            record=copy.deepcopy(self.record);record['provenance']['surface']=surface;self.retain_fixture(record)
            with self.subTest(surface=surface),decisions.DecisionLedger(self.operator) as ledger,self.assertRaises(ValueError):
                ledger.verify(self.request,operator=self.actors,now=150)

    def test_changed_source_repository_operator_or_expiry_refuses(self):
        for field,changed in [('runner_revision','d'*40),('repository_id',1),('request_sha256','f'*64),
                              ('recorded_at',160),('expires_at',201),('expires_at',150)]:
            record=copy.deepcopy(self.record);record[field]=changed;self.retain_fixture(record)
            with self.subTest(field=field),decisions.DecisionLedger(self.operator) as ledger,self.assertRaises(ValueError):
                ledger.verify(self.request,operator=self.actors,now=150)
        self.retain_fixture()
        with decisions.DecisionLedger(self.operator) as ledger,self.assertRaises(ValueError):
            ledger.verify(self.request,operator={'github':{'id':1}},now=150)

    def test_symlink_hardlink_or_public_record_cannot_enter_private_ledger(self):
        path=self.retain_fixture();path.chmod(0o644)
        with decisions.DecisionLedger(self.operator) as ledger,self.assertRaises(ValueError):
            ledger.verify(self.request,operator=self.actors,now=150)
        path.chmod(0o600);alias=self.root/'alias';os.link(path,alias)
        with decisions.DecisionLedger(self.operator) as ledger,self.assertRaises(ValueError):
            ledger.verify(self.request,operator=self.actors,now=150)
        alias.unlink();path.unlink();path.symlink_to(self.root/'missing')
        with decisions.DecisionLedger(self.operator) as ledger,self.assertRaises(ValueError):
            ledger.verify(self.request,operator=self.actors,now=150)
