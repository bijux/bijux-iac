"""Execute the actual inert Python guard without acquiring native provider authority."""
from __future__ import annotations
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from scripts.inventory.repositories import ROOT
from scripts.governance.transition.isolated import contracts, fixture, policy


class IsolatedFixtureTests(unittest.TestCase):
    def setUp(self):
        parent = ROOT / 'artifacts/protected-rehearsal/isolated-fixture-tests'; parent.mkdir(parents=True, exist_ok=True)
        self.directory = tempfile.TemporaryDirectory(dir=parent); self.addCleanup(self.directory.cleanup)
        self.event_path = Path(self.directory.name) / 'event.json'
        self.repository = 'bijux/bijux-iac-qualification'; self.sha = 'a' * 40
        self.branch = fixture.CANDIDATE_BRANCH
        self.inputs = {'expected_commit': self.sha, 'expected_repository_id': '1513781654',
                       'expected_owner_id': '222414480', 'context': contracts.NATIVE, 'outcome': 'pass'}
        self.event = {'repository': {'id': 1513781654, 'full_name': self.repository, 'owner': {'id': 222414480}},
                      'sender': {'id': 222414480}, 'ref': 'refs/heads/' + self.branch, 'inputs': self.inputs}
        self.environment = {'PATH': os.defpath, 'GITHUB_ACTIONS': 'true', 'GITHUB_REPOSITORY': self.repository,
            'GITHUB_REPOSITORY_ID': '1513781654', 'GITHUB_REPOSITORY_OWNER_ID': '222414480',
            'GITHUB_ACTOR_ID': '222414480', 'GITHUB_EVENT_NAME': 'workflow_dispatch',
            'GITHUB_REF': 'refs/heads/' + self.branch, 'GITHUB_SHA': self.sha,
            'GITHUB_WORKFLOW_REF': self.repository + '/' + contracts.WORKFLOW + '@refs/heads/' + self.branch,
            'GITHUB_WORKFLOW_SHA': self.sha, 'GITHUB_EVENT_PATH': str(self.event_path)}

    def run_program(self, *, probe=False):
        self.event_path.write_text(json.dumps(self.event))
        return subprocess.run([sys.executable, '-B', '-c', fixture.program(probe=probe)],
                              cwd=self.directory.name, env=self.environment, capture_output=True, text=True)

    def test_actual_guard_binds_both_numeric_fixture_namespaces_and_exact_native_refs(self):
        for repository, identifier in contracts.TARGETS.items():
            for branch in (contracts.BRANCH, fixture.CANDIDATE_BRANCH):
                self.setUp(); self.event['repository'].update(id=identifier, full_name=repository)
                self.event['ref'] = 'refs/heads/' + branch; self.inputs['expected_repository_id'] = str(identifier)
                self.environment.update(GITHUB_REPOSITORY=repository, GITHUB_REPOSITORY_ID=str(identifier),
                    GITHUB_REF='refs/heads/' + branch,
                    GITHUB_WORKFLOW_REF=repository + '/' + contracts.WORKFLOW + '@refs/heads/' + branch)
                result = self.run_program(probe=True); self.assertEqual(result.returncode, 0, result.stderr)
                receipt = json.loads(result.stdout); self.assertEqual(receipt['tested_commit'], self.sha)
                self.assertFalse(receipt['production_authority'])

    def test_event_actor_owner_repository_ref_and_workflow_source_substitutions_refuse(self):
        for key, changed in (('GITHUB_REPOSITORY', 'bijux/bijux-iac'), ('GITHUB_REPOSITORY_ID', '1223469411'),
            ('GITHUB_REPOSITORY_OWNER_ID', '1'), ('GITHUB_ACTOR_ID', '1'), ('GITHUB_EVENT_NAME', 'push'),
            ('GITHUB_REF', 'refs/heads/main'), ('GITHUB_SHA', 'b' * 40), ('GITHUB_WORKFLOW_SHA', 'b' * 40),
            ('GITHUB_WORKFLOW_REF', self.repository + '/.github/workflows/other.yml@refs/heads/' + self.branch),
            ('GITLAB_CI', 'true')):
            self.setUp(); self.environment[key] = changed
            with self.subTest(key=key): self.assertNotEqual(self.run_program().returncode, 0)

    def test_missing_extra_or_substituted_inputs_and_native_payload_refuse(self):
        for change in ('extra', 'missing', 'commit', 'owner', 'repository', 'context', 'outcome', 'sender', 'event-ref', 'short-ref'):
            self.setUp()
            if change == 'extra': self.inputs['unreviewed'] = 'value'
            elif change == 'missing': self.inputs.pop('context')
            elif change == 'commit': self.inputs['expected_commit'] = 'b' * 40
            elif change == 'owner': self.inputs['expected_owner_id'] = '1'
            elif change == 'repository': self.event['repository']['id'] = 1
            elif change == 'context': self.inputs['context'] = 'std / standard'
            elif change == 'outcome': self.inputs['outcome'] = 'success'
            elif change == 'sender': self.event['sender']['id'] = 1
            elif change == 'short-ref': self.event['ref'] = self.branch
            else: self.event['ref'] = 'refs/heads/main'
            with self.subTest(change=change): self.assertNotEqual(self.run_program().returncode, 0)

    def test_pass_fail_skip_and_true_missing_context_have_distinct_source_contracts(self):
        self.assertEqual(self.run_program(probe=True).returncode, 0)
        self.inputs['outcome'] = 'fail'; self.assertEqual(self.run_program().returncode, 0)
        self.assertEqual(self.run_program(probe=True).returncode, 1)
        self.inputs['outcome'] = 'skip'; self.assertEqual(self.run_program().returncode, 0)
        root = fixture.render(); self.assertIn("inputs.outcome != 'skip'", root['jobs']['probe']['if'])
        self.inputs.update(outcome='pass', context=contracts.UNRELATED)
        self.assertEqual(self.run_program(probe=True).returncode, 0)
        required = next(row['parameters']['required_status_checks'] for row in policy.body('native')['rules']
                        if row['type'] == 'required_status_checks')
        self.assertIn(contracts.NATIVE, {row['context'] for row in required})
        self.assertNotEqual(contracts.UNRELATED, contracts.NATIVE)

    def test_inert_root_has_only_two_manual_jobs_zero_permissions_and_no_external_execution(self):
        root = fixture.render(); self.assertEqual(set(root['on']), {'workflow_dispatch'})
        self.assertEqual(root['permissions'], {}); self.assertEqual(set(root['jobs']), {'admission', 'probe'})
        self.assertEqual(root['jobs']['admission']['name'], contracts.ADMISSION)
        self.assertEqual(root['jobs']['probe']['name'], '${{ inputs.context }}')
        for job in root['jobs'].values():
            self.assertEqual(job['permissions'], {})
            self.assertFalse({'secrets', 'env', 'environment', 'uses'} & set(job))
            self.assertTrue(all('uses' not in step and 'env' not in step for step in job['steps']))
            self.assertEqual(len(job['steps']), 1)
            self.assertNotIn('urllib', job['steps'][0]['run']); self.assertNotIn('subprocess', job['steps'][0]['run'])
