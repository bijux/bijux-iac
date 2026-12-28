"""Actual execution and tested-source namespaces remain independently bound."""
import copy
import unittest

from scripts.validation.github import execution
from scripts.validation.github.common import contracts as common
from scripts.validation.github.review import contracts as review
from tests.validation.fixtures import frame, modules

STANDARD = '8f0e4a8a49d89c2a5b2130e2d9965a412cd33528'


class ProducerFixture:
    def __init__(self, role='common', *, mode='production-qualification-only', event='pull_request'):
        domain = common if role == 'common' else review
        self.config = domain.configuration(STANDARD, mode=mode,
            tested_revision='d' * 40 if role == 'common' and mode == 'isolated-qualification-only' else None)
        profile = self.config['execution']; repository = profile['repository']; identifier = profile['repository_id']
        self.frame = frame(event=event)
        self.frame['repository'].update(id=identifier, full_name=repository)
        self.frame['run'].update(path=self.config['root_path'], head_branch='topic', run_number=12)
        self.frame['attempt'].update(path=self.config['root_path'], head_branch='topic')
        self.pull = {'number': 1, 'state': 'open', 'head': {'sha': 'b' * 40, 'repo': {'id': identifier}},
                     'base': {'sha': 'c' * 40, 'ref': 'main', 'repo': {'id': identifier}}}
        reference = 'refs/pull/1/merge'; context = 'a' * 40
        if event == 'workflow_dispatch':
            reference = 'refs/heads/main'; context = 'a' * 40
            self.frame['run'].update(head_sha=context, head_branch='main')
            self.frame['attempt'].update(head_sha=context, head_branch='main')
        elif event == 'pull_request_target':
            reference = 'refs/heads/main'; context = 'c' * 40
        self.environment = dict(GITHUB_ACTIONS='true', GITHUB_REPOSITORY=repository,
            GITHUB_REPOSITORY_ID=str(identifier), GITHUB_REPOSITORY_OWNER_ID='222414480',
            GITHUB_RUN_ID='9', GITHUB_RUN_ATTEMPT='1', GITHUB_SHA=context,
            GITHUB_EVENT_NAME=event, GITHUB_REF=reference, GITHUB_ACTOR_ID='222414480', GITHUB_JOB='origin',
            GITHUB_WORKFLOW_REF=repository + '/' + self.config['root_path'] + '@' + reference)
        if role == 'common':
            self.environment['TESTED_SOURCE_REVISION'] = self.config['tested_revision'] or context
        self.event = {'repository': copy.deepcopy(self.frame['repository']), 'sender': {'id': 222414480},
                      'number': 1, 'pull_request': copy.deepcopy(self.pull)}
        self.frame['jobs'] = {'total_count': 0, 'jobs': []}
        self.frame['checks'] = {'total_count': 0, 'check_runs': []}
        for index, name in enumerate([*domain.OWNERS, domain.SIGNER]):
            sample = frame(name); job = sample['jobs']['jobs'][0]; check = sample['checks']['check_runs'][0]
            url = 'https://api.github.com/repos/' + repository + '/check-runs/' + str(200 + index)
            job.update(id=100 + index, check_run_url=url, head_sha=self.frame['run']['head_sha'])
            check.update(id=200 + index, url=url, head_sha=self.frame['run']['head_sha'])
            if name != domain.SIGNER:
                conclusion = 'skipped' if event == 'workflow_dispatch' and name == 'policy / github' else 'success'
                job.update(status='completed', conclusion=conclusion, completed_at='2026-12-01T00:00:02Z')
                check.update(status='completed', conclusion=conclusion)
                if event == 'workflow_dispatch' and name == 'policy / github':
                    from scripts.validation.github.common.identity import SKIPPED_POLICY_NAME
                    job['name'] = check['name'] = SKIPPED_POLICY_NAME
            self.frame['jobs']['jobs'].append(job); self.frame['checks']['check_runs'].append(check)
        self.frame['jobs']['total_count'] = self.frame['checks']['total_count'] = len(self.frame['jobs']['jobs'])
        self.repository = repository; self.token = 'controlled-read-only-fixture'; self.reads = []

    def snapshot(self, run_id):
        self.reads.append(('snapshot', run_id)); return copy.deepcopy(self.frame)

    def request(self, path):
        self.reads.append(('request', path))
        if path == '/pulls/1': return copy.deepcopy(self.pull)
        if path.startswith('/git/commits/'):
            return {'sha': path.rsplit('/', 1)[1], 'parents': [{'sha': self.pull['base']['sha']}, {'sha': self.pull['head']['sha']}]}
        if path == '/commits/main': return {'sha': self.environment['GITHUB_SHA']}
        raise AssertionError(path)

    def observation(self): return {'requests': len(self.reads)}

    def reserve(self): self.reads.append(('reserve',))

    def reserve_expansion(self, size): self.reads.append(('bytes', size))

    def completed(self):
        result = copy.deepcopy(self.frame)
        result['run'].update(status='completed', conclusion='success')
        result['jobs']['jobs'][-1].update(status='completed', conclusion='success', completed_at='2026-12-01T00:00:03Z')
        result['checks']['check_runs'][-1].update(status='completed', conclusion='success')
        return result


class ProducerExecutionTests(unittest.TestCase):
    def test_closed_modes_bind_actual_numeric_namespaces_and_never_grant_writers(self):
        for mode, (repository, identifier) in execution.MODES.items():
            result = execution.profile(repository, identifier, 222414480, mode=mode)
            self.assertFalse(result['writer_grants']); self.assertFalse(result['application_ready'])
            with self.assertRaises(ValueError):
                execution.profile(repository, identifier + 1, 222414480, mode=mode)
        with self.assertRaises(ValueError):
            execution.profile('bijux/bijux-iac-qualification', 1513781654, 222414480,
                              mode='production-qualification-only')

    def test_common_production_tests_actual_merge_and_isolated_uses_explicit_source(self):
        for mode in execution.MODES:
            fixture = ProducerFixture(mode=mode)
            value, _ = execution.observe(fixture.environment, fixture, fixture.event, fixture.config)
            self.assertEqual(value['tested_source']['revision'], 'a' * 40 if mode.startswith('production') else 'd' * 40)
            self.assertEqual(value['source']['relationship'], 'independently-read-test-merge')

    def test_review_binds_target_context_and_current_pr_head_without_checkout(self):
        for event in ('pull_request_target', 'pull_request_review'):
            fixture = ProducerFixture('review', event=event)
            value, _ = execution.observe(fixture.environment, fixture, fixture.event, fixture.config)
            self.assertIsNone(value['tested_source']); self.assertEqual(value['source']['head'], 'b' * 40)
            self.assertNotEqual(value['source']['context_source_revision'], value['source']['head'])

    def test_each_namespace_attempt_workflow_actor_and_context_substitution_refuses(self):
        for key, changed in [('GITHUB_REPOSITORY', 'bijux/bijux-iac-qualification'), ('GITHUB_REPOSITORY_ID', '1513781654'),
                             ('GITHUB_REPOSITORY_OWNER_ID', '1'), ('GITHUB_RUN_ATTEMPT', '2'),
                             ('GITHUB_ACTOR_ID', '1'), ('GITHUB_WORKFLOW_REF', 'other'),
                             ('GITHUB_REF', 'refs/heads/main'), ('TESTED_SOURCE_REVISION', 'd' * 40),
                             ('GITLAB_CI', 'true')]:
            fixture = ProducerFixture(); fixture.environment[key] = changed
            with self.subTest(key=key), self.assertRaises(ValueError):
                execution.observe(fixture.environment, fixture, fixture.event, fixture.config)

    def test_changed_pr_base_or_merge_parent_refuses(self):
        fixture = ProducerFixture(); fixture.pull['base']['sha'] = 'f' * 40
        with self.assertRaises(ValueError): execution.observe(fixture.environment, fixture, fixture.event, fixture.config)

    def test_contract_corruption_and_boolean_schema_refuse(self):
        for domain in (common, review):
            original = domain.configuration(STANDARD, mode='production-qualification-only')
            for key, value in [('schema', True), ('root_path', '.github/workflows/other.yml'),
                               ('public_read_authentication', 'anonymous')]:
                changed = copy.deepcopy(original); changed[key] = value
                with self.subTest(domain=domain, key=key), self.assertRaises(ValueError): domain.validate(changed)
            changed = domain.configuration(STANDARD, mode='production-qualification-only')
            changed['owners'].clear()
            self.assertTrue(domain.OWNERS)
            with self.assertRaises(ValueError): domain.validate(changed)
