"""Provider-shaped staged readback cannot certify its own activation."""
import copy
import unittest

from scripts.inventory.authority_governance import load_governance
from scripts.inventory.foundation_transition import load_transition, transition_view, contracts
from scripts.governance.reconciliation import reconcile
from tests.governance.test_reconciliation import snapshot
from scripts.governance.transition.gitlab import runtime
from tests.governance.transition.test_runtime import project, environments


class StagedReadbackTests(unittest.TestCase):
    def source(self, profile):
        document = load_transition()
        # Pre-transfer controls retain their original legacy activation baseline.
        for row in document['repositories']:
            row.update(desired='gitlab-owned', activated={'profile': 'gitlab-owned', 'generation': 0})
        document['repositories'][0]['desired'] = profile
        return transition_view(document)

    def observed(self, profile):
        row = load_governance()['repositories'][0]; result = snapshot(row)
        github = result['github']; github['actions']['enabled'] = profile in {'github-owned', 'github-validation'}
        for provider in ('canonical', 'personal'):
            result[provider]['project'].update(builds_access_level='disabled', jobs_enabled=False,
                shared_runners_enabled=False, group_runners_enabled=False, auto_devops_enabled=False)
            for operation in ('push', 'merge'):
                result[provider]['main'][operation + '_access_levels'] = [
                    {'access_level': 0, 'user_id': None, 'group_id': None, 'deploy_key_id': None}]
        identifier = row['canonical']['id']
        result['canonical']['retained_runtime'] = runtime.retain_environments(
            identifier, project(identifier), environments(identifier))
        result['canonical']['drained_queue'] = {'pipelines': {status: [] for status in runtime.ACTIVE_PIPELINES},
                                                'schedules': []}
        result['canonical']['environment'] = {'status': 'unavailable', 'reason': 'CI runtime disabled'}
        if profile in {'frozen', 'github-validation'}:
            result['personal']['main']['push_access_levels'] = snapshot(row)['personal']['main']['push_access_levels']
            result['personal']['deploy_key'] = {'id': row['personal_mirror']['deploy_key_id'], 'can_push': False}
        if profile in {'frozen', 'github-validation'}:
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
        if profile == 'github-validation':
            from scripts.governance.transition.github.native_policy import contract
            declared = contract('bijux/bijux-std'); owned = declared['declaration']
            allowed = {value['path'] for value in owned['workflows'].values()} | {
                value['callee'] for value in owned['producer_bindings']['roles'].values()}
            github['workflow_permissions'] = {'default_workflow_permissions': 'read',
                                              'can_approve_pull_request_reviews': False}
            github['source_revision'] = 'a' * 40
            from scripts.governance.transition.github import events
            github['action_policies'] = [{**events.body('bijux/bijux-std'), 'id': 42,
                'target': 'actions', 'source': 'bijux/bijux-std', 'source_type': 'Repository'}]
            files = {path: {'sha256': 'c' * 64, 'execution': 'validation-only'} for path in allowed}
            files['.github/workflows/old-writer.yml'] = {'sha256': 'd' * 64, 'execution': 'quarantined'}
            github['validation_source'] = {'schema': 1, 'repository': 'bijux/bijux-std',
                'standard': declared['standard'], 'contract_sha256': declared['contract_sha256'],
                'revision': github['source_revision'], 'files': files}
            github['workflows'] = [{'id': index + 1, 'path': path,
                'state': 'active' if path in allowed else 'disabled_manually'} for index, path in enumerate(sorted(files))]
        return result

    def test_matching_github_and_frozen_shapes_still_never_authorize_writing(self):
        for profile in ('github-owned', 'frozen', 'github-validation'):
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

    def test_runtime_custody_preserves_dormant_grants_and_refuses_impossible_environment_evidence(self):
        for mutation in ('zero-role', 'missing-retained', 'changed-retained', 'live-key', 'canceling'):
            observed = self.observed('frozen')
            if mutation == 'zero-role':
                observed['canonical']['retained_runtime']['environments'][0]['deploy_access_levels'][0]['access_level'] = 0
            elif mutation == 'missing-retained': observed['canonical'].pop('retained_runtime')
            elif mutation == 'changed-retained': observed['canonical']['retained_runtime']['sha256'] = 'f' * 64
            elif mutation == 'live-key': observed['personal']['deploy_key']['can_push'] = True
            else: observed['canonical']['drained_queue']['pipelines']['canceling'] = [{'id': 42}]
            with self.subTest(mutation=mutation):
                self.assertNotEqual(reconcile('bijux-std', observed, transition=self.source('frozen'))['status'], 'matched')

    def test_read_only_validation_requires_quarantine_rights_and_current_source(self):
        for mutation in ('writer', 'rights', 'approve', 'source', 'missing', 'global-off', 'events'):
            observed = self.observed('github-validation'); github = observed['github']
            if mutation == 'writer':
                next(value for value in github['workflows'] if value['path'].endswith('/old-writer.yml'))['state'] = 'active'
            elif mutation == 'rights': github['workflow_permissions']['default_workflow_permissions'] = 'write'
            elif mutation == 'approve': github['workflow_permissions']['can_approve_pull_request_reviews'] = True
            elif mutation == 'source': github['source_revision'] = 'b' * 40
            elif mutation == 'missing': github.pop('validation_source')
            elif mutation == 'events': github['action_policies'][0]['rules'][1]['parameters']['allowed_events'].append('push')
            else: github['actions']['enabled'] = False
            with self.subTest(mutation=mutation):
                self.assertNotEqual(reconcile('bijux-std', observed, transition=self.source('github-validation'))['status'], 'matched')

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

    def native_frozen(self, profile='frozen'):
        observed = self.observed('github-owned'); github = observed['github']
        github['actions']['enabled'] = False
        native = github.pop('main_policy')
        native['name'] = 'bijux native validation'
        native['rules'] = [row for row in native['rules'] if row['type'] in {'pull_request', 'required_status_checks'}]
        observed['retained_custody'] = {'native_policy': copy.deepcopy(native)}
        github['freeze_guard'] = {**copy.deepcopy(native), 'bypass_actors': [], 'rules': [{'type': 'update'}]}
        if profile == 'github-validation':
            extra = self.observed(profile)['github']
            for key in ('actions', 'workflow_permissions', 'validation_source', 'source_revision', 'workflows', 'action_policies'):
                github[key] = copy.deepcopy(extra[key])
        document = self.source('github-owned').data(); row = document['repositories'][0]
        row.update(desired=profile, activated={'profile': 'github-owned', 'generation': 1})
        return observed, transition_view(document)

    def test_post_native_freeze_preserves_native_identity_and_retired_personal_grant(self):
        for profile in ('frozen', 'github-validation'):
            observed, view = self.native_frozen(profile)
            result = reconcile('bijux-std', observed, transition=view)
            self.assertEqual(result['status'], 'matched', result)
            self.assertFalse(result['application_ready'])
            self.assertFalse(result['remote_writes'])
            self.assertEqual(observed['personal']['main']['push_access_levels'][0]['access_level'], 0)
            self.assertNotIn('deploy_key', observed['personal'])

    def test_post_native_freeze_requires_positive_custody_and_complete_retired_legacy_census(self):
        for mutation in ('missing', 'malformed', 'wrong-id', 'boolean-id', 'bad-rules', 'retired-legacy', 'missing-census', 'resurrected-key'):
            observed, view = self.native_frozen()
            if mutation == 'missing': observed.pop('retained_custody')
            elif mutation == 'malformed': observed['retained_custody'] = []
            elif mutation == 'bad-rules': observed['retained_custody']['native_policy']['rules'] = ['unexpected', 'shape']
            elif mutation == 'wrong-id': observed['retained_custody']['native_policy']['id'] = 12346
            elif mutation == 'boolean-id': observed['retained_custody']['native_policy']['id'] = True
            elif mutation == 'retired-legacy': observed['github']['ruleset_pages'][0].append({'id': 15229269})
            elif mutation == 'missing-census': observed['github'].pop('ruleset_pages')
            else: observed['personal']['main']['push_access_levels'][0].update(access_level=40, deploy_key_id=22049447)
            with self.subTest(mutation=mutation):
                self.assertNotEqual(reconcile('bijux-std', observed, transition=view)['status'], 'matched')

    def test_freeze_denies_old_app_bypass_and_direct_update_grants(self):
        observed = self.observed('frozen')
        observed['github']['freeze_guard']['bypass_actors'] = [{'actor_id': 5768636, 'actor_type': 'Integration', 'bypass_mode': 'always'}]
        self.assertEqual(reconcile('bijux-std', observed, transition=self.source('frozen'))['status'], 'drift')
