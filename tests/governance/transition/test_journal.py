"""Retain request-bound intent identity and explicit observation order across restart."""
import copy
import json
import os
from pathlib import Path
import tempfile
import unittest
from scripts.governance.transition.custody import IntentStore
from scripts.governance.transition.journal import RequestStore
from scripts.governance.transition import requests
from scripts.inventory.repositories import ROOT
from tests.governance.transition.test_requests import payload
from tests.governance.transition import test_admission as fixtures


class RequestJournalTests(unittest.TestCase):
    def setUp(self):
        parent=ROOT/'artifacts/transition-journal';parent.mkdir(parents=True,exist_ok=True)
        self.directory=tempfile.TemporaryDirectory(dir=parent);self.addCleanup(self.directory.cleanup)
        self.store=IntentStore(self.directory.name);self.addCleanup(self.store.close)
        value=payload();value['repository']={'name':'bijux/bijux-std','id':1212849789,
            'owner_id':222414480,'ref':'refs/heads/main'}
        self.request=requests.seal(value,now=150)
        self.journal=RequestStore(self.store,self.request,now=150)
        fixture=fixtures.AdmissionTransportTests();fixture.setUp();self.proposal=fixture.proposal()

    def intent(self):
        self.assertTrue(self.journal.claim(self.proposal))
        self.journal.retain({'state':'intent','descriptor':self.proposal})

    def test_same_effect_under_distinct_actual_requests_has_distinct_claim(self):
        self.assertTrue(self.journal.claim(self.proposal))
        self.assertFalse(self.journal.claim(self.proposal))
        changed=copy.deepcopy(self.request);changed.pop('sha256');changed['request_id']='2'*32
        other=RequestStore(self.store,requests.seal(changed,now=150),now=150)
        self.assertTrue(other.claim(self.proposal))
        self.assertEqual(len(list(Path(self.directory.name).glob('*.intent.json'))),2)

    def test_outcome_requires_real_prior_claim_and_retained_intent(self):
        with self.assertRaises(FileNotFoundError):self.journal.retain({'state':'intent','descriptor':self.proposal})
        with self.assertRaises(ValueError):self.journal.retain({'state':'observed','sha256':self.proposal['sha256'],'after':{}})
        self.assertEqual(self.journal.observations(),[])

    def test_verified_outcome_survives_restart_with_explicit_order(self):
        self.intent();after=copy.deepcopy(self.proposal['after'])
        self.journal.retain({'state':'observed','sha256':self.proposal['sha256'],'after':after})
        self.store.close();self.store=IntentStore(self.directory.name);self.addCleanup(self.store.close)
        journal=RequestStore(self.store,self.request,now=150)
        self.assertEqual([row['sequence'] for row in journal.observations()],[1,2])
        self.assertEqual(journal.completed(),[{'descriptor':self.proposal,'after':after}])

    def test_incomplete_or_uncertain_operation_cannot_become_completed(self):
        self.intent()
        with self.assertRaises(ValueError):self.journal.completed()
        self.journal.retain({'state':'unknown','sha256':self.proposal['sha256'],'retry_allowed':False})
        with self.assertRaises(ValueError):self.journal.completed()
        with self.assertRaises(ValueError):self.journal.retain({'state':'observed','sha256':self.proposal['sha256'],'after':{}})

    def test_changed_file_or_missing_order_refuses_instead_of_reconstructing(self):
        self.intent();path=next(Path(self.directory.name).glob('*.observation.json'))
        original=path.read_bytes();path.write_bytes(original+b' ')
        with self.assertRaises(ValueError):self.journal.observations()
        path.write_bytes(original);row=json.loads(original);row['sequence']=2
        path.unlink();self.store.retain(row)
        with self.assertRaises(ValueError):self.journal.observations()

    def test_other_repository_and_changed_descriptor_refuse_before_claim(self):
        changed=copy.deepcopy(self.proposal);changed['repository']='bijux/bijux-iac'
        changed.pop('sha256');changed['sha256']=requests.digest(changed)
        with self.assertRaises(ValueError):self.journal.claim(changed)
        changed=copy.deepcopy(self.proposal);changed['body']={}
        with self.assertRaises(ValueError):self.journal.claim(changed)

    def test_completed_history_requires_its_surviving_private_prior_claim(self):
        self.intent();self.journal.retain({'state':'observed','sha256':self.proposal['sha256'],
                                         'after':self.proposal['after']})
        next(Path(self.directory.name).glob('*.intent.json')).unlink()
        with self.assertRaises(FileNotFoundError):self.journal.completed()
