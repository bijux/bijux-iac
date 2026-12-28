"""Actual preflight refuses independently drifting tool pins before planned receipts."""
import copy
from contextlib import ExitStack
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from scripts.execution import application
from scripts.inventory.repositories import ROOT, load_inventory
from scripts.terraform import installer
from tests.terraform.plan_fixtures import plan

ADDRESS = 'registry.terraform.io/integrations/github'


class ToolVersionTests(unittest.TestCase):
    def setUp(self):
        parent = ROOT / 'artifacts/tests/tool-versions'
        parent.mkdir(parents=True, exist_ok=True)
        temporary = tempfile.TemporaryDirectory(dir=parent)
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        for name in ['scripts/terraform/cli-release.json',
                     'infra/github/repository-rulesets/versions.tf',
                     'infra/github/repository-rulesets/.terraform.lock.hcl']:
            target = self.root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes((ROOT / name).read_bytes())
        self.actual = {'terraform_version': installer.VERSION, 'provider_selections': {ADDRESS: '6.13.0'}}

    def run_preflight(self, expected_success):
        records = []
        inventory = load_inventory()
        export = plan(inventory)
        module = self.root / 'infra/github/repository-rulesets'
        plan_path = self.root / 'governance.tfplan'
        plan_path.write_bytes(b'controlled binary plan')
        workspace = SimpleNamespace(directory=module, plan=plan_path, record=lambda: {'schema': 1})
        def terraform(*arguments, **keywords):
            return json.dumps(self.actual if arguments[0] == 'version' else export if arguments[0] == 'show' else {})
        with ExitStack() as stack:
            for name, value in [('ROOT', self.root), ('validated_inventory', lambda: inventory),
                                ('git_head', lambda: 'a' * 40), ('input_digests', lambda: {'input': 'digest'}),
                                ('settings_plan', lambda *args, **kwargs: {}),
                                ('prepare_workspace', lambda *args, **kwargs: workspace),
                                ('write_receipt', lambda value: records.append(copy.deepcopy(value))),
                                ('terraform', terraform), ('import_rulesets', lambda *args: None)]:
                stack.enter_context(patch.object(application, name, value))
            stack.enter_context(patch.object(application.subprocess, 'check_output', return_value=json.dumps(self.actual)))
            commands = stack.enter_context(patch.object(application.subprocess, 'run'))
            writes = stack.enter_context(patch.object(application, 'apply_settings'))
            if expected_success:
                receipt = application.preflight(False)
                self.assertEqual(receipt['status'], 'planned')
                self.assertEqual(receipt['tools'], {'terraform': self.actual['terraform_version'],
                                                    'github_provider': self.actual['provider_selections'][ADDRESS]})
            else:
                with self.assertRaises(ValueError):
                    application.preflight(False)
                self.assertFalse(any(record['status'] == 'planned' for record in records))
            writes.assert_not_called()
        return commands

    def test_actual_versions_match_all_three_owned_pins(self):
        self.run_preflight(True)

    def test_each_independently_changed_owned_pin_refuses(self):
        for name, old, new in [('scripts/terraform/cli-release.json', '1.16.5', '1.16.6'),
                               ('infra/github/repository-rulesets/versions.tf', '1.16.5', '1.16.6'),
                               ('infra/github/repository-rulesets/versions.tf', '6.13.0', '6.14.0'),
                               ('infra/github/repository-rulesets/.terraform.lock.hcl', '6.13.0', '6.14.0')]:
            with self.subTest(name=name, old=old):
                path = self.root / name
                original = path.read_text()
                path.write_text(original.replace(old, new))
                self.run_preflight(False)
                path.write_text(original)

    def test_installer_version_disagreement_refuses(self):
        with patch.object(installer, 'VERSION', '1.16.6'):
            self.run_preflight(False)

    def test_wrong_actual_cli_version_refuses(self):
        self.actual['terraform_version'] = '1.16.6'
        self.run_preflight(False)

    def test_wrong_missing_or_extra_actual_provider_refuses(self):
        for providers in [{}, {ADDRESS: '6.14.0'}, {ADDRESS: '6.13.0', 'registry.terraform.io/other/provider': '1.0.0'}]:
            with self.subTest(providers=providers):
                self.actual['provider_selections'] = providers
                self.run_preflight(False)

    def test_agreed_provider_update_is_reported_from_observation_not_literal(self):
        for name in ['versions.tf', '.terraform.lock.hcl']:
            path = self.root / 'infra/github/repository-rulesets' / name
            path.write_text(path.read_text().replace('6.13.0', '6.14.0'))
        self.actual['provider_selections'][ADDRESS] = '6.14.0'
        self.run_preflight(True)
