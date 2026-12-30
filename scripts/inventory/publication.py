"""Applicable publisher declarations owned by the accepted shared standard."""
from __future__ import annotations

import copy
import re
import runpy

from scripts.inventory.repositories import ROOT, FAMILY_REPOSITORIES
from scripts.inventory import standard_snapshot as standards

WORKFLOWS = {"deploy-docs", "release-github", "release-ghcr", "release-crates", "release-pypi", "release-npm"}
VERSION_COMPONENT = r"(?:0|[1-9][0-9]*)"
PRERELEASE_IDENTIFIER = r"(?:0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*)"
RELEASE_TAG = re.compile(
    rf"v{VERSION_COMPONENT}\.{VERSION_COMPONENT}\.{VERSION_COMPONENT}"
    rf"(?:-{PRERELEASE_IDENTIFIER}(?:\.{PRERELEASE_IDENTIFIER})*)?"
)

PYPI_RELEASE_TAG = re.compile(
    rf"v{VERSION_COMPONENT}\.{VERSION_COMPONENT}\.{VERSION_COMPONENT}"
    rf"(?:-(?:a|b|rc|post|dev)\.{VERSION_COMPONENT})?"
)


def publisher_inputs(workflow: str) -> set[str]:
    if workflow not in WORKFLOWS:
        raise ValueError("unknown publisher workflow")
    return ({"accepted_commit"}
            | ({"release_tag"} if workflow != "deploy-docs" else set())
            | ({"candidate_run_id"} if workflow == "release-npm" else set()))


def workflow_policy():
    return runpy.run_path(str(ROOT / ".github/scripts/check_workflow_projection.py"))["POLICY"]


def publisher_declarations(inventory: dict) -> dict:
    manifest = standards.current()
    entries = manifest.get("repositories", [])
    if len(entries) != len(FAMILY_REPOSITORIES) or {entry["name"] for entry in entries} != set(FAMILY_REPOSITORIES):
        raise ValueError("publication standard must declare exactly the governed family")
    declarations = {}
    canonical = workflow_policy()
    for entry in entries:
        allowed = WORKFLOWS & set(entry.get("workflow_allowlist", []))
        policy = entry.get("workflow_execution_policy")
        if not isinstance(policy, dict) or not isinstance(policy.get("publication_entrypoints"), dict):
            raise ValueError(f"{entry['name']}: explicit publication capability is required, including Hub-routed foundations")
        declared = policy["publication_entrypoints"]
        image = 'release-foundation-image'
        if image in entry.get('workflow_allowlist', []) or image in declared:
            if (entry['name'] not in {'bijux-std', 'bijux-iac'}
                    or image not in entry.get('workflow_allowlist', [])
                    or declared.get(image) != {'mode': 'manual-only', 'controller': 'iac'}):
                raise ValueError('foundation image capability requires its two owning namespaces and manual IaC control')
            # Typed image inputs and proof admission belong to the owning image
            # API, rather than this retained six-publisher product projection.
            declared = {key: value for key, value in declared.items() if key != image}
        if set(declared) != allowed:
            raise ValueError(f"{entry['name']}: applicable publishers must require manual IaC control")
        for name, value in declared.items():
            if name == "deploy-docs":
                canonical.documentation_destination(entry)
            elif value != {"mode": "manual-only", "controller": "iac"}:
                raise ValueError(f"{entry['name']}: applicable publishers must require manual IaC control")
        declarations[entry["name"]] = declared
    if {entry["name"] for entry in inventory["repositories"]} != set(declarations):
        raise ValueError("publication inventory and accepted standard disagree")
    return declarations


def validate_request(inventory: dict, repository: str, workflow: str, commit: str, tag: str, *, require_published: bool = True, candidate_run: str = "") -> None:
    if workflow == 'release-foundation-image':
        raise ValueError('typed foundation images require their separate source-owned admission API')
    if not isinstance(candidate_run, str) or candidate_run and workflow != "release-npm":
        raise ValueError("candidate run is accepted only by the npm publisher")
    if candidate_run and not re.fullmatch(r"[1-9][0-9]{0,19}", candidate_run):
        raise ValueError("candidate run must be a bounded positive ASCII identity")
    if not all(isinstance(value, str) for value in (repository, workflow, commit, tag)):
        raise ValueError("publication request fields must be strings")
    with standards.snapshot_scope():
        return _validate_request(inventory, repository, workflow, commit, tag,
                                 require_published=require_published, candidate_run=candidate_run)


def _validate_request(inventory: dict, repository: str, workflow: str, commit: str, tag: str, *, require_published: bool, candidate_run: str) -> None:
    declarations = publisher_declarations(inventory)
    if repository not in declarations or workflow not in declarations[repository] or not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("publication requires an applicable family publisher and immutable commit")
    selected = next(entry for entry in inventory["repositories"] if entry["name"] == repository)
    surface = "documentation" if workflow == "deploy-docs" else "packages"
    if require_published and workflow == "release-npm":
        if not candidate_run.isdecimal() or int(candidate_run) <= 0:
            raise ValueError("npm publication requires an explicit candidate workflow run")
        if not npm_enabled(repository):
            raise ValueError("npm publication is disabled in accepted standards")
    elif require_published and workflow != "deploy-docs" and selected["delivery"][surface] != "published":
        raise ValueError("publication capability is not active for this repository")
    if workflow == "deploy-docs":
        if tag:
            raise ValueError("documentation publication does not accept a release tag")
    elif len(tag) > 128 or not (PYPI_RELEASE_TAG if workflow == "release-pypi" else RELEASE_TAG).fullmatch(tag):
        raise ValueError("release publication requires an explicit version tag")



def npm_enabled(repository: str) -> bool:
    manifest=standards.current()
    entry=next(row for row in manifest['repositories'] if row['name']==repository)
    return any(value.get('key')=='BIJUX_NPM_ENABLED' and value.get('type')=='bool' and value.get('value') is True
               for value in entry.get('release_env',[]))

def documentation_destination(inventory: dict, repository: str) -> dict:
    """Resolve only the immutable accepted family documentation routes."""
    declaration = publisher_declarations(inventory)[repository]["deploy-docs"]
    return dict(declaration["destination"])


def validate_publisher(policy, workflow: str, document: dict) -> None:
    events = document.get("on")
    if not isinstance(events, dict) or set(events) != {"workflow_dispatch"}:
        raise ValueError("publisher must expose only manual dispatch")
    dispatch = events["workflow_dispatch"]
    inputs = dispatch.get("inputs", {}) if isinstance(dispatch, dict) else {}
    if not isinstance(inputs, dict) or not isinstance(inputs.get("accepted_commit"), dict) or inputs["accepted_commit"].get("required") is not True:
        raise ValueError("publisher must require an immutable accepted commit")
    if workflow != "deploy-docs" and (not isinstance(inputs.get("release_tag"), dict) or inputs["release_tag"].get("required") is not True):
        raise ValueError("publisher must require its release tag")
    if workflow == "release-npm" and (not isinstance(inputs.get("candidate_run_id"), dict) or inputs["candidate_run_id"].get("required") is not True or inputs["candidate_run_id"].get("type") != "string"):
        raise ValueError("npm publisher must require its exact candidate workflow run")
    if set(inputs) != publisher_inputs(workflow):
        raise ValueError("publisher inputs must match its exact workflow contract")
    for name, declaration in inputs.items():
        if (not isinstance(declaration, dict) or declaration.get("required") is not True
                or declaration.get("type", "string") != "string"):
            raise ValueError(f"publisher input {name} must be a required string")
    jobs = document.get("jobs")
    if not isinstance(jobs, dict) or not all(isinstance(job, dict) for job in jobs.values()):
        raise ValueError("publisher jobs must be objects")
    expected_admission = policy.publication.controller_admission_job(workflow)
    if jobs.get("publication_admission") != expected_admission:
        # Dispatch input lookup is case-insensitive. Only an undeclared tag
        # makes the retained docs fallback expression equivalent to empty.
        # Compare the complete job to preserve every other admission boundary.
        if workflow != "deploy-docs" or any(
            isinstance(name, str) and name.casefold() == "release_tag"
            for name in inputs
        ):
            raise ValueError("publisher admission differs from the accepted standard")
        historical_admission = copy.deepcopy(expected_admission)
        historical_admission["steps"][1]["env"]["PUBLICATION_TAG"] = "${{ inputs.release_tag || '' }}"
        if jobs.get("publication_admission") != historical_admission:
            raise ValueError("publisher admission differs from the accepted standard")
    for name, job in jobs.items():
        if name == "publication_admission":
            continue
        needs = job.get("needs", [])
        needs = [needs] if isinstance(needs, str) else needs
        condition = job.get("if", "")
        if (not isinstance(needs, list) or "publication_admission" not in needs
                or not isinstance(condition, str)
                or not condition.startswith("${{ needs.publication_admission.result == 'success' && (")
                or not condition.endswith(") }}")):
            raise ValueError("publisher jobs must depend on successful credential-free admission")
