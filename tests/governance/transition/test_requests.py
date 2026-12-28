"""Bind exact review scope and recovery to source, time and immutable bytes."""
import copy
import unittest
from scripts.governance.transition import requests


def payload():
    return {'schema':1,'request_id':'1'*32,
            'repository':{'name':'bijux/bijux-iac','id':1223469411,'owner_id':222414480,
                          'ref':'refs/heads/main'},'scope':'foundation-qualification',
            'runner':{'repository':'bijux/bijux-iac','revision':'a'*40,'tree':'b'*40},
            'standard':{'repository':'bijux/bijux-std','revision':'c'*40},
            'sources':{'bijux/bijux-iac':dict(github='a'*40,canonical='a'*40,personal='a'*40),
                       'bijux/bijux-std':dict(github='c'*40,canonical='c'*40,personal='c'*40)},
            'issued_at':100,'expires_at':200,'before':{'observed':'fixture'},
            'allowed_operations':['freeze-admission','restore-admission'],
            'recovery':copy.deepcopy(requests.RECOVERY)}


class ReviewRequestTests(unittest.TestCase):
    def test_identical_reviewed_payload_has_one_digest_and_no_approval(self):
        value=requests.seal(payload(),now=150)
        self.assertEqual(requests.seal(payload(),now=150),value)
        self.assertNotIn('approved',value)
        self.assertEqual(requests.validate(value,now=199),value)

    def test_mutated_before_or_scope_cannot_reuse_digest(self):
        for key,changed in [('before',{'changed':True}),('scope','foundation-transition')]:
            value=requests.seal(payload(),now=150);value[key]=changed
            with self.subTest(key=key),self.assertRaises(ValueError):requests.validate(value,now=150)

    def test_self_approval_and_unowned_fields_are_rejected_even_when_rehashed(self):
        for key in ('approved','operator_review','apply_authorized'):
            value=payload();value[key]=True
            with self.subTest(key=key),self.assertRaises(ValueError):requests.seal(value,now=150)

    def test_expiry_and_future_requests_cannot_authorize_operation(self):
        for issued,expiry,now in [(100,200,200),(160,200,150),(100,86501,150),(True,200,150)]:
            value=payload();value.update(issued_at=issued,expires_at=expiry)
            with self.subTest(issued=issued,expiry=expiry),self.assertRaises(ValueError):
                requests.seal(value,now=now)

    def test_unrelated_target_wrong_ids_or_unbounded_ref_refuse(self):
        for key,changed in [('name','bijux/bijux-core'),('id',True),('owner_id',1),('ref','refs/heads/*')]:
            value=payload();value['repository'][key]=changed
            with self.subTest(key=key),self.assertRaises(ValueError):requests.seal(value,now=150)

    def test_qualification_target_keeps_accepted_main_out_of_scope(self):
        value=payload();value.update(scope='isolated-rehearsal')
        value['repository']={'name':'bijux/bijux-iac-qualification','id':1513781654,
                             'owner_id':222414480,'ref':'refs/heads/authority-rehearsal'}
        value['allowed_operations']=['install-rehearsal-history']
        requests.seal(value,now=150)
        value['repository']['ref']='refs/heads/main'
        with self.assertRaises(ValueError):requests.seal(value,now=150)

    def test_read_only_foundation_scope_cannot_remove_last_freeze(self):
        for scope in ('foundation-qualification','foundation-transition'):
            value=payload();value['scope']=scope;value['allowed_operations'].append('retire-legacy-admission')
            with self.subTest(scope=scope),self.assertRaises(ValueError):requests.seal(value,now=150)

    def test_source_declares_only_executable_operations_in_their_exact_namespace(self):
        from scripts.governance.transition.operator import SUPPORTED
        self.assertEqual(requests.OPERATIONS,SUPPORTED)
        for operation in requests.ISOLATED_OPERATIONS:
            value=payload();value['allowed_operations']=[operation]
            with self.subTest(operation=operation),self.assertRaises(ValueError):requests.seal(value,now=150)

    def test_fresh_observer_source_change_refuses_without_request_promotion(self):
        value=requests.seal(payload(),now=150)
        requests.require_current(value,runner=value['runner'],sources=value['sources'],
                                 standard=value['standard'],now=150)
        changed=copy.deepcopy(value['sources']);changed['bijux/bijux-std']['github']='d'*40
        with self.assertRaises(ValueError):
            requests.require_current(value,runner=value['runner'],sources=changed,
                                     standard=value['standard'],now=150)
