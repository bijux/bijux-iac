"""Prepare and verify isolated Terraform inputs for one governed execution."""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import urllib.parse

from scripts.inventory.repositories import ROOT, unique_keys, validated_inventory
from scripts.io.source import source_bytes
from scripts.terraform.render import render_payload

MODULE_INPUTS = frozenset({
    "main.tf.json", "providers.tf", "variables.tf", "versions.tf", "outputs.tf",
    ".terraform.lock.hcl", "terraform.auto.tfvars.json",
})


def effective_input(path: Path) -> bool:
    return path.name == ".terraform.lock.hcl" or path.name.endswith((".tf", ".tf.json", ".tfvars", ".tfvars.json"))


def input_hashes(directory: Path) -> dict[str, str]:
    inputs = {path.name: path for path in directory.iterdir() if effective_input(path)}
    if set(inputs) != MODULE_INPUTS:
        raise ValueError("Terraform module must contain exactly the allowlisted effective inputs")
    if any(path.is_symlink() or not path.is_file() for path in inputs.values()):
        raise ValueError("Terraform inputs must be regular files without aliases")
    return {name: hashlib.sha256(source_bytes(inputs[name])).hexdigest() for name in sorted(inputs)}


def execution_environment(data_directory: Path) -> dict[str, str]:
    if os.environ.get("TF_VAR_github_owner", "bijux") != "bijux":
        raise ValueError("Terraform execution owner must be bijux")
    unexpected = [name for name in os.environ if name.startswith("TF_CLI_ARGS")
                  or name.startswith("TF_VAR_") and name not in {"TF_VAR_github_owner", "TF_VAR_github_token"}
                  or name == "TF_CLI_CONFIG_FILE" and os.environ[name] != os.devnull
                  or name in {"TF_WORKSPACE", "TF_REATTACH_PROVIDERS", "TF_PLUGIN_CACHE_MAY_BREAK_DEPENDENCY_LOCK_FILE"}]
    if unexpected:
        raise ValueError("Terraform execution refuses undeclared input overrides: " + ", ".join(sorted(unexpected)))
    environment = {name: os.environ[name] for name in
                   ('PATH', 'HOME', 'TMPDIR', 'TMP', 'TEMP', 'LANG', 'LC_ALL', 'SYSTEMROOT')
                   if name in os.environ}
    environment.update(TF_DATA_DIR=str(data_directory), TF_CLI_CONFIG_FILE=os.devnull,
                       TF_IN_AUTOMATION='true', TF_INPUT='false', TF_VAR_github_owner='bijux',
                       TF_VAR_github_token=os.environ.get('TF_VAR_github_token', ''))
    gateway = os.environ.get('BIJUX_GITHUB_READ_URL')
    if gateway:
        parsed = urllib.parse.urlsplit(gateway)
        if (parsed.scheme != 'http' or parsed.hostname != '127.0.0.1' or not parsed.port
                or parsed.username or parsed.password or parsed.path != '/api/v3'
                or parsed.query or parsed.fragment or environment['TF_VAR_github_token']
                or os.environ.get('GITHUB_BASE_URL') != gateway + '/'
                or os.environ.get('GITHUB_LEGACY_CLIENT') != 'false'):
            raise ValueError('anonymous Terraform requires the explicit credential-free loopback gateway')
        environment.update(GITHUB_BASE_URL=gateway + '/', GITHUB_LEGACY_CLIENT='false')
    return environment


@dataclass(frozen=True)
class TerraformWorkspace:
    directory: Path
    data_directory: Path
    inputs: dict[str, str]
    transition: bytes | None = None

    @property
    def plan(self) -> Path:
        return self.directory / "governance.tfplan"

    def verify(self) -> None:
        if input_hashes(self.directory) != self.inputs:
            raise ValueError("Terraform working inputs differ from the prepared execution")
        execution_environment(self.data_directory)
        if self.transition is not None:
            from scripts.inventory.foundation_transition import transition_view, require_view
            view = require_view(transition_view(json.loads(self.transition, object_pairs_hook=unique_keys)))
            if json.loads((self.directory / 'terraform.auto.tfvars.json').read_bytes()) != render_payload(validated_inventory(), transition=view):
                raise ValueError('staged Terraform inputs differ from the exact authority projection')

    def record(self, repository_root: Path = ROOT) -> dict:
        record = {"schema": 1, "directory": self.directory.relative_to(repository_root).as_posix(),
                "data_directory": self.data_directory.relative_to(repository_root).as_posix(),
                "input_digests": dict(self.inputs)}
        if self.transition is not None:
            record.update(schema=2, transition=json.loads(self.transition))
        return record


def workspace_from_record(record: dict, repository_root: Path = ROOT) -> TerraformWorkspace:
    if (not isinstance(record, dict) or type(record.get('schema')) is not int or record['schema'] not in {1, 2}
            or set(record) != ({"schema", "directory", "data_directory", "input_digests"}
                               | ({'transition'} if record['schema'] == 2 else set()))):
        raise ValueError("Terraform workspace receipt is malformed or unsupported")
    root = repository_root.resolve()
    paths = []
    for key in ("directory", "data_directory"):
        relative = record[key]
        if not isinstance(relative, str):
            raise ValueError("Terraform workspace paths must be repository relative")
        path = root / relative
        if (Path(relative).is_absolute() or ".." in Path(relative).parts
                or path.resolve() != path or not path.is_dir()
                or not path.is_relative_to(root / "artifacts/terraform/runs")):
            raise ValueError("Terraform workspace is outside the owned execution boundary")
        paths.append(path)
    directory, data = paths
    if directory.name != "module" or data.name != "data" or directory.parent != data.parent:
        raise ValueError("Terraform module and provider data must belong to the same execution")
    transition = None
    if record['schema'] == 2:
        from scripts.inventory.foundation_transition import transition_view, require_view
        transition = require_view(transition_view(record['transition'])).document
    workspace = TerraformWorkspace(directory, data, record["input_digests"], transition)
    workspace.verify()
    return workspace


def prepare_workspace(inventory: dict, repository_root: Path = ROOT, *, transition=None) -> TerraformWorkspace:
    root = repository_root.resolve()
    source = root / "infra/github/repository-rulesets"
    source_hashes = input_hashes(source)
    from scripts.terraform.protection import module_configuration
    if (source / 'main.tf.json').read_text() != json.dumps(module_configuration(), indent=2) + '\n':
        raise ValueError('Terraform protection module differs from its owned policy')
    variables = json.loads((source / "terraform.auto.tfvars.json").read_text(), object_pairs_hook=unique_keys)
    if variables != render_payload(inventory):
        raise ValueError("Terraform variables differ from the accepted repository inventory")
    runs = root / "artifacts/terraform/runs"
    if runs.resolve() != runs:
        raise ValueError("Terraform execution boundary must not contain path aliases")
    runs.mkdir(parents=True, exist_ok=True)
    execution = Path(tempfile.mkdtemp(prefix="governance-", dir=runs))
    directory, data = execution / "module", execution / "data"
    directory.mkdir()
    data.mkdir()
    for name in sorted(MODULE_INPUTS):
        shutil.copyfile(source / name, directory / name)
    binding = None
    if transition is not None:
        from scripts.inventory.foundation_transition import require_view
        view = require_view(transition)
        (directory / 'terraform.auto.tfvars.json').write_text(json.dumps(render_payload(inventory, transition=view), indent=2) + '\n')
        binding = view.document
        source_hashes = input_hashes(directory)
    workspace = TerraformWorkspace(directory, data, source_hashes, binding)
    workspace.verify()
    (execution / "context.json").write_text(json.dumps(workspace.record(root), indent=2) + "\n")
    return workspace


def run_terraform(workspace: TerraformWorkspace, *arguments: str, capture: bool = False) -> str:
    workspace.verify()
    result = subprocess.run(["terraform", f"-chdir={workspace.directory}", *arguments],
                            env=execution_environment(workspace.data_directory), check=True,
                            text=True, stdout=subprocess.PIPE if capture else None)
    return result.stdout if capture else ""


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=["prepare", "init", "validate"])
    parser.add_argument("--transition", type=Path, help="prepare an explicit read-only staged projection")
    args = parser.parse_args()
    transition = None
    if args.transition:
        from scripts.inventory.foundation_transition import load_transition, transition_view
        transition = transition_view(load_transition(args.transition))
    workspace = prepare_workspace(validated_inventory(), transition=transition)
    if args.operation in {"init", "validate"}:
        run_terraform(workspace, "init", "-backend=false", "-input=false", "-lockfile=readonly")
    if args.operation == "validate":
        run_terraform(workspace, "validate")
    print(workspace.directory.parent / "context.json")


if __name__ == "__main__":
    main()
