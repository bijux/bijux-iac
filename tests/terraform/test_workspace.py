from __future__ import annotations

import copy
import json
import os
from pathlib import Path
import tempfile
import unittest
import sys
from unittest.mock import patch

from scripts.inventory.repositories import ROOT, load_inventory
from scripts.terraform.render import render_payload
from scripts.terraform.workspace import MODULE_INPUTS, execution_environment, prepare_workspace, run_terraform, workspace_from_record


class TerraformWorkspaceTests(unittest.TestCase):
    def setUp(self):
        owner = ROOT / "artifacts/tests/terraform-workspace"
        owner.mkdir(parents=True, exist_ok=True)
        temporary = tempfile.TemporaryDirectory(dir=owner)
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.source = self.root / "infra/github/repository-rulesets"
        self.source.mkdir(parents=True)
        for name in MODULE_INPUTS:
            self.source.joinpath(name).write_bytes((ROOT / "infra/github/repository-rulesets" / name).read_bytes())
        self.inventory = load_inventory()

    def test_repeated_inventories_use_fresh_inputs_data_and_state(self):
        first = prepare_workspace(self.inventory, self.root)
        first.plan.write_bytes(b"old plan")
        first.directory.joinpath("terraform.tfstate").write_text('{"old":"state"}')
        first.directory.joinpath("stale.auto.tfvars.json").write_text('{"ruleset_repositories":[]}')
        first.directory.joinpath("stale.tf.json").write_text('{"resource":{}}')
        second_inventory = copy.deepcopy(self.inventory)
        second_inventory["repositories"] = [row for row in self.inventory["repositories"] if row["name"] == "bijux-canon"]
        self.source.joinpath("terraform.auto.tfvars.json").write_text(json.dumps(render_payload(second_inventory)))
        second = prepare_workspace(second_inventory, self.root)
        self.assertNotEqual(first.directory, second.directory)
        self.assertNotEqual(first.data_directory, second.data_directory)
        self.assertEqual({p.name for p in second.directory.iterdir()}, MODULE_INPUTS)
        self.assertFalse(second.plan.exists())
        self.assertFalse((second.directory / "terraform.tfstate").exists())
        variables = json.loads((second.directory / "terraform.auto.tfvars.json").read_text())
        self.assertEqual(variables["ruleset_repositories"], ["bijux-canon"])
        self.assertTrue((first.directory / "stale.auto.tfvars.json").exists())
        self.assertNotEqual(first.inputs["terraform.auto.tfvars.json"], second.inputs["terraform.auto.tfvars.json"])

    def test_effective_input_mutation_and_extra_overrides_refuse_before_execution(self):
        for name in ("unexpected.auto.tfvars", "unexpected.auto.tfvars.json", "override.tf", "unexpected.tf.json", "terraform.tfvars"):
            workspace = prepare_workspace(self.inventory, self.root)
            (workspace.directory / name).write_text("unexpected")
            with self.subTest(name=name), patch("scripts.terraform.workspace.subprocess.run") as run:
                with self.assertRaisesRegex(ValueError, "allowlisted"):
                    run_terraform(workspace, "plan")
                run.assert_not_called()
        workspace = prepare_workspace(self.inventory, self.root)
        (workspace.directory / "main.tf.json").write_text("changed")
        with self.assertRaisesRegex(ValueError, "differ"):
            workspace_from_record(workspace.record(self.root), self.root)

    def test_all_effective_inputs_are_bound_and_cache_files_do_not_change_the_binding(self):
        workspace = prepare_workspace(self.inventory, self.root)
        record = workspace.record(self.root)
        self.assertEqual(set(record["input_digests"]), MODULE_INPUTS)
        workspace.data_directory.joinpath("provider-cache").write_text("cache")
        workspace.directory.joinpath("terraform.tfstate").write_text("state")
        self.assertEqual(workspace_from_record(record, self.root).record(self.root), record)
        self.assertNotIn("provider-cache", str(record))

    def test_hard_linked_source_module_refuses_before_creating_execution(self):
        sibling = self.root / 'mutable-sibling'
        sibling.hardlink_to(self.source / 'variables.tf')
        sibling.write_bytes(sibling.read_bytes() + b'\n# sibling mutation\n')
        with self.assertRaisesRegex(ValueError, 'alias'):
            prepare_workspace(self.inventory, self.root)
        self.assertFalse((self.root / 'artifacts/terraform/runs').exists())

    def test_hard_linked_execution_module_refuses_before_terraform(self):
        workspace = prepare_workspace(self.inventory, self.root)
        sibling = self.root / 'mutable-sibling'
        sibling.hardlink_to(workspace.directory / 'variables.tf')
        with patch('scripts.terraform.workspace.subprocess.run') as run:
            with self.assertRaisesRegex(ValueError, 'alias'):
                run_terraform(workspace, 'plan')
            run.assert_not_called()
        sibling.write_bytes(sibling.read_bytes() + b'\n# sibling mutation\n')
        with self.assertRaisesRegex(ValueError, 'alias'):
            workspace.verify()

    def test_undeclared_environment_overrides_refuse_without_running_terraform(self):
        workspace = prepare_workspace(self.inventory, self.root)
        for name, value in (("TF_VAR_ruleset_repositories", "[]"), ("TF_CLI_ARGS_plan", "-var-file=other"),
                            ("TF_CLI_CONFIG_FILE", "/other/config"), ("TF_WORKSPACE", "other"),
                            ("TF_REATTACH_PROVIDERS", "{}"),
                            ("TF_PLUGIN_CACHE_MAY_BREAK_DEPENDENCY_LOCK_FILE", "true"),
                            ("TF_VAR_github_owner", "other")):
            with self.subTest(name=name), patch.dict(os.environ, {name: value}), \
                    patch("scripts.terraform.workspace.subprocess.run") as run:
                with self.assertRaises(ValueError):
                    run_terraform(workspace, "plan")
                run.assert_not_called()

    def test_anonymous_native_environment_keeps_inert_cli_configuration(self):
        from scripts.execution.gitlab_plan import anonymous_environment
        environment = anonymous_environment({"PATH": os.environ["PATH"]}, "http://127.0.0.1:1234/api/v3", self.root / "reader")
        workspace = prepare_workspace(self.inventory, self.root)
        with patch.dict(os.environ, environment, clear=True):
            admitted = execution_environment(workspace.data_directory)
        self.assertEqual(admitted["TF_CLI_CONFIG_FILE"], os.devnull)
        self.assertEqual(admitted["TF_DATA_DIR"], str(workspace.data_directory))
        self.assertEqual(admitted["TF_VAR_github_token"], "")

    def test_actual_provider_child_receives_only_declared_inputs(self):
        workspace = prepare_workspace(self.inventory, self.root)
        binary = self.root / 'bin'
        binary.mkdir()
        output = self.root / 'child-environment.json'
        executable = binary / 'terraform'
        executable.write_text('#!' + sys.executable + '\nimport os,json,pathlib\n'
                              + 'pathlib.Path(' + repr(str(output)) + ').write_text(json.dumps(dict(os.environ)))\n')
        executable.chmod(0o700)
        for mode in ('authenticated', 'anonymous'):
            parent = {'PATH': str(binary) + os.pathsep + os.environ['PATH'], 'HOME': str(self.root),
                      'TF_VAR_github_owner': 'bijux', 'TF_VAR_github_token': 'declared-test-token',
                      'BIJUX_UNRELATED_SENTINEL': 'private-job-value', 'GH_TOKEN': 'unrelated-gh-token',
                      'GITHUB_TOKEN': 'unrelated-github-token', 'TF_LOG': 'TRACE',
                      'TF_IN_AUTOMATION': 'false', 'TF_INPUT': 'true',
                      'GITHUB_BASE_URL': 'https://unrelated.invalid/'}
            if mode == 'anonymous':
                from scripts.execution.gitlab_plan import anonymous_environment
                parent.update(anonymous_environment(parent, 'http://127.0.0.1:1234/api/v3', self.root / 'reader'))
            with self.subTest(mode=mode), patch.dict(os.environ, parent, clear=True):
                run_terraform(workspace, 'version')
            observed = json.loads(output.read_bytes())
            for name in ('BIJUX_UNRELATED_SENTINEL', 'GH_TOKEN', 'GITHUB_TOKEN', 'TF_LOG'):
                self.assertNotIn(name, observed)
            self.assertEqual(observed['TF_VAR_github_owner'], 'bijux')
            self.assertEqual(observed['TF_VAR_github_token'], '' if mode == 'anonymous' else 'declared-test-token')
            self.assertEqual(observed['TF_DATA_DIR'], str(workspace.data_directory))
            self.assertEqual(observed['TF_CLI_CONFIG_FILE'], os.devnull)
            self.assertEqual(observed['TF_IN_AUTOMATION'], 'true')
            self.assertEqual(observed['TF_INPUT'], 'false')
            if mode == 'anonymous':
                self.assertEqual(observed['GITHUB_BASE_URL'], 'http://127.0.0.1:1234/api/v3/')
                self.assertEqual(observed['GITHUB_LEGACY_CLIENT'], 'false')
            else:
                self.assertNotIn('GITHUB_BASE_URL', observed)

    def test_anonymous_provider_route_cannot_receive_a_token_or_substitute_gateway(self):
        from scripts.execution.gitlab_plan import anonymous_environment
        workspace = prepare_workspace(self.inventory, self.root)
        base = anonymous_environment({'PATH': os.environ['PATH']}, 'http://127.0.0.1:1234/api/v3', self.root / 'reader')
        for changes in ({'TF_VAR_github_token': 'must-not-leave'}, {'GITHUB_BASE_URL': 'https://foreign.invalid/'},
                        {'GITHUB_LEGACY_CLIENT': 'true'}, {'BIJUX_GITHUB_READ_URL': 'http://127.0.0.1:1234/other'},
                        {'BIJUX_GITHUB_READ_URL': 'https://foreign.invalid/api/v3'}):
            with self.subTest(changes=changes), patch.dict(os.environ, {**base, **changes}, clear=True), \
                    patch('scripts.terraform.workspace.subprocess.run') as process:
                with self.assertRaisesRegex(ValueError, 'loopback gateway'):
                    run_terraform(workspace, 'plan')
                process.assert_not_called()

    def test_source_extra_inputs_symlinks_and_mismatched_inventory_are_refused(self):
        extra = self.source / "other.auto.tfvars.json"
        extra.write_text("{}")
        with self.assertRaises(ValueError):
            prepare_workspace(self.inventory, self.root)
        extra.unlink()
        original = self.source / "main.tf.json"
        saved = original.read_bytes()
        original.unlink()
        original.symlink_to(ROOT / "infra/github/repository-rulesets/main.tf.json")
        with self.assertRaises(ValueError):
            prepare_workspace(self.inventory, self.root)
        original.unlink()
        original.write_bytes(saved)
        self.source.joinpath("terraform.auto.tfvars.json").write_text("{}")
        with self.assertRaisesRegex(ValueError, "inventory"):
            prepare_workspace(self.inventory, self.root)

    def test_receipt_paths_cannot_escape_or_mix_executions(self):
        first = prepare_workspace(self.inventory, self.root)
        second = prepare_workspace(self.inventory, self.root)
        for replacement in ("../outside", str(first.directory), "infra/github/repository-rulesets"):
            record = first.record(self.root)
            record["directory"] = replacement
            with self.subTest(path=replacement), self.assertRaises(ValueError):
                workspace_from_record(record, self.root)
        record = first.record(self.root)
        record["data_directory"] = second.record(self.root)["data_directory"]
        with self.assertRaisesRegex(ValueError, "same execution"):
            workspace_from_record(record, self.root)


if __name__ == "__main__":
    unittest.main()
