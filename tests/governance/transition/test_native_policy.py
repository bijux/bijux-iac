"""Install prospective native checks under freeze; never infer production qualification."""
import copy
import unittest
from unittest.mock import patch
from scripts.governance.transition.github import native_policy as policy
from scripts.governance.transition.github import admission
from tests.governance.transition.fixtures import admission_rows


def declared():
    contexts=['policy / github','policy / pr approval','std / standard','std / report',
              'iac / contracts','iac / plan','iac / governance','iac / origin / execution origin',
              'common / origin / execution origin','review / origin / execution origin']
    return {'standard':'c'*40,'contract_sha256':'d'*64,'contexts':contexts,'app_id':15368,
            'declaration':{'schema':2,'qualification':'unverified','writer_grants':False}}


class ProspectivePolicyTests(unittest.TestCase):
    def setUp(self):
        row=next(row for row in admission_rows() if row['repository']=='bijux/bijux-iac')
        self.repository=row['repository'];self.retained=copy.deepcopy(row['observed_before'])
        self.retained['rules'][0].setdefault('parameters',{})
        pr=next(rule for rule in self.retained['rules'] if rule['type']=='pull_request')
        pr['parameters']['retained_provider_extension']={'fields':['preserve']}
        self.history=copy.deepcopy(row['history_guard_before'])
        self.frozen=admission.plan(self.repository,1223469411,self.retained,self.history)['after']
        self.rows=[copy.deepcopy(self.frozen),copy.deepcopy(self.history)]
        self.records=[];self.writes=[];self.claims=set();self.source='a'*40;self.enabled=False
        self.contract_patch=patch.object(policy,'contract',side_effect=lambda repository:declared())
        self.contract_patch.start();self.addCleanup(self.contract_patch.stop)
    def plan(self,remove=None):return policy.plan(self.repository,1223469411,self.source,
        self.retained,self.frozen,self.history,self.rows,remove=remove)
    def read(self,path):
        if path.endswith('/actions/permissions'):return {'enabled':self.enabled}
        if path.endswith('/git/ref/heads/main'):return {'object':{'sha':self.source}}
        return copy.deepcopy(next(row for row in self.rows if str(row['id'])==path.split('/')[-1]))
    def write(self,method,path,body):
        self.writes.append((method,path,copy.deepcopy(body)))
        if method=='POST':
            value={**copy.deepcopy(body),'id':900,'source':self.repository,'source_type':'Repository',
                   'created_at':'server-time','updated_at':'server-time'}
            self.rows.append(value);return copy.deepcopy(value)
        self.rows=[row for row in self.rows if str(row['id'])!=path.split('/')[-1]]
    def claim(self,proposal):
        if proposal['sha256'] in self.claims:return False
        self.claims.add(proposal['sha256']);return True
    def apply(self,proposal=None,*,write=None,admit=lambda value:True):
        return policy.execute(proposal or self.plan(),read=self.read,write=write or self.write,
            observe_current=lambda repository:copy.deepcopy(self.rows),admit=admit,
            claim=self.claim,retain=self.records.append)

    def test_install_preserves_unknown_pr_fields_and_keeps_both_fences(self):
        native=self.apply();by_type={row['type']:row for row in native['rules']}
        original=next(row for row in self.retained['rules'] if row['type']=='pull_request')
        self.assertEqual(by_type['pull_request'],original)
        self.assertEqual(native['bypass_actors'],[])
        self.assertEqual([row['integration_id'] for row in by_type['required_status_checks']['parameters']['required_status_checks']],
                         [15368]*10)
        self.assertEqual(self.rows[:2],[self.frozen,self.history]);self.assertFalse(self.enabled)
        self.assertNotIn('update',by_type)

    def test_recovery_removes_only_new_policy_before_any_github_history_change(self):
        native=self.apply();result=self.apply(self.plan(remove=native))
        self.assertEqual(result['removed_id'],native['id'])
        self.assertEqual(self.rows,[self.frozen,self.history])
        self.assertEqual(self.writes[-1][0],'DELETE')

    def test_missing_operator_or_lost_create_ack_cannot_replay(self):
        with self.assertRaises(ValueError):self.apply(admit=lambda value:False)
        self.assertEqual(self.writes,[])
        proposal=self.plan()
        def lost(*arguments):self.write(*arguments);raise TimeoutError('unknown')
        with self.assertRaises(TimeoutError):self.apply(proposal,write=lost)
        with self.assertRaises(ValueError):self.apply(proposal)
        self.assertEqual(len(self.writes),1);self.assertEqual(self.records[-1]['state'],'unknown')

    def test_execution_enabled_source_or_retained_guard_change_refuses(self):
        proposal=self.plan();self.enabled=True
        with self.assertRaises(ValueError):self.apply(proposal)
        self.enabled=False;self.source='b'*40
        with self.assertRaises(ValueError):self.apply(proposal)
        self.source='a'*40;self.rows[1]['bypass_actors']=[{'actor_type':'Integration','actor_id':1}]
        with self.assertRaises(ValueError):self.apply(proposal)
        self.assertEqual(self.writes,[])

    def test_effective_before_freeze_and_duplicate_native_policy_refuse(self):
        with self.assertRaises(ValueError):policy.plan(self.repository,1223469411,self.source,
            self.retained,self.retained,self.history,[self.retained,self.history])
        self.apply()
        with self.assertRaises(ValueError):self.plan()

    def test_changed_accepted_context_contract_or_creation_readback_refuses(self):
        proposal=self.plan()
        self.contract_patch.stop()
        with patch.object(policy,'contract',return_value={**declared(),'contract_sha256':'e'*64}):
            with self.assertRaises(ValueError):self.apply(proposal)
        self.contract_patch.start()
        def drift(*arguments):
            value=self.write(*arguments);self.rows[-1]['bypass_actors']=[{'actor_id':1}];return value
        with self.assertRaises(ValueError):self.apply(write=drift)
        self.assertEqual(self.records[-1]['state'],'unknown')

    def test_old_schema_cannot_supply_a_native_writer_contract(self):
        self.contract_patch.stop()
        legacy={'schema':1,'default_profile':'gitlab-owned',
                'identities':{'github':{'path':self.repository,'id':1223469411}}}
        with patch.object(policy,'contracts',return_value=('c'*40,{'bijux-iac':legacy})),self.assertRaises(ValueError):
            policy.contract(self.repository)

    def test_versioned_source_loader_keeps_qualification_distinct_from_writer_grants(self):
        self.contract_patch.stop();contexts=declared()['contexts']
        stage={'development_owner':'none','integration_writer':'none','publication_writer':'none',
               'github_execution':'read-only','required_contexts':[],'candidate_contexts':contexts,
               'canonical_gitlab_execution':'prohibited','personal_gitlab_execution':'prohibited'}
        owner={'schema':2,'default_profile':'gitlab-owned',
               'identities':{'github':{'path':self.repository,'id':1223469411}},
               'profiles':{'github-validation':stage,'github-owned':{'required_contexts':contexts}},
               'producer_bindings':{'repository':self.repository,'repository_id':1223469411,
                   'owner_id':222414480,'app_id':15368,'writer_grants':False,'qualification':'unverified'}}
        with patch.object(policy,'contracts',return_value=('c'*40,{'bijux-iac':owner})):
            result=policy.contract(self.repository)
            owner.update(schema=3,default_profile='github-owned')
            self.assertEqual(policy.contract(self.repository)['contexts'],contexts)
            for schema,default in [(2,'github-owned'),(3,'gitlab-owned'),(3,'frozen')]:
                owner.update(schema=schema,default_profile=default)
                with self.subTest(schema=schema,default=default),self.assertRaises(ValueError):
                    policy.contract(self.repository)
            owner.update(schema=2,default_profile='gitlab-owned')
            self.assertEqual(result['contexts'],contexts)
            self.assertFalse(result['declaration']['producer_bindings']['writer_grants'])
            owner['profiles']['github-validation']['integration_writer']='github'
            with self.assertRaises(ValueError):policy.contract(self.repository)

    def test_actual_accepted_native_defaults_preserve_zero_writer_validation(self):
        self.contract_patch.stop()
        for repository,total in [('bijux/bijux-std',6),('bijux/bijux-iac',10)]:
            with self.subTest(repository=repository):
                value=policy.contract(repository);declaration=value['declaration']
                self.assertEqual((declaration['schema'],declaration['default_profile']),(3,'github-owned'))
                self.assertEqual(len(value['contexts']),total)
                self.assertFalse(declaration['producer_bindings']['writer_grants'])
                self.assertEqual(declaration['producer_bindings']['qualification'],'unverified')
                self.assertEqual(declaration['profiles']['github-validation']['required_contexts'],[])
