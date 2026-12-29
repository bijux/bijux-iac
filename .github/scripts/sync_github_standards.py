#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

# Bootstrap only the adjacent finite package loader from its captured source bytes.
_POLICY_LOADER_PATH = Path(__file__).resolve().with_name("workflow_execution") / "source_loading.py"
_POLICY_LOADER_SOURCE = _POLICY_LOADER_PATH.read_bytes()
_POLICY_LOADER = ModuleType("bijux_workflow_source_loading")
_POLICY_LOADER.__file__ = str(_POLICY_LOADER_PATH)
exec(compile(_POLICY_LOADER_SOURCE, str(_POLICY_LOADER_PATH), "exec"), _POLICY_LOADER.__dict__)
WORKFLOW_EXECUTION = _POLICY_LOADER.load_package(_POLICY_LOADER_SOURCE)

ROOT = Path(__file__).resolve().parents[3]
SCRIPT_REPO_ROOT = Path(__file__).resolve().parents[2]


def resolve_std_repo() -> Path:
    env_path = os.environ.get("BIJUX_STD_REPO")
    if env_path:
        candidate = Path(env_path).resolve()
        if (candidate / ".github/standards/repo-config.manifest.json").exists():
            return candidate
        raise FileNotFoundError(f"BIJUX_STD_REPO does not contain standards manifest: {candidate}")

    # Only self-resolve when the script is executed from the canonical bijux-std repo.
    if (
        SCRIPT_REPO_ROOT.name == "bijux-std"
        and (SCRIPT_REPO_ROOT / ".github/standards/repo-config.manifest.json").exists()
    ):
        return SCRIPT_REPO_ROOT

    sibling = ROOT / "bijux-std"
    if (sibling / ".github/standards/repo-config.manifest.json").exists():
        return sibling

    raise FileNotFoundError("Unable to resolve bijux-std repository root")


STD_REPO = resolve_std_repo()
PIN_PATH = ".github/standards/bijux-std.sha"
DOCS_PIN_PATH = ".github/standards/bijux-docs.sha"
MANIFEST_PATH = STD_REPO / ".github/standards/repo-config.manifest.json"

DEFAULT_REPOS = [
    "bijux-atlas",
    "bijux-canon",
    "bijux-core",
    "bijux-genomics",
    "bijux-iac",
    "bijux-masterclass",
    "bijux-ontology",
    "bijux-phylogenetics",
    "bijux-pollenomics",
    "bijux-proteomics",
    "bijux-gnss",
    "bijux.github.io",
]

BASE_FILE_MAPPINGS: list[tuple[str, str]] = [
    ("shared/bijux-gh/scripts/archive_release/configuration.py", ".bijux/shared/bijux-gh/scripts/archive_release/configuration.py"),
    ("shared/bijux-gh/scripts/archive_release/tool.py", ".bijux/shared/bijux-gh/scripts/archive_release/tool.py"),
    ("shared/bijux-gh/scripts/archive_release/payload.py", ".bijux/shared/bijux-gh/scripts/archive_release/payload.py"),
    ("shared/bijux-gh/scripts/archive_release/oras.lock.json", ".bijux/shared/bijux-gh/scripts/archive_release/oras.lock.json"),
    ("shared/bijux-gh/scripts/npm_release.py", ".bijux/shared/bijux-gh/scripts/npm_release.py"),
    ("shared/bijux-gh/scripts/publication_admission.py", ".bijux/shared/bijux-gh/scripts/publication_admission.py"),
    (".github/CODEOWNERS", ".github/CODEOWNERS"),
    (".github/ISSUE_TEMPLATE/bug-report.yml", ".github/ISSUE_TEMPLATE/bug-report.yml"),
    (".github/ISSUE_TEMPLATE/config.yml", ".github/ISSUE_TEMPLATE/config.yml"),
    (".github/ISSUE_TEMPLATE/feature-request.yml", ".github/ISSUE_TEMPLATE/feature-request.yml"),
    (".github/PULL_REQUEST_TEMPLATE/default.md", ".github/PULL_REQUEST_TEMPLATE/default.md"),
    (".github/PULL_REQUEST_TEMPLATE/release-change.md", ".github/PULL_REQUEST_TEMPLATE/release-change.md"),
    (".github/automation-identity.md", ".github/automation-identity.md"),
    (".github/required-status-checks.md", ".github/required-status-checks.md"),
    (".github/rulesets/main-branch-protection.json", ".github/rulesets/main-branch-protection.json"),
    (".github/scripts/workflow_execution/__init__.py", ".github/scripts/workflow_execution/__init__.py"),
    (".github/scripts/workflow_execution/source_loading.py", ".github/scripts/workflow_execution/source_loading.py"),
    (".github/scripts/workflow_execution/foundation_authority.py", ".github/scripts/workflow_execution/foundation_authority.py"),
    (".github/scripts/workflow_execution/native_workflows.py", ".github/scripts/workflow_execution/native_workflows.py"),
    (".github/scripts/workflow_execution/schema.py", ".github/scripts/workflow_execution/schema.py"),
    (".github/scripts/workflow_execution/docs_routing.py", ".github/scripts/workflow_execution/docs_routing.py"),
    (".github/scripts/workflow_execution/yaml_io.py", ".github/scripts/workflow_execution/yaml_io.py"),
    (".github/scripts/workflow_execution/events.py", ".github/scripts/workflow_execution/events.py"),
    (".github/scripts/workflow_execution/refs.py", ".github/scripts/workflow_execution/refs.py"),
    (".github/scripts/workflow_execution/dependency_prs.py", ".github/scripts/workflow_execution/dependency_prs.py"),
    (".github/scripts/workflow_execution/publication.py", ".github/scripts/workflow_execution/publication.py"),
    (".github/scripts/workflow_execution/canonical_sources.py", ".github/scripts/workflow_execution/canonical_sources.py"),
    (".github/scripts/workflow_execution/source_authority.py", ".github/scripts/workflow_execution/source_authority.py"),
    (".github/scripts/workflow_execution/verification.py", ".github/scripts/workflow_execution/verification.py"),
    (".github/scripts/workflow_execution/masterclass.py", ".github/scripts/workflow_execution/masterclass.py"),
    (".github/scripts/workflow_execution/retired_package_workflows.py", ".github/scripts/workflow_execution/retired_package_workflows.py"),
    (".github/scripts/workflow_execution/synchronization.py", ".github/scripts/workflow_execution/synchronization.py"),
    (".github/scripts/build_repo_manifest.py", ".github/scripts/build_repo_manifest.py"),
    (".github/scripts/check_pinned_actions.py", ".github/scripts/check_pinned_actions.py"),
    (".github/scripts/scientific_change_receipt.py", ".github/scripts/scientific_change_receipt.py"),
    (".github/scripts/check_protected_github_changes.py", ".github/scripts/check_protected_github_changes.py"),
    (".github/scripts/check_workflow_projection.py", ".github/scripts/check_workflow_projection.py"),
    (".github/scripts/check_workflow_prerequisites.py", ".github/scripts/check_workflow_prerequisites.py"),
    (".github/scripts/render_repo_configs.py", ".github/scripts/render_repo_configs.py"),
    (".github/scripts/sync_github_standards.py", ".github/scripts/sync_github_standards.py"),
    (".github/scripts/wait_for_ci.py", ".github/scripts/wait_for_ci.py"),
    (".github/standards/node-workspaces.json", ".github/standards/node-workspaces.json"),
    (".github/standards/repository-profiles.json", ".github/standards/repository-profiles.json"),
    (".github/standards/workflow-inventory.json", ".github/standards/workflow-inventory.json"),
    (".github/standards/repo-config.manifest.json", ".github/standards/repo-config.manifest.json"),
    (".github/standards/workflow-sources/bijux-std.yml", ".github/standards/workflow-sources/bijux-std.yml"),
    (".github/standards/workflow-sources/automerge-pr.yml", ".github/standards/workflow-sources/automerge-pr.yml"),
    (".github/standards/workflow-sources/source-manifest.json", ".github/standards/workflow-sources/source-manifest.json"),
    (".github/standards/workflow-sources/bijux-std.yml", ".github/workflows/bijux-std.yml"),
    (".github/workflows/automerge-pr.yml", ".github/workflows/automerge-pr.yml"),
    (".github/bijux-std-shared.sha256", ".github/bijux-std-shared.sha256"),
]

LEGACY_MANAGED_RUNTIME_PATHS = {
    ".github/workflows/build-release-artifacts.yml",
    ".github/workflows/release-artifacts.yml",
}

LEGACY_MANAGED_SHARED_PATHS = {
    ".bijux/shared/bijux-gh/workflows/build-release-artifacts.yml",
    ".bijux/shared/bijux-gh/workflows/release-artifacts.yml",
}


def repository_checkout_variable(repo_name: str) -> str:
    suffix = "".join(character.upper() if character.isalnum() else "_" for character in repo_name)
    return f"BIJUX_REPOSITORY_PATH_{suffix}"


def resolve_repository_checkout(repo_name: str) -> Path:
    variable = repository_checkout_variable(repo_name)
    configured_path = os.environ.get(variable)
    repo_path = Path(configured_path).expanduser().resolve() if configured_path else ROOT / repo_name
    if not repo_path.is_dir():
        raise FileNotFoundError(
            f"Repository checkout for '{repo_name}' not found at {repo_path}. "
            f"Set {variable} to its checkout path."
        )
    return repo_path


def run(cmd: list[str], cwd: Path | None = None) -> str:
    result = subprocess.run(cmd, cwd=cwd, check=True, text=True, capture_output=True)
    return result.stdout.strip()


def checksum_profile(repo_dir: Path, repository: str | None = None) -> tuple[dict[str, bool], set[str]]:
    """Derive membership and executable semantics without trusting checksum rows."""
    manifest = load_manifest()
    if repository is None:
        matches = []
        for entry in manifest["repositories"]:
            name = entry["name"]
            configured = os.environ.get(repository_checkout_variable(name))
            if ((configured and Path(configured).expanduser().resolve() == repo_dir.resolve())
                    or repo_dir.resolve() == (STD_REPO.resolve() if name == "bijux-std" else ROOT / name)):
                matches.append(name)
        if len(matches) != 1:
            raise ValueError("checksum validation requires an explicit unambiguous repository identity")
        repository = matches[0]
    if os.path.lexists(repo_dir / ".github/standards/dependency-notification-source.json"):
        raise ValueError("independent exceptional policy authority requires its source-owned composition verifier")
    expected, absent = WORKFLOW_EXECUTION.verification.expected_projection(STD_REPO, repo_dir, repository)
    modes = WORKFLOW_EXECUTION.verification.expected_file_modes(STD_REPO, repository, expected)
    managed = {path: modes[path] for path, body in expected.items()
               if body is not None and path.startswith((".github/", ".bijux/"))}
    if not managed:
        raise ValueError("managed checksum profile must not be empty")
    return managed, absent


def checksum_rows(repo_dir: Path) -> dict[str, str]:
    relative = ".github/bijux-std-shared.sha256"
    content = WORKFLOW_EXECUTION.canonical_sources.read_owned(repo_dir, relative).decode("utf-8")
    if (repo_dir / relative).stat().st_mode & 0o111:
        raise ValueError("checksum manifest must be a nonexecutable regular file")
    rows = {}
    for line in content.splitlines():
        parts = line.split()
        if (len(parts) != 2 or not re.fullmatch(r"[0-9a-f]{64}", parts[0])
                or parts[1] in rows):
            raise ValueError(f"checksum list requires unique well-formed entries: {line}")
        rows[parts[1]] = parts[0]
    if not rows:
        raise ValueError("checksum list must not be empty")
    return rows


def managed_digests(repo_dir: Path, managed: dict[str, bool], absent: set[str]) -> dict[str, str]:
    for relative in sorted(absent):
        if os.path.lexists(repo_dir / relative):
            raise ValueError(f"disabled managed destination is present: {relative}")
    digests = {}
    for relative, executable in sorted(managed.items()):
        body = WORKFLOW_EXECUTION.canonical_sources.read_owned(repo_dir, relative)
        if bool((repo_dir / relative).stat().st_mode & 0o111) != executable:
            raise ValueError(f"managed executable mode differs from its source profile: {relative}")
        digests[relative] = hashlib.sha256(body).hexdigest()
    return digests


def verify_shared_checksums(repo_dir: Path, repository: str | None = None) -> None:
    rows = checksum_rows(repo_dir)
    managed, absent = checksum_profile(repo_dir, repository)
    if set(rows) != set(managed):
        raise ValueError(f"checksum membership differs from source profile; missing={sorted(set(managed) - set(rows))}; unexpected={sorted(set(rows) - set(managed))}")
    actual = managed_digests(repo_dir, managed, absent)
    if rows != actual:
        raise RuntimeError("Managed shared checksums verification failed: checksum mismatch")


def refresh_shared_checksums(repo_dir: Path, repository: str | None = None) -> None:
    """Render a complete source-derived checksum list after repository rendering."""
    checksum_rows(repo_dir)
    managed, absent = checksum_profile(repo_dir, repository)
    digests = managed_digests(repo_dir, managed, absent)
    content = "\n".join(f"{digest}  {relative}" for relative, digest in digests.items()) + "\n"
    (repo_dir / ".github/bijux-std-shared.sha256").write_text(content, encoding="utf-8")


def load_manifest() -> dict[str, Any]:
    return json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))


def find_repo_config(manifest: dict[str, Any], repo_name: str) -> dict[str, Any]:
    for repo in manifest["repositories"]:
        if repo["name"] == repo_name:
            return repo
    raise KeyError(f"Repository '{repo_name}' not found in manifest")


def inventory_entries(manifest: dict[str, Any]) -> list[dict[str, str]]:
    return manifest.get("workflow_inventory", {}).get("managed_workflows", [])


def copy_file_mapping(source_relative: str, destination_relative: str, repo_dir: Path) -> None:
    source = STD_REPO / source_relative
    destination = repo_dir / destination_relative
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(source.read_bytes())
    destination.chmod(0o755 if source.stat().st_mode & 0o111 else 0o644)


def prepare_runtime_workflows(repo_config: dict[str, Any], manifest: dict[str, Any]) -> dict[str, bytes]:
    name = repo_config["name"]
    policy = WORKFLOW_EXECUTION.validate_manifest(manifest, [name])[name]
    if not (WORKFLOW_EXECUTION.requires_event_projection(policy) or WORKFLOW_EXECUTION.requires_publication_projection(policy) or WORKFLOW_EXECUTION.requires_dependency_projection(policy)
            or policy and policy.get('review_decision') == 'current-head'):
        return {}
    renderer = WORKFLOW_EXECUTION.source_loading.load_script(
        STD_REPO / ".github/scripts/render_repo_configs.py", __name__ + ".canonical_renderer"
    )
    sources = {
        destination: (Path(source).stem, source)
        for source, destination in BASE_FILE_MAPPINGS
        if destination.startswith(".github/workflows/") and destination.endswith(".yml")
    }
    for entry in inventory_entries(manifest):
        if entry["id"] in repo_config.get("workflow_allowlist", []):
            sources[entry["consumer_runtime"]] = (entry["id"], entry["source"])
    prepared = {}
    documents = {}
    for destination, (identity, source) in sources.items():
        if identity == 'pr-approval-policy' and policy and policy.get('review_decision') == 'current-head':
            source = 'shared/bijux-gh/ci/review-decision.yml'
        document = WORKFLOW_EXECUTION.parse_workflow((STD_REPO / source).read_bytes(), source)
        projected = WORKFLOW_EXECUTION.project_automatic_events(identity, document, policy)
        projected = WORKFLOW_EXECUTION.project_publication_entrypoints(identity, projected, policy)
        projected = WORKFLOW_EXECUTION.project_dependency_pull_requests(identity, projected, policy)
        documents[destination] = projected
        if name == "bijux-std" and source == ".github/standards/workflow-sources/bijux-std.yml" and projected == document:
            # The owning workflow is authored source. Preserve its readable source
            # and comments only after structural admission proves projection identity.
            prepared[destination] = (STD_REPO / source).read_bytes()
        else:
            prepared[destination] = renderer.render_yaml_document(projected, preserve_scalar_types=True).encode("utf-8")
    native = WORKFLOW_EXECUTION.native_workflows.prepare(STD_REPO, repo_config, policy)
    prepared.update(native)
    documents.update({path: WORKFLOW_EXECUTION.parse_workflow(body, path) for path, body in native.items()})
    # Wrapper qualification precedes even the first raw canonical copy.
    wrappers = renderer.prepare_workflow_wrappers(repo_config, policy)
    documents.update({f".github/workflows/{name}.yml": definition for name, definition in wrappers.items()})
    owned_documents = {}
    if WORKFLOW_EXECUTION.requires_publication_projection(policy) or WORKFLOW_EXECUTION.requires_dependency_projection(policy):
        target = resolve_repository_checkout(name)
        owned = {destination for _, destination in BASE_FILE_MAPPINGS}
        owned.update(native)
        owned.update(entry["consumer_runtime"] for entry in inventory_entries(manifest))
        owned.update({".github/workflows/ci.yml", ".github/workflows/verify.yml"})
        workflows = target / ".github/workflows"
        if workflows.is_dir():
            for path in sorted(workflows.iterdir()):
                relative = path.relative_to(target).as_posix()
                if path.suffix in {".yml", ".yaml"} and relative not in owned:
                    documents[relative] = WORKFLOW_EXECUTION.parse_workflow(path.read_bytes(), relative)
                    owned_documents[relative] = documents[relative]
    WORKFLOW_EXECUTION.validate_publication_calls(documents, policy)
    WORKFLOW_EXECUTION.validate_owned_execution(owned_documents, policy)
    if policy.get("publication_entrypoints") == {} and not (WORKFLOW_EXECUTION.requires_event_projection(policy) or WORKFLOW_EXECUTION.requires_dependency_projection(policy)):
        # An explicitly publisher-free repository still admits authored callers.
        # Its unmodified canonical workflows retain their source bytes.
        return {}
    return prepared


def _copy_runtime_or_source(source: str, destination: str, repo_dir: Path, prepared: dict[str, bytes]) -> None:
    if destination not in prepared:
        copy_file_mapping(source, destination, repo_dir)
        return
    path = repo_dir / destination
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(prepared[destination])
    path.chmod(0o755 if (STD_REPO / source).stat().st_mode & 0o111 else 0o644)


def qualified_legacy_policy_helper(repo_dir: Path) -> Path | None:
    relative = ".github/scripts/workflow_execution.py"
    helper = repo_dir / relative
    if not helper.exists() and not helper.is_symlink():
        return None
    checksum = repo_dir / ".github/bijux-std-shared.sha256"
    if helper.is_symlink() or not helper.is_file() or not checksum.is_file():
        raise ValueError("legacy policy helper requires an unchanged managed preimage")
    entries = [line.split() for line in checksum.read_text(encoding="utf-8").splitlines()]
    matches = [parts[0] for parts in entries if len(parts) == 2 and parts[1] == relative]
    if len(matches) != 1 or matches[0] != hashlib.sha256(helper.read_bytes()).hexdigest():
        raise ValueError("legacy policy helper is unowned or differs from its managed preimage")
    return helper


def copy_repo_files(target_repo: str, repo_config: dict[str, Any], manifest: dict[str, Any], *, expected_branch: str = "main") -> None:
    WORKFLOW_EXECUTION.validate_manifest(manifest, [target_repo])
    if repo_config != find_repo_config(manifest, target_repo):
        raise ValueError("repository configuration must match canonical manifest")
    source_snapshots = WORKFLOW_EXECUTION.capture_sources(STD_REPO)
    prepared = prepare_runtime_workflows(repo_config, manifest)
    repo_dir = resolve_repository_checkout(target_repo)
    if target_repo != "bijux-std" and repo_dir.resolve() == STD_REPO.resolve():
        raise ValueError("Consumer synchronization cannot target canonical shared source")
    WORKFLOW_EXECUTION.synchronization.admit_checkout(repo_dir, target_repo, branch=expected_branch)
    if os.path.lexists(repo_dir / ".github/standards/dependency-notification-source.json"):
        raise ValueError("preserve independent exceptional policy authority; use its source-owned composition writer")
    retirement = WORKFLOW_EXECUTION.retired_package_workflows.plan_retirement(repo_dir, target_repo)
    legacy_helper = qualified_legacy_policy_helper(repo_dir)
    WORKFLOW_EXECUTION.synchronization.refuse_legacy_trees(repo_dir, target_repo)
    owned = {destination for _, destination in BASE_FILE_MAPPINGS}
    owned.update(source_snapshots)
    owned.update(LEGACY_MANAGED_RUNTIME_PATHS | LEGACY_MANAGED_SHARED_PATHS)
    owned.update(retirement)
    owned.add(".github/scripts/workflow_execution.py")
    for entry in inventory_entries(manifest):
        owned.update({entry["consumer_runtime"], ".bijux/" + entry["source"]})
    WORKFLOW_EXECUTION.synchronization.admit_paths(repo_dir, owned)
    for relative, content in source_snapshots.items():
        path = repo_dir / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        path.chmod(0o644)
    for source_relative, destination_relative in BASE_FILE_MAPPINGS:
        _copy_runtime_or_source(source_relative, destination_relative, repo_dir, prepared)

    allowlist = set(repo_config.get("workflow_allowlist", []))
    managed_runtime_paths: dict[str, str] = {}
    managed_shared_paths: set[str] = set()
    for workflow in inventory_entries(manifest):
        workflow_id = workflow["id"]
        source_relative = workflow["source"]
        shared_destination = f".bijux/{source_relative}"
        runtime_destination = workflow["consumer_runtime"]

        copy_file_mapping(source_relative, shared_destination, repo_dir)
        managed_shared_paths.add(shared_destination)
        managed_runtime_paths[runtime_destination] = workflow_id
        if workflow_id in allowlist:
            _copy_runtime_or_source(source_relative, runtime_destination, repo_dir, prepared)

    for runtime_path, workflow_id in sorted(managed_runtime_paths.items()):
        if workflow_id in allowlist:
            continue
        path = repo_dir / runtime_path
        if path.exists():
            if path.is_dir():
                shutil.rmtree(path)
            else:
                path.unlink()

    # The owning checksum seed includes Std's own active workflows. A consumer's
    # disabled destinations must leave that seed when their files are removed.
    disabled = {path for path, identity in managed_runtime_paths.items() if identity not in allowlist}
    checksum = repo_dir / ".github/bijux-std-shared.sha256"
    retained = []
    for row in checksum.read_text(encoding="utf-8").splitlines():
        if not row.strip():
            continue
        parts = row.split(maxsplit=1)
        if len(parts) != 2:
            raise ValueError(f"Malformed checksum line: {row}")
        if parts[1] not in disabled:
            retained.append(row)
    checksum.write_text("\n".join(retained) + "\n", encoding="utf-8")

    WORKFLOW_EXECUTION.retired_package_workflows.apply_retirement(repo_dir, target_repo, retirement)

    if legacy_helper is not None:
        legacy_helper.unlink()

    for runtime_path in sorted(LEGACY_MANAGED_RUNTIME_PATHS):
        if runtime_path in managed_runtime_paths:
            continue
        path = repo_dir / runtime_path
        if path.exists():
            path.unlink()

    for shared_path in sorted(LEGACY_MANAGED_SHARED_PATHS):
        if shared_path in managed_shared_paths:
            continue
        path = repo_dir / shared_path
        if path.exists():
            path.unlink()

def sync_repo_files(target_repo: str, manifest: dict[str, Any], *, expected_branch: str = "main") -> None:
    repo_config = find_repo_config(manifest, target_repo)
    copy_repo_files(target_repo, repo_config, manifest, expected_branch=expected_branch)


def copy_shared_files(target_repo: str) -> None:
    manifest = load_manifest()
    sync_repo_files(target_repo, manifest)


def write_docs_pin(repo_name: str, std_sha: str) -> None:
    if not re.fullmatch(r"[0-9a-f]{40}", std_sha):
        raise ValueError("documentation adoption requires a full lowercase SHA")
    repo_dir = resolve_repository_checkout(repo_name)
    WORKFLOW_EXECUTION.synchronization.admit_paths(repo_dir, {DOCS_PIN_PATH})
    pin_file = repo_dir / DOCS_PIN_PATH
    pin_file.parent.mkdir(parents=True, exist_ok=True)
    pin_file.write_text(f"{std_sha}\n", encoding="utf-8")


def validate_pin_adoption(repo_name: str, std_sha: str, *, preserve_docs: bool = True) -> Path:
    if not isinstance(preserve_docs, bool):
        raise ValueError("preserve_docs must be boolean")
    repo_dir = resolve_repository_checkout(repo_name)
    if not re.fullmatch(r"[0-9a-f]{40}", std_sha):
        raise ValueError("component adoption requires a full lowercase runtime SHA")
    docs_pin = repo_dir / DOCS_PIN_PATH
    selected = {PIN_PATH} | ({DOCS_PIN_PATH} if not preserve_docs else set())
    WORKFLOW_EXECUTION.synchronization.admit_paths(repo_dir, selected)
    if preserve_docs and (docs_pin.exists() or docs_pin.is_symlink()):
        if docs_pin.is_symlink() or not docs_pin.is_file():
            raise ValueError("preserved documentation authority requires a regular source pin")
        run(["git", "ls-files", "--error-unmatch", DOCS_PIN_PATH], cwd=repo_dir)
        if not re.fullmatch(r"[0-9a-f]{40}\n?", docs_pin.read_text()):
            raise ValueError("preserved documentation authority requires a full lowercase SHA")
        run(["git", "diff", "--quiet", "--", DOCS_PIN_PATH], cwd=repo_dir)
        run(["git", "diff", "--cached", "--quiet", "--", DOCS_PIN_PATH], cwd=repo_dir)
    return repo_dir


def write_std_pin(repo_name: str, std_sha: str, *, preserve_docs: bool = True) -> None:
    repo_dir = validate_pin_adoption(repo_name, std_sha, preserve_docs=preserve_docs)
    pin_file = repo_dir / PIN_PATH
    pin_file.parent.mkdir(parents=True, exist_ok=True)
    pin_file.write_text(f"{std_sha}\n", encoding="utf-8")
    if not preserve_docs:
        write_docs_pin(repo_name, std_sha)


def has_changes(repo_name: str) -> bool:
    status = run(["git", "status", "--short"], cwd=resolve_repository_checkout(repo_name))
    return bool(status)


def ensure_branch(repo_dir: Path, branch_name: str) -> None:
    existing = run(["git", "branch", "--list", branch_name], cwd=repo_dir)
    if existing:
        run(["git", "checkout", branch_name], cwd=repo_dir)
    else:
        run(["git", "checkout", "-b", branch_name], cwd=repo_dir)


def create_pr(repo_dir: Path, args: argparse.Namespace, branch_name: str) -> dict | None:
    if not args.open_pr:
        return None

    run(["git", "push", "-u", "origin", branch_name], cwd=repo_dir)
    pr_json = run(
        [
            "gh",
            "pr",
            "create",
            "--base",
            args.base_branch,
            "--head",
            branch_name,
            "--title",
            args.pr_title,
            "--body",
            args.pr_body,
            "--json",
            "number,url",
        ],
        cwd=repo_dir,
    )
    return json.loads(pr_json)


def observe_merge(repo_dir: Path, pr_number: int) -> dict:
    info = json.loads(
        run(
            [
                "gh",
                "pr",
                "view",
                str(pr_number),
                "--json",
                "number,url,state,mergeStateStatus,isDraft",
            ],
            cwd=repo_dir,
        )
    )
    if info.get("state") == "MERGED":
        return {"status": "merged", "details": info}
    if info.get("state") == "CLOSED":
        return {"status": "closed", "details": info}
    return {"status": "waiting_external", "details": info}


def main() -> None:
    parser = argparse.ArgumentParser(description="Sync shared .github standards into consumer repositories")
    parser.add_argument("--repo", action="append", default=[], help="Repository name (repeatable)")
    parser.add_argument("--create-branch", action="store_true", help="Create per-repo branch before commit")
    parser.add_argument("--open-pr", action="store_true", help="Push and open PR for each changed repository")
    parser.add_argument("--track-merge-status", action="store_true", help="Observe each opened PR once")
    parser.add_argument("--advance-std-sha", action="store_true", help="Write current bijux-std commit SHA pin into each target repo")
    parser.add_argument("--couple-docs-pin", action="store_true", help="Explicitly advance the documentation pin with the runtime pin")
    parser.add_argument("--base-branch", default="main", help="PR base branch")
    parser.add_argument("--branch-prefix", default="chore/github-standards-sync", help="Branch prefix")
    parser.add_argument("--commit-message", default="chore(github): sync shared standards and generated config", help="Commit message")
    parser.add_argument("--pr-title", default="chore(github): sync shared standards and generated config", help="PR title")
    parser.add_argument("--pr-body", default="Synchronize shared .github templates from bijux-std and regenerate repository-local config files.", help="PR body")
    args = parser.parse_args()
    if args.couple_docs_pin and not args.advance_std_sha:
        parser.error("--couple-docs-pin requires --advance-std-sha")
    if args.open_pr and not args.create_branch:
        parser.error("--open-pr requires --create-branch")
    if args.track_merge_status and not args.open_pr:
        parser.error("--track-merge-status requires --open-pr")

    repos = args.repo or DEFAULT_REPOS
    manifest = load_manifest()
    WORKFLOW_EXECUTION.validate_manifest(manifest, ["bijux-std", *repos])
    if len(set(repos)) != len(repos) or "bijux-std" in repos:
        raise ValueError("targets must be distinct consumers; canonical source is not a target")
    safety = WORKFLOW_EXECUTION.synchronization
    source_identity = safety.admit_checkout(STD_REPO, "bijux-std")
    identities = {}
    physical = {STD_REPO.resolve()}
    common = {source_identity["common"]}
    for repo in repos:
        repo_dir = resolve_repository_checkout(repo)
        identity = safety.admit_checkout(repo_dir, repo)
        if identity["root"] in physical or identity["common"] in common:
            raise ValueError("targets must have distinct physical checkout and Git identities")
        physical.add(identity["root"])
        common.add(identity["common"])
        branch_name = f"{args.branch_prefix}/{repo}"
        run(["git", "check-ref-format", "--branch", args.base_branch], cwd=repo_dir)
        run(["git", "check-ref-format", "--branch", branch_name], cwd=repo_dir)
        intended = branch_name if args.create_branch and identity["branch"] == branch_name else args.base_branch
        if identity["branch"] != intended:
            raise ValueError(f"target branch must be {intended}: {repo}")
        if args.create_branch and identity["branch"] != branch_name:
            existing = run(["git", "branch", "--list", branch_name], cwd=repo_dir)
            if existing and run(["git", "rev-parse", branch_name], cwd=repo_dir) != identity["head"]:
                raise ValueError(f"existing intended branch diverges from the checked-out base: {repo}")
        safety.refuse_legacy_trees(repo_dir, repo)
        if os.path.lexists(repo_dir / ".github/standards/dependency-notification-source.json"):
            raise ValueError("preserve independent exceptional policy authority; use its source-owned composition writer")
        identities[repo] = identity
    # Derive the complete generated path set without writing source or consumer files.
    renderer = WORKFLOW_EXECUTION.source_loading.load_script(
        STD_REPO / ".github/scripts/render_repo_configs.py", __name__ + ".renderer"
    )
    owned_paths = {}
    reviewed_plans = {}
    for repo in repos:
        prepare_runtime_workflows(find_repo_config(manifest, repo), manifest)
        prepared, absent = WORKFLOW_EXECUTION.verification.expected_projection(STD_REPO, identities[repo]["root"], repo)
        owned = set(prepared) | absent | {".github/bijux-std-shared.sha256", ".github/scripts/workflow_execution.py"}
        if args.advance_std_sha:
            owned.add(PIN_PATH)
            if args.couple_docs_pin:
                owned.add(DOCS_PIN_PATH)
        safety.admit_paths(identities[repo]["root"], owned)
        WORKFLOW_EXECUTION.retired_package_workflows.plan_retirement(identities[repo]["root"], repo)
        qualified_legacy_policy_helper(identities[repo]["root"])
        if args.advance_std_sha:
            validate_pin_adoption(repo, source_identity["head"], preserve_docs=not args.couple_docs_pin)
        owned_paths[repo] = owned
        modes = WORKFLOW_EXECUTION.verification.expected_file_modes(STD_REPO, repo, prepared)
        reviewed = {relative: (body, modes[relative]) if body is not None else None
                    for relative, body in prepared.items()}
        for relative in owned:
            reviewed.setdefault(relative, None)
        checksum = "".join(f"{hashlib.sha256(body).hexdigest()}  {relative}\n"
                           for relative, body in sorted(prepared.items())
                           if body is not None and relative.startswith((".github/", ".bijux/")))
        reviewed[".github/bijux-std-shared.sha256"] = (checksum.encode(), False)
        if args.advance_std_sha:
            reviewed[PIN_PATH] = ((source_identity["head"] + "\n").encode(), False)
            if args.couple_docs_pin:
                reviewed[DOCS_PIN_PATH] = ((source_identity["head"] + "\n").encode(), False)
        safety.admit_reviewed_bytes(identities[repo]["root"], reviewed)
        reviewed_plans[repo] = reviewed
    std_sha = run(["git", "rev-parse", "HEAD"], cwd=STD_REPO)
    WORKFLOW_EXECUTION.validate_source_snapshots(STD_REPO)

    pr_records: list[tuple[str, int, str]] = []
    changed_repos: list[str] = []

    for repo in repos:
        repo_dir = resolve_repository_checkout(repo)
        if safety.admit_checkout(repo_dir, repo) != identities[repo]:
            raise ValueError(f"target identity changed after fleet preflight: {repo}")
        if safety.admit_checkout(STD_REPO, "bijux-std") != source_identity:
            raise ValueError("canonical source changed after fleet preflight")
        branch_name = f"{args.branch_prefix}/{repo}"
        if args.create_branch:
            ensure_branch(repo_dir, branch_name)
        sync_repo_files(repo, manifest, expected_branch=branch_name if args.create_branch else args.base_branch)
        renderer.render_repo(repo, manifest)
        refresh_shared_checksums(repo_dir, repo)

        if args.advance_std_sha:
            write_std_pin(repo, std_sha, preserve_docs=not args.couple_docs_pin)

        verify_shared_checksums(repo_dir, repo)

        if not safety.commit_paths(repo_dir, owned_paths[repo], args.commit_message, reviewed=reviewed_plans[repo]):
            continue
        changed_repos.append(repo)

        pr_info = create_pr(repo_dir, args, branch_name)
        if pr_info:
            pr_records.append((repo, pr_info["number"], pr_info["url"]))

    print("changed_repositories:")
    for repo in changed_repos:
        print(f"  - {repo}")

    if args.track_merge_status and pr_records:
        print("merge_status:")
        for repo, pr_number, pr_url in pr_records:
            result = observe_merge(resolve_repository_checkout(repo), pr_number)
            print(f"  - {repo}: {result['status']} ({pr_url})")


if __name__ == "__main__":
    main()
