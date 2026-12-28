"""Native source declarations retain history without enrolling a synchronization writer."""
import copy
import unittest
from scripts.inventory.authority import load_authority,validate_authority,GITHUB_IDENTITIES,GITLAB_PROJECTS,PERSONAL_MIRRORS
from scripts.inventory.foundation_transition import load_transition,transition_view
from scripts.inventory.foundation_authority import OFF


class NativeFoundationAuthorityTests(unittest.TestCase):
    def setUp(self):
        self.authority=load_authority();self.transition=load_transition()
        for row in self.transition['repositories']:
            row.update(desired='github-owned',activated={'profile':'github-owned','generation':self.transition['generation']})
        self.view=transition_view(self.transition)
        for row in self.authority['repositories']:
            name=row['name']
            if name not in GITLAB_PROJECTS:continue
            identity={'host':'github.com','path':'bijux/'+name,'id':GITHUB_IDENTITIES[name],'execution_provider':'github-actions'}
            row['authority']={'current':identity,'target':copy.deepcopy(identity),'status':'active',
                'mirrors':[{'host':'gitlab.com','path':prefix+name,'id':number,'execution_enabled':False}
                    for prefix,number in [('bijux-oss/',GITLAB_PROJECTS[name]),('bijux/',PERSONAL_MIRRORS[name])]],
                'mirror_publication':copy.deepcopy(OFF)}

    def test_exact_native_source_shape_validates_without_changing_current_inventory(self):
        original=load_authority();validate_authority(self.authority,transition=self.view)
        self.assertEqual(load_authority(),original)
        for row in original['repositories']:
            if row['name'] not in GITLAB_PROJECTS:self.assertIn(row,self.authority['repositories'])
        self.assertFalse(any(row['authority']['mirror_publication']['enabled'] for row in self.authority['repositories']))

    def test_missing_actual_declared_activation_cannot_borrow_desired_native_profile(self):
        altered=copy.deepcopy(self.transition)
        for row in altered['repositories']:row['activated']={'profile':'gitlab-owned','generation':0}
        with self.assertRaises(ValueError):validate_authority(self.authority,transition=transition_view(altered))
        from unittest.mock import patch
        with patch('scripts.inventory.foundation_transition.load_transition', return_value=altered), self.assertRaises(ValueError):
            validate_authority(self.authority)

    def test_reverse_sync_new_identity_execution_or_missing_history_refuses(self):
        for mutate in [lambda value:value['mirror_publication'].update(enabled=True),
                       lambda value:value['mirror_publication'].update(writer='protected-publisher'),
                       lambda value:value['mirrors'].pop(),
                       lambda value:value['mirrors'][0].update(id=True),
                       lambda value:value['mirrors'][0].update(execution_enabled=True),
                       lambda value:value['current'].update(id=1513781654),
                       lambda value:value['target'].update(host='gitlab.com')]:
            data=copy.deepcopy(self.authority);value=next(row['authority'] for row in data['repositories'] if row['name']=='bijux-iac')
            mutate(value)
            with self.subTest(value=value),self.assertRaises(ValueError):validate_authority(data,transition=self.view)

    def test_matching_desired_governance_keeps_both_old_publishers_disabled(self):
        from unittest.mock import patch
        from scripts.inventory import authority_governance,foundation_transition
        candidate=authority_governance.desired_governance({'bijux-std':False,'bijux-iac':False})
        with patch.object(authority_governance,'load_authority',return_value=self.authority), \
             patch.object(foundation_transition,'transition_view',return_value=self.view):
            authority_governance.validate_governance(candidate,require_standard=False)
        for row in candidate['repositories']:
            self.assertFalse(row['publication_enabled'])

    def test_post_native_freeze_preserves_source_owner_and_does_not_restore_synchronization(self):
        for profile in ('frozen','github-validation'):
            value=copy.deepcopy(self.transition)
            for row in value['repositories']:row['desired']=profile
            validate_authority(self.authority,transition=transition_view(value))
