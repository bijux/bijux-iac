"""Provider-shaped staged readback cannot certify its own activation."""
import copy
import unittest

from scripts.inventory.authority_governance import load_governance
from scripts.inventory.foundation_transition import load_transition, transition_view, contracts
from scripts.governance.reconciliation import reconcile
from tests.governance.test_reconciliation import snapshot


class StagedReadbackTests(unittest.TestCase):
    def source(self, profile):
        document = load_transition(); document['repositories'][0]['desired'] = profile
        return transition_view(document)

    def observed(self, profile):
        row = load_governance()['repositories'][0]; result = snapshot(row)
        github = result['github']; github['actions']['enabled'] = profile == 'github-owned'
        for provider in ('canonical', 'personal'):
            result[provider]['project'].update(builds_access_level='disabled', jobs_enabled=False,
                shared_runners_enabled=False, group_runners_enabled=False, auto_devops_enabled=False)
            for operation in ('push', 'merge'):
                result[provider]['main'][operation + '_access_levels'] = [
                    {'access_level': 0, 'user_id': None, 'group_id': None, 'deploy_key_id': None}]
        result['canonical']['environment']['deploy_access_levels'] = [
            {'access_level': 0, 'user_id': None, 'group_id': None, 'deploy_key_id': None}]
        if profile == 'frozen':
            github['freeze_guard'] = {**github['admission'], 'bypass_actors': [], 'rules': [{'type': 'update'}]}
        else:
            _, owned = contracts()
            main = copy.deepcopy(github['admission']); main.update(id=12345, name='main-branch-protection',
                source='bijux/bijux-std', source_type='Repository', bypass_actors=[])
            main['rules'] = [rule for rule in main['rules'] if rule['type'] != 'update']
            main['rules'] += [{'type': 'deletion'}, {'type': 'non_fast_forward'}]
            status = next(rule for rule in main['rules'] if rule['type'] == 'required_status_checks')
            status['parameters']['required_status_checks'] = [
                {'context': context, 'integration_id': 15368}
                for context in owned['bijux-std']['profiles']['github-owned']['required_contexts']]
            github['main_policy'] = main
            github['ruleset_pages'] = [[{'id': github['history_guard']['id']}, {'id': main['id']}]]
            github.pop('admission')
        return result

    def test_matching_github_and_frozen_shapes_still_never_authorize_writing(self):
        for profile in ('github-owned', 'frozen'):
            result = reconcile('bijux-std', self.observed(profile), transition=self.source(profile))
            self.assertEqual(result['status'], 'matched', result)
            self.assertFalse(result['application_ready'])
            self.assertFalse(result['remote_writes'])
            self.assertEqual(result['activation'], 'not-qualified-by-readback')

    def test_hidden_administrative_data_and_missing_census_are_unavailable(self):
        for path in [('github', 'main_policy', 'bypass_actors'), ('github', 'history_guard', 'bypass_actors'),
                     ('canonical', 'project', 'jobs_enabled'), ('github', 'ruleset_pages')]:
            observed = self.observed('github-owned'); parent = observed
            for key in path[:-1]: parent = parent[key]
            parent.pop(path[-1])
            result = reconcile('bijux-std', observed, transition=self.source('github-owned'))
            self.assertEqual(result['status'], 'unavailable', result)
            self.assertIn('.'.join(path), result['unavailable'])

    def test_old_writer_wrong_app_duplicate_population_or_ci_enablement_refuses_match(self):
        for mutation in ('old-writer', 'wrong-app', 'duplicate', 'ci', 'grant', 'identity'):
            observed = self.observed('github-owned')
            if mutation == 'old-writer': observed['github']['ruleset_pages'][0].append({'id': 15229269})
            elif mutation == 'wrong-app':
                next(r for r in observed['github']['main_policy']['rules'] if r['type'] == 'required_status_checks')['parameters']['required_status_checks'][0]['integration_id'] = 5768636
            elif mutation == 'duplicate': observed['github']['ruleset_pages'][0].append(observed['github']['ruleset_pages'][0][0])
            elif mutation == 'ci': observed['canonical']['project']['jobs_enabled'] = True
            elif mutation == 'grant': observed['personal']['main']['push_access_levels'][0]['deploy_key_id'] = 22049447
            else: observed['github']['repository']['id'] = True
            with self.subTest(mutation=mutation):
                self.assertNotEqual(reconcile('bijux-std', observed, transition=self.source('github-owned'))['status'], 'matched')

    def test_native_policy_requires_positive_distinct_integer_custody(self):
        for mutation in ('boolean-id', 'shared-history-id', 'zero-id', 'string-id'):
            observed = self.observed('github-owned')
            if mutation == 'boolean-id':
                observed['github']['main_policy']['id'] = True
                observed['github']['ruleset_pages'][0][1]['id'] = 1
            elif mutation == 'shared-history-id':
                observed['github']['main_policy']['id'] = observed['github']['history_guard']['id']
                observed['github']['ruleset_pages'][0].pop()
            elif mutation == 'zero-id':
                observed['github']['main_policy']['id'] = 0
            else: observed['github']['main_policy']['id'] = '12345'
            with self.subTest(mutation=mutation):
                self.assertNotEqual(reconcile('bijux-std', observed, transition=self.source('github-owned'))['status'], 'matched')

    def test_freeze_denies_old_app_bypass_and_direct_update_grants(self):
        observed = self.observed('frozen')
        observed['github']['freeze_guard']['bypass_actors'] = [{'actor_id': 5768636, 'actor_type': 'Integration', 'bypass_mode': 'always'}]
        self.assertEqual(reconcile('bijux-std', observed, transition=self.source('frozen'))['status'], 'drift')
