"""Stage reviewed read-only roots without releasing integration or publication fences."""
import copy
import unittest
from unittest.mock import patch
from scripts.governance.transition.github import validation

REPOSITORY='bijux/bijux-iac'
ROOT_PATH='.github/workflows/infrastructure-common.yml'
CALLEE_PATH='.github/workflows/common-origin.yml'
LEGACY_PATH='.github/workflows/legacy-publication.yml'


def declared():
    return {'standard':'c'*40,'contract_sha256':'d'*64,'declaration':{
        'workflows':{'common':{'path':ROOT_PATH}},
        'producer_bindings':{'roles':{'common':{'callee':CALLEE_PATH}}}}}


class ValidationActivationTests(unittest.TestCase):
    def setUp(self):
        self.current={'actions':{'enabled':False,'allowed_actions':'all'},
            'workflow_permissions':{'default_workflow_permissions':'write','can_approve_pull_request_reviews':True},
            'workflows':[{'id':7,'path':ROOT_PATH,'state':'disabled_manually'},
                         {'id':8,'path':CALLEE_PATH,'state':'disabled_manually'},
                         {'id':9,'path':LEGACY_PATH,'state':'active'}],
            'validation_source':{'schema':1,'repository':REPOSITORY,'revision':'a'*40,
                'standard':'c'*40,'contract_sha256':'d'*64,'files':{
                    ROOT_PATH:{'sha256':'a'*64,'execution':'validation-only'},
                    CALLEE_PATH:{'sha256':'b'*64,'execution':'validation-only'},
                    LEGACY_PATH:{'sha256':'c'*64,'execution':'quarantined'}}}}
        self.patch=patch.object(validation,'contract',side_effect=lambda repository:declared())
        self.patch.start();self.addCleanup(self.patch.stop)
        self.writes=[];self.records=[];self.claims=set()
    def plan(self,operation,workflow_id=None):return validation.plan(REPOSITORY,1223469411,
        self.current,operation,workflow_id=workflow_id)
    def read(self,path):
        if path.endswith('/actions/permissions/workflow'):return copy.deepcopy(self.current['workflow_permissions'])
        if path.endswith('/actions/permissions'):return copy.deepcopy(self.current['actions'])
        return copy.deepcopy(next(row for row in self.current['workflows'] if str(row['id'])==path.split('/')[-1]))
    def write(self,method,path,body):
        self.assertEqual(method,'PUT');self.writes.append((path,copy.deepcopy(body)))
        if path.endswith('/actions/permissions/workflow'):self.current['workflow_permissions'].update(body)
        elif path.endswith('/actions/permissions'):self.current['actions'].update(body)
        else:next(row for row in self.current['workflows'] if str(row['id'])==path.split('/')[-2]).update(state='active')
    def claim(self,proposal):
        if proposal['sha256'] in self.claims:return False
        self.claims.add(proposal['sha256']);return True
    def apply(self,operation,workflow_id=None,*,admit=lambda value:True,write=None):
        proposal=self.plan(operation,workflow_id)
        return validation.execute(proposal,read=self.read,write=write or self.write,
            observe_current=lambda repository:copy.deepcopy(self.current),admit=admit,
            claim=self.claim,retain=self.records.append)

    def stage(self):
        self.apply('restrict-validation-permissions')
        self.apply('enable-validation-workflow',7);self.apply('enable-validation-workflow',8)

    def test_explicit_narrowing_and_owned_root_staging_precede_global_enable(self):
        self.stage()
        self.assertFalse(self.current['actions']['enabled'])
        with self.assertRaises(ValueError):self.apply('enable-read-only-validation')
        self.current['workflows'][2]['state']='disabled_manually'
        self.apply('enable-read-only-validation')
        self.assertTrue(self.current['actions']['enabled'])
        self.assertEqual(self.current['workflow_permissions'],validation.RIGHTS)
        self.apply('disable-validation-execution')
        self.assertFalse(self.current['actions']['enabled'])

    def test_legacy_or_forged_source_scope_cannot_gain_execution(self):
        self.apply('restrict-validation-permissions')
        with self.assertRaises(ValueError):self.apply('enable-validation-workflow',9)
        self.current['validation_source']['files'][LEGACY_PATH]['execution']='validation-only'
        with self.assertRaises(ValueError):self.apply('enable-validation-workflow',9)

    def test_missing_native_callee_or_write_default_refuses(self):
        with self.assertRaises(ValueError):self.apply('enable-validation-workflow',7)
        self.stage();self.current['workflows'].pop(1)
        self.current['workflows'][-1]['state']='disabled_manually'
        with self.assertRaises(ValueError):self.apply('enable-read-only-validation')

    def test_changed_source_after_external_review_refuses_without_request(self):
        def changed(value):
            self.current['validation_source']['revision']='b'*40;return True
        with self.assertRaises(ValueError):self.apply('restrict-validation-permissions',admit=changed)
        self.assertEqual(self.writes,[])

    def test_unknown_activation_or_unowned_permission_change_retains_unknown(self):
        def drift(*arguments):
            self.write(*arguments);self.current['actions']['allowed_actions']='selected'
        with self.assertRaises(ValueError):self.apply('restrict-validation-permissions',write=drift)
        self.assertEqual(self.records[-1]['state'],'unknown')

    def test_missing_user_admission_refuses_without_claim(self):
        with self.assertRaises(ValueError):self.apply('restrict-validation-permissions',admit=lambda value:False)
        self.assertEqual(self.claims,set());self.assertEqual(self.writes,[])

    def test_execution_disable_does_not_depend_on_an_unavailable_new_source_policy(self):
        self.current['actions']['enabled']=True
        self.current['validation_source']={'status':'unavailable'}
        with patch.object(validation,'contract',side_effect=ValueError('unavailable source')):
            self.apply('disable-validation-execution')
        self.assertFalse(self.current['actions']['enabled'])
