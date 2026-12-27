from __future__ import annotations

import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from scripts.inventory.publication import workflow_policy
from scripts.inventory.repositories import ROOT


class GovernanceDispatchTests(unittest.TestCase):
    def test_review_inputs_are_required_only_for_api_apply_before_credentials(self):
        path = ROOT / '.github/workflows/github-governance-apply.yml'
        workflow = workflow_policy().parse_workflow(path.read_bytes(), path.name)
        command = workflow['jobs']['admission']['steps'][0]['run']
        with tempfile.TemporaryDirectory(dir=ROOT / 'artifacts') as directory:
            tool = Path(directory) / 'gh'
            tool.write_text('#!/bin/sh\nprintf "%s\\n" "$APPLY_SHA"\n')
            tool.chmod(0o700)
            environment = {**os.environ, 'PATH': directory + os.pathsep + os.environ['PATH'],
                           'APPLY_REPOSITORY': 'bijux/bijux-iac', 'APPLY_EVENT': 'workflow_dispatch',
                           'APPLY_REF': 'refs/heads/main', 'APPLY_SHA': 'a' * 40,
                           'GITHUB_RUN_ID': '303', 'REVIEWED_RUN': '', 'REVIEWED_ATTEMPT': '', 'REVIEWED_DIGEST': ''}
            cases = [({'APPLY_OPERATION': 'preflight', 'APPLY_TRANSPORT': 'github-api'}, True),
                     ({'APPLY_OPERATION': 'preflight', 'APPLY_TRANSPORT': 'terraform'}, True),
                     ({'APPLY_OPERATION': 'verify-credential', 'APPLY_TRANSPORT': 'github-api'}, True),
                     ({'APPLY_OPERATION': 'apply', 'APPLY_TRANSPORT': 'github-api'}, False)]
            reviewed = {'APPLY_OPERATION': 'apply', 'APPLY_TRANSPORT': 'github-api',
                        'REVIEWED_RUN': '101', 'REVIEWED_ATTEMPT': '1', 'REVIEWED_DIGEST': 'b' * 64}
            cases.append((reviewed, True))
            for changes in [{'REVIEWED_RUN': '303'}, {'REVIEWED_RUN': '../101'}, {'REVIEWED_ATTEMPT': ''},
                            {'REVIEWED_DIGEST': 'b' * 63}, {'APPLY_TRANSPORT': 'terraform'},
                            {'APPLY_REPOSITORY': 'foreign/repository'}, {'APPLY_REF': 'refs/heads/other'}]:
                cases.append(({**reviewed, **changes}, False))
            for inputs, accepted in cases:
                with self.subTest(inputs=inputs):
                    result = subprocess.run(['bash', '-c', command], env={**environment, **inputs}, capture_output=True)
                    self.assertEqual(result.returncode == 0, accepted)
        self.assertEqual(workflow['jobs']['execution']['permissions'], {'contents': 'read', 'actions': 'read'})
