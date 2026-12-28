"""Separate fresh runtime custody from retained or hidden environment grants."""
import copy
import json
import unittest
from scripts.governance.transition.gitlab import runtime


def project(identifier, disabled=False):
    return {'id':identifier,'path_with_namespace':runtime.PROJECTS[identifier]['path'],
            'default_branch':'main','builds_access_level':'disabled' if disabled else 'enabled',
            'jobs_enabled':not disabled,'shared_runners_enabled':not disabled,
            'group_runners_enabled':not disabled,'auto_devops_enabled':False,
            'runners_token':'credential-marker','import_url':'https://credential-marker@example.invalid'}


def environments(identifier):
    return [{'name':name,'deploy_access_levels':[{'id':100+index,'access_level':40,
             'user_id':None,'group_id':None}],'approval_rules':[],'required_approval_count':0}
            for index,name in enumerate(sorted(runtime.ENVIRONMENTS[identifier]))]


class RuntimeCustodyTests(unittest.TestCase):
    def test_retained_grants_and_numeric_ids_survive_runtime_freeze(self):
        for identifier in runtime.ENVIRONMENTS:
            original=environments(identifier)
            retained=runtime.retain_environments(identifier,project(identifier),original)
            result=runtime.closed_custody(identifier,project(identifier,True),retained=retained)
            self.assertEqual(result['runtime'],'closed')
            self.assertEqual(result['environment']['status'],'unavailable')
            self.assertEqual(result['environment']['retained']['environments'],original)
            self.assertFalse(result['application_ready'])
            self.assertNotIn('credential-marker',json.dumps(result))
            self.assertTrue(all(grant['access_level']==40 for env in original
                                for grant in env['deploy_access_levels']))

    def test_already_disabled_personal_environment_is_not_inferred_empty(self):
        for identifier in (88949531,88950131):
            result=runtime.closed_custody(identifier,project(identifier,True))
            self.assertEqual(result['environment']['status'],'unavailable')
            self.assertIsNone(result['environment']['retained'])
            self.assertNotIn('environments',result['environment'])

    def test_disabled_canonical_cannot_invent_a_fresh_environment_read(self):
        for identifier in runtime.ENVIRONMENTS:
            with self.assertRaises(ValueError):
                runtime.retain_environments(identifier,project(identifier,True),environments(identifier))
            with self.assertRaises(ValueError):
                runtime.closed_custody(identifier,project(identifier,True))

    def test_missing_extra_or_empty_environment_population_refuses(self):
        identifier=88949971;rows=environments(identifier)
        for changed in ([],rows[:1],rows+[copy.deepcopy(rows[0])]):
            with self.subTest(changed=changed),self.assertRaises(ValueError):
                runtime.retain_environments(identifier,project(identifier),changed)

    def test_provider_impossible_zero_grant_or_hidden_identity_refuses(self):
        for mutate in ('zero','hidden','empty'):
            rows=environments(88948041)
            if mutate=='zero':rows[0]['deploy_access_levels'][0]['access_level']=0
            elif mutate=='hidden':del rows[0]['deploy_access_levels'][0]['user_id']
            else:rows[0]['deploy_access_levels']=[]
            with self.subTest(mutate=mutate),self.assertRaises(ValueError):
                runtime.retain_environments(88948041,project(88948041),rows)

    def test_retained_custody_tamper_and_live_runtime_fail_closed(self):
        retained=runtime.retain_environments(88948041,project(88948041),environments(88948041))
        changed=copy.deepcopy(retained);changed['environments'][0]['deploy_access_levels'][0]['id']+=1
        with self.assertRaises(ValueError):
            runtime.closed_custody(88948041,project(88948041,True),retained=changed)
        for field in runtime.CI_FIELDS[1:]:
            current=project(88948041,True);current[field]=True
            with self.subTest(field=field),self.assertRaises(ValueError):
                runtime.closed_custody(88948041,current,retained=retained)
