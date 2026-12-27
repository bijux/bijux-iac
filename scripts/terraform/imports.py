#!/usr/bin/env python3
"""Import verified live rulesets into the isolated Terraform working state."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess

from scripts.inventory.roles import github_development_inventory
from scripts.github.audit import RULESET_NAME
from scripts.github.api import list_rulesets
from scripts.terraform.render import render_payload
from scripts.inventory.repositories import ROOT, unique_keys, validated_inventory, validate_owner
from scripts.terraform.workspace import TerraformWorkspace, execution_environment, workspace_from_record


def discover_ruleset(repository: str) -> int | None:
    matches = [rule for rule in list_rulesets(repository)
               if rule["target"] == "branch" and rule["name"] in {RULESET_NAME, "main-pr-only-admin-bypass"}]
    if len(matches) > 1:
        raise ValueError(f"{repository}: ambiguous managed ruleset discovery")
    return matches[0]["id"] if matches else None


def discover_all(inventory: dict, *, transition=None) -> dict[str, int | None]:
    # Complete authoritative discovery before importing anything. A failed lookup
    # must never leave a partial discovery mistaken for permission to create.
    return {repository["name"]: discover_ruleset(repository["name"])
            for repository in github_development_inventory(inventory, transition=transition)["repositories"]}


def import_rulesets(inventory: dict, workspace: TerraformWorkspace, *, transition=None) -> None:
    validate_owner(os.environ.get("TF_VAR_github_owner", "bijux"))
    workspace.verify()
    committed = ROOT / "infra/github/repository-rulesets/terraform.auto.tfvars.json"
    expected = render_payload(inventory, transition=transition)
    if (json.loads(committed.read_text()) != render_payload(inventory)
            or json.loads((workspace.directory / committed.name).read_text()) != expected):
        raise SystemExit("import requires validated, identical governed and working Terraform inputs")
    discovery = discover_all(inventory, transition=transition)
    log_dir = workspace.directory.parent / "imports"
    log_dir.mkdir(parents=True, exist_ok=True)
    (log_dir / "discovery.json").write_text(json.dumps(discovery, indent=2) + "\n")
    environment = execution_environment(workspace.data_directory)
    for repository, identifier in discovery.items():
        if identifier is None:
            print(f"{repository}: authoritative lookup verified absence")
            continue
        with (log_dir / f"{repository}.log").open("w") as log:
            workspace.verify()
            subprocess.run([
                "terraform", f"-chdir={workspace.directory}", "import", "-input=false",
                f'github_repository_ruleset.main["{repository}"]', f"{repository}:{identifier}",
            ], env=environment, stdout=log, stderr=subprocess.STDOUT, check=True)
        print(f"{repository}: imported ruleset {identifier}")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True, help="prepared context.json from Terraform initialization")
    parser.add_argument("--transition", type=Path, help="import custody for an explicit prospective read-only projection")
    arguments = parser.parse_args()
    transition = None
    if arguments.transition:
        from scripts.inventory.foundation_transition import load_transition, transition_view
        transition = transition_view(load_transition(arguments.transition))
    context = json.loads(arguments.workspace.read_text(), object_pairs_hook=unique_keys)
    import_rulesets(validated_inventory(), workspace_from_record(context), transition=transition)
