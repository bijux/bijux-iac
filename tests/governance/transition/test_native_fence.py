"""Preserve a GitHub-only commit and native ruleset identity under recovery freeze."""
import copy
import unittest
from scripts.governance.transition.github import native_fence
from tests.governance.transition import test_native_policy as fixtures


class NativeFreezeTests(unittest.TestCase):
    def setUp(self):
        fixture=fixtures.ProspectivePolicyTests();fixture.setUp();self.addCleanup(fixture.doCleanups)
        self.native=fixture.apply();self.history=fixture.history;self.legacy_id=fixture.frozen['id']
        self.rows=[copy.deepcopy(self.native),copy.deepcopy(self.history)]
        self.source='f'*40;self.writes=[];self.records=[];self.claims=set()
    def proposal(self):return native_fence.plan('bijux/bijux-iac',1223469411,self.source,
        self.native,self.history,self.rows,retained_native_id=self.native['id'],retired_legacy_id=self.legacy_id)
    def read(self,path):
        if path.endswith('/git/ref/heads/main'):return {'object':{'sha':self.source}}
        return copy.deepcopy(next(row for row in self.rows if str(row['id'])==path.split('/')[-1]))
    def put(self,path,body):
        self.writes.append((path,copy.deepcopy(body)))
        next(row for row in self.rows if str(row['id'])==path.split('/')[-1]).update(body,updated_at='freeze-time')
    def claim(self,proposal):
        if proposal['sha256'] in self.claims:return False
        self.claims.add(proposal['sha256']);return True
    def apply(self,*,admit=lambda value:True,put=None):
        return native_fence.execute(self.proposal(),read=self.read,put=put or self.put,
            observe_current=lambda repository:copy.deepcopy(self.rows),admit=admit,
            claim=self.claim,retain=self.records.append)

    def test_native_freeze_preserves_new_history_and_native_id_without_legacy_recreation(self):
        original=copy.deepcopy(self.native);frozen=self.apply()
        self.assertEqual(self.source,'f'*40)
        self.assertEqual(frozen['id'],original['id']);self.assertEqual(frozen['rules'],[{'type':'update'}])
        self.assertEqual(frozen['bypass_actors'],[])
        self.assertEqual(next(row for row in self.rows if row['id']==self.history['id']),self.history)
        self.assertNotIn(self.legacy_id,[row['id'] for row in self.rows])
        self.assertEqual(self.records[0]['descriptor']['before'],original)

    def test_legacy_presence_or_native_alias_refuses(self):
        self.rows.append({**copy.deepcopy(self.native),'id':self.legacy_id})
        with self.assertRaises(ValueError):self.proposal()
        self.rows.pop()
        with self.assertRaises(ValueError):native_fence.plan('bijux/bijux-iac',1223469411,self.source,
            self.native,self.history,self.rows,retained_native_id=self.history['id'],retired_legacy_id=self.legacy_id)
        self.assertEqual(self.writes,[])

    def test_late_github_head_change_refuses_before_write(self):
        def changed(value):self.source='a'*40;return True
        with self.assertRaises(ValueError):self.apply(admit=changed)
        self.assertEqual(self.writes,[])

    def test_late_independent_history_change_refuses_before_write(self):
        def changed(value):
            next(row for row in self.rows if row['id']==self.history['id'])['bypass_actors']=[{'actor_id':1}]
            return True
        with self.assertRaises(ValueError):self.apply(admit=changed)
        self.assertEqual(self.writes,[])

    def test_missing_current_user_admission_cannot_claim_or_request(self):
        with self.assertRaises(ValueError):self.apply(admit=lambda value:False)
        self.assertEqual(self.claims,set());self.assertEqual(self.writes,[])

    def test_lost_ack_retains_unknown_without_replaying(self):
        def lost(*unused):raise TimeoutError('unknown')
        with self.assertRaises(TimeoutError):self.apply(put=lost)
        with self.assertRaises(ValueError):self.apply()
        self.assertEqual(self.records[-1]['state'],'unknown');self.assertEqual(self.writes,[])
