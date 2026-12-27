#!/usr/bin/env python3
"""Read-only preflight and application of its exact accepted-main inputs."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess

from scripts.github.audit import audit, compare_settings
from scripts.github.api import gh_api_json, list_rulesets
from scripts.github.checks import require_producers
from scripts.github.settings import apply_settings
from scripts.github.rulesets import require_ruleset_snapshot, ruleset_snapshot
from scripts.github.ruleset_transport import API_VERSION, api_plan, apply_api_operation
from scripts.terraform.imports import import_rulesets
from scripts.terraform.workspace import (
    TerraformWorkspace, prepare_workspace, run_terraform, workspace_from_record,
)
from scripts.terraform.plans import require_representable_rulesets, validate_ruleset_plan
from scripts.inventory.repositories import ROOT, validated_inventory, merged_repository_settings, validate_owner
from scripts.inventory.authority import validated_authority
from scripts.inventory.roles import github_development_inventory, GITLAB_DEVELOPMENT_REPOSITORIES

ARTIFACTS = ROOT / "artifacts/governance"
RECEIPT = ARTIFACTS / "receipt.json"
API_PLAN = ARTIFACTS / "rulesets.json"
TERRAFORM_VERSION = "1.16.5"


def write_receipt(receipt: dict) -> None:
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    RECEIPT.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n")


def input_digests() -> dict[str, str]:
    paths = [ROOT / "inventory/repositories.json", ROOT / "inventory/repository-authority.json", ROOT / "inventory/authority-governance.json", ROOT / "Makefile", ROOT / "makes/root.mk",
             ROOT / ".github/standards/bijux-std.sha"]
    for directory in ("scripts", "infra/github/repository-rulesets", ".github/workflows"):
        paths.extend(p for p in (ROOT / directory).rglob("*") if p.is_file() and ".terraform" not in p.parts)
    return {p.relative_to(ROOT).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(set(paths))}


def git_head() -> str:
    return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()


def require_main(repository: str, event: str, ref: str, sha: str) -> None:
    if repository != "bijux/bijux-iac" or event != "workflow_dispatch" or ref != "refs/heads/main":
        raise ValueError("privileged governance requires manual dispatch on bijux/bijux-iac main")
    accepted = gh_api_json("repos/bijux/bijux-iac/commits/main")
    if not isinstance(accepted, dict) or accepted.get("sha") != sha or git_head() != sha:
        raise ValueError("application inputs must be the current accepted main commit")


def require_accepted_main() -> None:
    require_main(os.environ.get("GITHUB_REPOSITORY", ""), os.environ.get("GITHUB_EVENT_NAME", ""),
                 os.environ.get("GITHUB_REF", ""), os.environ.get("GITHUB_SHA", ""))
    if subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT, text=True).strip():
        raise ValueError("application requires a clean accepted checkout")


def require_governance_main() -> None:
    """Keep historical GitHub application outside GitLab-owned mirror policy."""
    if os.environ.get("BIJUX_GITHUB_READ_URL"):
        raise ValueError("anonymous transport cannot authorize privileged governance")
    authority = validated_authority()
    blocked = sorted(row['name'] for row in authority['repositories']
                     if row['name'] in GITLAB_DEVELOPMENT_REPOSITORIES
                     or row['authority']['current']['host'] == 'gitlab.com')
    if blocked:
        raise ValueError('privileged GitHub governance is blocked for GitLab-owned mirrors: '
                         + ', '.join(blocked))
    validated_inventory()
    require_accepted_main()


def terraform(*arguments: str, workspace: TerraformWorkspace, capture: bool = False) -> str:
    return run_terraform(workspace, *arguments, capture=capture)


def settings_plan(inventory: dict, *, require_complete: bool = True) -> dict:
    changes = {}
    for repository in github_development_inventory(inventory)["repositories"]:
        name = repository["name"]
        live = gh_api_json(f"repos/bijux/{name}")
        if not isinstance(live, dict) or live.get("full_name") != f"bijux/{name}" or live.get("default_branch") != "main":
            raise ValueError(f"{name}: repository identity/default branch could not be verified")
        expected = merged_repository_settings(inventory, repository)
        unavailable = [key for key in expected if key not in live]
        if (require_complete and unavailable) or any(type(live[key]) is not type(value) for key, value in expected.items() if key in live):
            raise ValueError(f"{name}: incomplete or malformed live settings")
        changes[name] = {"before": {key: live[key] for key in expected if key in live}, "after": expected}
        if unavailable:
            changes[name]["unavailable_to_reader"] = unavailable
    return changes


def verify_credential() -> dict:
    """Observe required administrative visibility without probing a write API."""
    require_governance_main()
    inventory = validated_inventory()
    settings_plan(inventory)
    access, errors = [], []
    for repository in github_development_inventory(inventory)["repositories"]:
        name = repository["name"]
        try:
            rulesets = [rule for rule in list_rulesets(name) if rule["name"] == "main-branch-protection"]
            if len(rulesets) != 1:
                raise ValueError("exactly one managed ruleset is needed to verify administrator visibility")
            detail = gh_api_json(f"repos/bijux/{name}/rulesets/{rulesets[0]['id']}")
            # GitHub returns bypass actors only to callers with ruleset write
            # permission. Their presence verifies scoped administrative visibility;
            # policy contents are evaluated separately by the complete live audit.
            if not isinstance(detail, dict) or not isinstance(detail.get("bypass_actors"), list):
                raise ValueError("ruleset administration visibility is unavailable")
            checks = gh_api_json(f"repos/bijux/{name}/commits/main/check-runs?per_page=1")
            prs = gh_api_json(f"repos/bijux/{name}/pulls?state=closed&base=main&per_page=1")
            if not isinstance(checks, dict) or not isinstance(checks.get("check_runs"), list) or not isinstance(prs, list):
                raise ValueError("check-run or pull-request reads could not be verified")
            access.append({"repository": name, "administration_visible": True, "check_and_pr_reads": True})
        except (ValueError, subprocess.CalledProcessError) as error:
            errors.append(f"{name}: {error}")
    receipt = {"status": "credential-verification-failed" if errors else "credential-verified",
               "commit": git_head(), "input_digests": input_digests(),
               "credential_access": access, "errors": errors, "remote_writes": False}
    write_receipt(receipt)
    if errors:
        raise ValueError("\n".join(errors))
    return receipt


def preflight(privileged: bool, transport: str = "terraform") -> dict:
    if transport not in {"terraform", "github-api"} or transport == "github-api" and not privileged:
        raise ValueError("API ruleset transport requires a protected accepted-main preflight")
    if transport == "github-api":
        return api_preflight()
    validate_owner(os.environ.get("TF_VAR_github_owner", "bijux"))
    if privileged:
        require_governance_main()
    inventory = validated_inventory()
    producers = require_producers(inventory) if privileged else None
    version = json.loads(subprocess.check_output(["terraform", "version", "-json"], text=True))
    if version.get("terraform_version") != TERRAFORM_VERSION:
        raise ValueError(f"Terraform must be {TERRAFORM_VERSION}")
    receipt = {"status": "preflight", "commit": git_head(), "privileged": privileged,
               "remote_writes": False,
               "input_digests": input_digests(), "tools": {"terraform": TERRAFORM_VERSION, "github_provider": "6.13.0"},
               "settings": settings_plan(inventory, require_complete=privileged),
               "authority_roles": {"github_development": [r["name"] for r in github_development_inventory(inventory)["repositories"]],
                                   "gitlab_development": sorted(GITLAB_DEVELOPMENT_REPOSITORIES)},
               "completed": [], "outstanding": []}
    if producers is not None:
        receipt["producer_evidence"] = producers
        receipt["ruleset_before_images"] = ruleset_snapshot(inventory)
    write_receipt(receipt)
    subprocess.run(["make", "contract-tests"], cwd=ROOT, check=True)
    workspace = prepare_workspace(inventory)
    receipt["terraform_workspace"] = workspace.record()
    write_receipt(receipt)
    terraform("init", "-backend=false", "-input=false", "-lockfile=readonly", workspace=workspace)
    terraform("validate", workspace=workspace)
    if privileged:
        schema = json.loads(terraform("providers", "schema", "-json", capture=True, workspace=workspace))
        require_representable_rulesets(receipt["ruleset_before_images"], schema)
        receipt["provider_schema_digest"] = hashlib.sha256(json.dumps(schema, sort_keys=True).encode()).hexdigest()
    import_rulesets(inventory, workspace)
    terraform("plan", "-input=false", f"-out={workspace.plan}", workspace=workspace)
    plan = json.loads(terraform("show", "-json", str(workspace.plan), capture=True, workspace=workspace))
    changes = plan.get("resource_changes", [])
    validate_ruleset_plan(plan, inventory)
    if privileged:
        require_ruleset_snapshot(inventory, receipt["ruleset_before_images"])
    # Terraform JSON and binary plans contain sensitive variable values. Retain
    # only reviewable action summaries in the uploaded receipt; never tokens.
    fields = {"name", "repository", "target", "enforcement", "conditions", "rules", "bypass_actors"}
    receipt["ruleset_plan"] = [{
        "address": c["address"], "actions": c["change"]["actions"],
        "before": {key: value for key, value in (c["change"].get("before") or {}).items() if key in fields},
        "after": {key: value for key, value in (c["change"].get("after") or {}).items() if key in fields},
    } for c in changes if c.get("mode") == "managed"]
    receipt["plan_digest"] = hashlib.sha256(workspace.plan.read_bytes()).hexdigest()
    receipt["status"] = "planned"
    write_receipt(receipt)
    return receipt


def api_preflight() -> dict:
    """Plan only check additions and the retained selector, with full API custody."""
    validate_owner(os.environ.get("TF_VAR_github_owner", "bijux"))
    require_governance_main()
    inventory = validated_inventory()
    producers = require_producers(inventory)
    receipt = {"status": "preflight", "commit": git_head(), "privileged": True,
               "remote_writes": False, "transport": "github-api", "api_version": API_VERSION,
               "input_digests": input_digests(), "settings": settings_plan(inventory),
               "producer_evidence": producers, "ruleset_before_images": ruleset_snapshot(inventory),
               "completed": [], "outstanding": []}
    write_receipt(receipt)
    if any(compare_settings(name, settings["after"], settings["before"])
           for name, settings in receipt["settings"].items()):
        raise ValueError("API check-only plan refuses unrelated repository settings drift")
    subprocess.run(["make", "contract-tests"], cwd=ROOT, check=True)
    operations = api_plan(inventory, receipt["ruleset_before_images"])
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    API_PLAN.write_text(json.dumps(operations, indent=2, sort_keys=True, allow_nan=False) + "\n")
    require_ruleset_snapshot(inventory, receipt["ruleset_before_images"])
    receipt.update(status="planned", ruleset_plan=operations,
                   plan_digest=hashlib.sha256(API_PLAN.read_bytes()).hexdigest())
    write_receipt(receipt)
    return receipt


def verify_receipt(receipt: dict) -> None:
    if receipt.get("status") != "planned" or receipt.get("privileged") is not True:
        raise ValueError("application requires a successful privileged preflight")
    if receipt.get("commit") != git_head() or receipt.get("input_digests") != input_digests():
        raise ValueError("preflight inputs changed; re-plan accepted main")
    if receipt.get("transport") == "github-api":
        expected = api_plan(validated_inventory(), receipt.get("ruleset_before_images"))
        if (receipt.get("api_version") != API_VERSION or receipt.get("ruleset_plan") != expected
                or json.loads(API_PLAN.read_text()) != expected):
            raise ValueError("API saved plan differs from its complete inventory-bound before-images")
        plan_bytes = API_PLAN.read_bytes()
    elif receipt.get("transport", "terraform") == "terraform":
        workspace = workspace_from_record(receipt.get("terraform_workspace"))
        plan_bytes = workspace.plan.read_bytes()
    else:
        raise ValueError("unknown ruleset transport")
    if receipt.get("plan_digest") != hashlib.sha256(plan_bytes).hexdigest():
        raise ValueError("saved plan changed; re-plan accepted main")


def apply(receipt: dict) -> None:
    require_governance_main()
    verify_receipt(receipt)
    inventory = validated_inventory()
    current = settings_plan(inventory)
    if current != receipt["settings"]:
        raise ValueError("live settings changed after planning; repeat preflight")
    require_ruleset_snapshot(inventory, receipt.get("ruleset_before_images"))
    receipt["outstanding"] = [f"settings:{name}" for name, settings in current.items()
                              if compare_settings(name, settings["after"], settings["before"])] + [
                                  f"ruleset:{repository['name']}" for repository in github_development_inventory(inventory)["repositories"]
                              ] + ["audit:family"]
    receipt["status"] = "applying"
    # A write-capable operation may partially succeed; the operation ledger and
    # post-apply audit establish the outcome rather than a preflight no-write flag.
    receipt.pop("remote_writes", None)
    write_receipt(receipt)
    try:
        for operation in list(receipt["outstanding"]):
            if not operation.startswith("settings:"):
                continue
            name = operation.split(":", 1)[1]
            apply_settings("bijux", name, current[name]["after"])
            receipt["completed"].append(operation)
            receipt["outstanding"].remove(operation)
            write_receipt(receipt)
        # Settings writes can take time. Re-read the bound rulesets immediately
        # before the ruleset transport as well, retaining partial operations on refusal.
        require_ruleset_snapshot(inventory, receipt["ruleset_before_images"])
        if receipt.get("transport") == "github-api":
            for operation in receipt["ruleset_plan"]:
                apply_api_operation(operation)
                name = f"ruleset:{operation['repository']}"
                receipt["completed"].append(name)
                receipt["outstanding"].remove(name)
                write_receipt(receipt)
        else:
            workspace = workspace_from_record(receipt.get("terraform_workspace"))
            if hashlib.sha256(workspace.plan.read_bytes()).hexdigest() != receipt["plan_digest"]:
                raise ValueError("saved plan changed immediately before application")
            terraform("apply", "-input=false", str(workspace.plan), workspace=workspace)
        receipt["status"] = "applied"
    except Exception as error:
        receipt["status"] = "failed"
        receipt["error"] = str(error)
        raise
    finally:
        try:
            errors = audit(inventory)
            receipt["audit"] = errors
            for repository in github_development_inventory(inventory)["repositories"]:
                operation = f"ruleset:{repository['name']}"
                if (receipt.get("transport") != "github-api" and operation in receipt["outstanding"]
                        and not any(error.startswith(repository['name'] + ":") for error in errors)):
                    receipt["completed"].append(operation)
                    receipt["outstanding"].remove(operation)
            if not errors:
                receipt["completed"].append("audit:family")
                receipt["outstanding"].remove("audit:family")
            elif receipt["status"] != "failed":
                receipt["status"] = "failed"
                receipt["error"] = "post-apply family audit found drift"
        except Exception as error:
            receipt["status"] = "failed"
            receipt["audit_error"] = str(error)
        write_receipt(receipt)
    if receipt["status"] != "applied":
        raise ValueError("application did not converge; inspect the operation receipt")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("operation", choices=["plan", "verify-credential", "preflight", "apply"])
    parser.add_argument("--transport", choices=["terraform", "github-api"], default="terraform")
    args = parser.parse_args()
    if args.operation == "apply":
        apply(json.loads(RECEIPT.read_text()))
    else:
        write_receipt({"status": "preflight", "commit": git_head(),
                       "input_digests": input_digests(), "remote_writes": False})
        for plan in (API_PLAN,):
            if plan.exists():
                plan.unlink()
        try:
            if args.operation == "verify-credential":
                verify_credential()
            else:
                if args.transport == "terraform":
                    preflight(args.operation == "preflight")
                else:
                    preflight(args.operation == "preflight", args.transport)
        except Exception as error:
            receipt = json.loads(RECEIPT.read_text())
            receipt.update(status="credential-verification-failed" if args.operation == "verify-credential" else "preflight-failed", error=str(error))
            write_receipt(receipt)
            raise


if __name__ == "__main__":
    main()
