#!/usr/bin/env python3
"""Read-only preflight and application of its exact accepted-main inputs."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess

from scripts.execution.receipts import persist_receipt, require_sequence_capacity
from scripts.execution.decision_binding import bind_review, require_review_current
from scripts.execution.workflow_review import read_review_artifact
from scripts.execution.receipt_outcomes import prepare_outcomes, record_intent, record_convergence, record_failure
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
from scripts.terraform.plans import require_representable_rulesets, validate_ruleset_plan, load_ruleset_plan
from scripts.inventory.repositories import ROOT, validated_inventory, merged_repository_settings, validate_owner
from scripts.github.identity import require_repository_identity
from scripts.inventory.authority import validated_authority
from scripts.inventory.roles import github_development_inventory, GITLAB_DEVELOPMENT_REPOSITORIES
from scripts.terraform import installer, toolchain

ARTIFACTS = ROOT / "artifacts/governance"
RECEIPT = ARTIFACTS / "receipt.json"
API_PLAN = ARTIFACTS / "rulesets.json"
TERRAFORM_VERSION = installer.VERSION


def write_receipt(receipt: dict) -> None:
    persist_receipt(RECEIPT, receipt)


def input_digests() -> dict[str, str]:
    from scripts.execution.inputs import local
    return local(ROOT)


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


def repository_settings_snapshot(inventory: dict, repository: dict, *, require_complete: bool = True) -> dict:
    name = repository["name"]
    live = gh_api_json(f"repos/bijux/{name}")
    identity = require_repository_identity(name, live)
    expected = merged_repository_settings(inventory, repository)
    unavailable = [key for key in expected if key not in live]
    if (require_complete and unavailable) or any(type(live[key]) is not type(value) for key, value in expected.items() if key in live):
        raise ValueError(f"{name}: incomplete or malformed live settings")
    snapshot = {"repository_identity": identity,
                "before": {key: live[key] for key in expected if key in live}, "after": expected}
    if unavailable:
        snapshot["unavailable_to_reader"] = unavailable
    return snapshot


def settings_plan(inventory: dict, *, require_complete: bool = True, transition=None) -> dict:
    return {repository["name"]: repository_settings_snapshot(inventory, repository, require_complete=require_complete)
            for repository in github_development_inventory(inventory, transition=transition)["repositories"]}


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
    expected_tools = toolchain.declared(ROOT)
    version = json.loads(subprocess.check_output(["terraform", "version", "-json"], text=True))
    toolchain.require_cli(version, expected_tools)
    receipt = {"status": "preflight", "commit": git_head(), "privileged": privileged,
               "remote_writes": False,
               "input_digests": input_digests(), "tools": {"terraform": version['terraform_version']},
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
    receipt['tools'] = toolchain.observed(
        json.loads(terraform('version', '-json', capture=True, workspace=workspace)), expected_tools)
    terraform("validate", workspace=workspace)
    if privileged:
        schema = json.loads(terraform("providers", "schema", "-json", capture=True, workspace=workspace))
        require_representable_rulesets(receipt["ruleset_before_images"], schema)
        receipt["provider_schema_digest"] = hashlib.sha256(json.dumps(schema, sort_keys=True).encode()).hexdigest()
    import_rulesets(inventory, workspace)
    terraform("plan", "-input=false", f"-out={workspace.plan}", workspace=workspace)
    plan = load_ruleset_plan(terraform("show", "-json", str(workspace.plan), capture=True, workspace=workspace), inventory)
    changes = plan.get("resource_changes", [])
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


def apply(receipt: dict, *, reviewed_run: str = "", reviewed_attempt: str = "", reviewed_digest: str = "") -> None:
    require_governance_main()
    verify_receipt(receipt)
    if not reviewed_run or not reviewed_attempt or not reviewed_digest:
        raise ValueError("application requires an explicit prior review run, attempt and digest")
    try:
        reviewed, provenance = read_review_artifact(reviewed_run, reviewed_attempt, receipt["commit"])
        bind_review(receipt, reviewed, reviewed_digest, provenance["source"])
        receipt["review_artifact"] = provenance
        if receipt.get("transport", "terraform") != "github-api":
            raise ValueError("Terraform batch application cannot establish per-target freshness; application is refused")
    except Exception as error:
        receipt.update(status="review-refused", error=str(error))
        write_receipt(receipt)
        raise
    try:
        inventory = validated_inventory()
        current = settings_plan(inventory)
        if current != receipt["settings"]:
            raise ValueError("live settings changed after planning; repeat preflight and obtain a new reviewed decision")
        if any(compare_settings(name, settings["after"], settings["before"]) for name, settings in current.items()):
            raise ValueError("API check-only application refuses repository settings writes")
        require_ruleset_snapshot(inventory, receipt.get("ruleset_before_images"))
        # Applying, one intent/readback pair per target, and one terminal result
        # must all fit before any remote operation can begin.
        require_sequence_capacity(RECEIPT, 2 * len(receipt['ruleset_plan']) + 2)
    except BaseException as error:
        receipt.update(status="application-refused" if isinstance(error, (Exception, SystemExit)) else "interrupted",
                       error=str(error), attempted=[], remote_writes=False)
        write_receipt(receipt)
        raise
    prepare_outcomes(receipt, receipt["ruleset_plan"])
    write_receipt(receipt)
    try:
        targets = {repository["name"]: repository for repository in github_development_inventory(inventory)["repositories"]}
        for operation in receipt["ruleset_plan"]:
            require_review_current(receipt["reviewed_decision"])
            name = operation["repository"]
            observed = repository_settings_snapshot(inventory, targets[name])
            if observed != current[name]:
                raise ValueError(f"{name}: settings changed immediately before its operation; obtain a new reviewed decision")
            operation_name = record_intent(receipt, operation)
            write_receipt(receipt)
            # The transport rereads this target's full baseline after durable
            # intent, checks expiry immediately before PUT, then verifies readback.
            apply_api_operation(operation, before_write=lambda: require_review_current(receipt["reviewed_decision"]))
            record_convergence(receipt, operation_name)
            write_receipt(receipt)
        receipt["status"] = "applied"
    except BaseException as error:
        record_failure(receipt, error)
        raise
    finally:
        try:
            errors = audit(inventory)
            receipt["audit"] = errors
            if not errors:
                receipt["completed"].append("audit:family")
                receipt["outstanding"].remove("audit:family")
            elif receipt["status"] == "applied":
                receipt["status"] = "failed"
                receipt["error"] = "post-apply family audit found drift"
        except BaseException as error:
            if not isinstance(error, Exception):
                record_failure(receipt, error)
                receipt["audit_error"] = str(error)
                raise
            if receipt["status"] == "applied":
                receipt["status"] = "failed"
            receipt["audit_error"] = str(error)
        finally:
            write_receipt(receipt)
    if receipt["status"] != "applied":
        raise ValueError("application did not converge; inspect the operation receipt")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("operation", choices=["plan", "verify-credential", "preflight", "apply"])
    parser.add_argument("--transport", choices=["terraform", "github-api"], default="terraform")
    parser.add_argument("--reviewed-run", default="")
    parser.add_argument("--reviewed-attempt", default="")
    parser.add_argument("--reviewed-digest", default="")
    args = parser.parse_args()
    if args.operation == "apply":
        apply(json.loads(RECEIPT.read_text()), reviewed_run=args.reviewed_run,
              reviewed_attempt=args.reviewed_attempt, reviewed_digest=args.reviewed_digest)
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
        except BaseException as error:
            receipt = json.loads(RECEIPT.read_text())
            status = "credential-verification-failed" if args.operation == "verify-credential" else "preflight-failed"
            receipt.update(status=status if isinstance(error, (Exception, SystemExit)) else "interrupted", error=str(error))
            write_receipt(receipt)
            raise


if __name__ == "__main__":
    main()
