"""Quarantine all retained execution identities without enabling a replacement."""
import copy
import unittest
from scripts.governance.transition.github import workflows


class WorkflowQuarantineTests(unittest.TestCase):
    def setUp(self):
        self.repository='bijux/bijux-iac';self.revision='a'*40
        self.rows=[{'id':7,'path':'.github/workflows/publish.yml','state':'active','name':'Publication',
                    'created_at':'retained','updated_at':'before','retained_extension':{'enabled':True}},
                   {'id':8,'path':'.github/workflows/legacy.governance.yaml','state':'active','name':'Governance'}]
        self.enabled=False;self.writes=[];self.records=[];self.claims=set()

    def plan(self):return workflows.plan(self.repository,1223469411,self.revision,self.rows,7)
    def observe(self,repository):
        self.assertEqual(repository,self.repository);return copy.deepcopy(self.rows)
    def read(self,path):
        if path.endswith('/actions/permissions'):return {'enabled':self.enabled}
        if path.endswith('/git/ref/heads/main'):return {'object':{'sha':self.revision}}
        return copy.deepcopy(next(row for row in self.rows if str(row['id'])==path.split('/')[-1]))
    def write(self,method,path,body):
        self.assertEqual((method,body),('PUT',{}));self.assertTrue(path.endswith('/7/disable'))
        self.writes.append(path);self.rows[0].update(state='disabled_manually',updated_at='server-time')
    def claim(self,proposal):
        if proposal['sha256'] in self.claims:return False
        self.claims.add(proposal['sha256']);return True
    def apply(self,proposal=None,*,admit=lambda value:True,write=None):
        return workflows.execute(proposal or self.plan(),read=self.read,write=write or self.write,
            observe_current=self.observe,admit=admit,claim=self.claim,retain=self.records.append)

    def test_quarantine_preserves_workflow_ids_paths_and_other_catalogue_members(self):
        original=copy.deepcopy(self.rows)
        result=self.apply()
        self.assertEqual(result['state'],'disabled_manually')
        self.assertEqual(result['retained_extension'],original[0]['retained_extension'])
        self.assertEqual(self.rows[1],original[1]);self.assertEqual(result['id'],7)
        self.assertFalse(self.enabled)

    def test_global_execution_enabled_or_source_drift_refuses(self):
        proposal=self.plan();self.enabled=True
        with self.assertRaises(ValueError):self.apply(proposal)
        self.enabled=False;self.revision='b'*40
        with self.assertRaises(ValueError):self.apply(proposal)
        self.assertEqual(self.writes,[])

    def test_new_unknown_workflow_after_review_refuses_without_disable(self):
        def changed(value):
            self.rows.append({'id':9,'path':'.github/workflows/other.yml','state':'active'});return True
        with self.assertRaises(ValueError):self.apply(admit=changed)
        self.assertEqual(self.writes,[]);self.assertEqual(self.claims,set())

    def test_missing_operator_or_duplicate_paths_and_wrong_target_refuse(self):
        with self.assertRaises(ValueError):self.apply(admit=lambda value:False)
        for rows in (self.rows+[copy.deepcopy(self.rows[0])],
                     [self.rows[0],{**self.rows[1],'path':self.rows[0]['path']}],
                     [{**self.rows[0],'state':'unknown'}]):
            with self.subTest(rows=len(rows)),self.assertRaises(ValueError):workflows.catalogue(rows)
        with self.assertRaises(ValueError):workflows.plan('bijux/bijux-core',1,self.revision,self.rows,7)
        self.assertEqual(self.writes,[])

    def test_changed_unowned_catalogue_after_write_retains_unknown(self):
        def drift(*arguments):
            self.write(*arguments);self.rows[1]['state']='disabled_manually'
        with self.assertRaises(ValueError):self.apply(write=drift)
        self.assertEqual(self.records[-1]['state'],'unknown')

    def test_lost_ack_retains_unknown_without_replaying(self):
        proposal=self.plan()
        def lost(*unused):raise TimeoutError('unknown')
        with self.assertRaises(TimeoutError):self.apply(proposal,write=lost)
        with self.assertRaises(ValueError):self.apply(proposal)
        self.assertEqual(self.records[-1]['state'],'unknown')
        self.assertEqual(self.writes,[])
