"""Capture the finite canonical inputs required for repository governance projection."""
from __future__ import annotations

import hashlib
import ast
import json
import os
import stat
from pathlib import Path, PurePosixPath

from .schema import validate_inventory
from .source_loading import MODULE_ORDER, load_script

SNAPSHOT_DIRECTORY = ".github/standards/workflow-sources"
BASE_WORKFLOWS = ("bijux-std", "automerge-pr")
AUTHORED_WORKFLOW_SOURCES = {"bijux-std": f"{SNAPSHOT_DIRECTORY}/bijux-std.yml",
                           "automerge-pr": ".github/workflows/automerge-pr.yml"}
ROSTER_EXCLUSIONS = {
    "synchronization": {"bijux-std": "canonical source is never a consumer target"},
    "documentation": {"bijux-ontology": "product-owned CI without documentation publication"},
}


def read_owned(root: Path, relative: str) -> bytes:
    """Reject path aliases rather than silently expanding the source authority."""
    path = PurePosixPath(relative)
    if path.is_absolute() or any(part in {".", ".."} for part in path.parts):
        raise ValueError(f"canonical source path must be bounded: {relative}")
    root = root.resolve()
    current = root
    for part in path.parts:
        current = current / part
        if current.is_symlink():
            raise ValueError(f"canonical source path must not be a symlink: {relative}")
    mode = current.stat()
    if not stat.S_ISREG(mode.st_mode) or mode.st_nlink != 1:
        raise ValueError(f"canonical source requires an unaliased regular file: {relative}")
    return current.read_bytes()


def owning_scripts(source_root: Path):
    """Load current owning generator bytes with explicit source selection restored afterwards."""
    source_root = source_root.resolve()
    previous = os.environ.get("BIJUX_STD_REPO")
    os.environ["BIJUX_STD_REPO"] = str(source_root)
    try:
        sync = load_script(source_root / ".github/scripts/sync_github_standards.py", "bijux_canonical_sync")
        renderer = load_script(source_root / ".github/scripts/render_repo_configs.py", "bijux_canonical_renderer")
    finally:
        if previous is None:
            os.environ.pop("BIJUX_STD_REPO", None)
        else:
            os.environ["BIJUX_STD_REPO"] = previous
    return sync, renderer


def compare_repository_rosters(source_root: Path, sync, manifest: dict) -> dict:
    """Compare independently owned scopes and require explicit intentional exclusions."""
    builder = ast.parse(read_owned(source_root, ".github/scripts/build_repo_manifest.py"))
    rosters = [ast.literal_eval(node.value) for node in builder.body
               if isinstance(node, ast.Assign)
               and any(isinstance(target, ast.Name) and target.id == "MANAGED_REPOSITORIES" for target in node.targets)]
    if len(rosters) != 1 or not isinstance(rosters[0], list) or not all(isinstance(name, str) for name in rosters[0]):
        raise ValueError("generation repository roster requires one literal named declaration")
    selected_policy = sync.WORKFLOW_EXECUTION
    exclusions_by_scope = selected_policy.canonical_sources.ROSTER_EXCLUSIONS
    declarations = {
        "generation": rosters[0],
        "synchronization": sync.DEFAULT_REPOS,
        "governance": [entry["name"] for entry in manifest["repositories"]],
        "documentation": list(selected_policy.docs_routing.DOCUMENTATION_REPOSITORIES),
    }
    for name, values in declarations.items():
        if not values or len(values) != len(set(values)):
            raise ValueError(f"repository roster must be nonempty and distinct: {name}")
    generated = set(declarations["generation"])
    if generated != set(declarations["governance"]):
        raise ValueError("generation and governance repository rosters differ")
    for name, exclusions in exclusions_by_scope.items():
        if not set(exclusions) <= generated or set(declarations[name]) != generated - set(exclusions):
            raise ValueError(f"repository roster differs from declared exclusions: {name}")
    return {**{name: sorted(values) for name, values in declarations.items()},
            "intentional_exclusions": exclusions_by_scope}


def capture_sources(source_root: Path) -> dict[str, bytes]:
    """Derive snapshot bytes; this function neither writes nor certifies acceptance."""
    sync, _ = owning_scripts(source_root)
    manifest_path = ".github/standards/repo-config.manifest.json"
    manifest = json.loads(read_owned(source_root, manifest_path))
    validate_inventory(manifest["workflow_inventory"])
    standalone = json.loads(read_owned(source_root, ".github/standards/workflow-inventory.json"))
    if standalone != manifest["workflow_inventory"]:
        raise ValueError("canonical workflow inventory differs from manifest inventory")
    rosters = compare_repository_rosters(source_root, sync, manifest)
    paths = {source for source, _ in sync.BASE_FILE_MAPPINGS
             if not source.startswith(SNAPSHOT_DIRECTORY + "/")
             and source != ".github/bijux-std-shared.sha256"}
    paths.update(entry["source"] for entry in manifest["workflow_inventory"]["managed_workflows"])
    # Std's canonical authored workflow stays authoritative when its runtime projection changes.
    paths.update(AUTHORED_WORKFLOW_SOURCES.values())
    # Bind the exact historical reusable callee independently of its next source.
    paths.add(f"{SNAPSHOT_DIRECTORY}/accepted-producer-signing.yml")
    standard = next(entry for entry in manifest['repositories'] if entry['name'] == 'bijux-std')
    owned = standard.get('repository_owned_workflows', [])
    if (not isinstance(owned, list) or any(not isinstance(path, str) for path in owned)
            or len(set(owned)) != len(owned)):
        raise ValueError('Std repository-owned workflow sources require distinct explicit paths')
    for relative in owned:
        path = PurePosixPath(relative)
        if path.parent != PurePosixPath('.github/workflows') or path.suffix not in {'.yml', '.yaml'} or str(path) != relative:
            raise ValueError('Std repository-owned workflow source must use its canonical workflow path')
        paths.add(relative)
    paths.update(f".github/scripts/workflow_execution/{name}.py" for name in (*MODULE_ORDER, "__init__"))
    paths.update({manifest_path, ".github/scripts/check_workflow_projection.py",
                  "shared/bijux-checks/scripts/verify-accepted-source.sh",
                  "shared/bijux-gh/rulesets/main-branch-protection.json",
                  "shared/bijux-gh/required-status-checks.md"})
    paths.update({'shared/bijux-checks/bijux-std-checks.yml', 'shared/bijux-checks/update-bijux-std.sh'})
    paths.update(path.relative_to(source_root).as_posix()
                 for path in (source_root / 'shared/bijux-ci').rglob('*')
                 if path.is_file() and '__pycache__' not in path.parts and path.suffix != '.pyc')
    for directory in ('shared/bijux-gh/policy','shared/bijux-gh/ci'):
        paths.update(path.relative_to(source_root).as_posix() for path in (source_root / directory).rglob('*')
                     if path.is_file() and '__pycache__' not in path.parts and path.suffix != '.pyc')
    inputs = {relative: read_owned(source_root, relative) for relative in sorted(paths)}
    record = {"schema": 1, "inputs": {relative: hashlib.sha256(body).hexdigest()
                                       for relative, body in inputs.items()},
              "input_structure": {relative: {"type": "regular", "executable": bool((source_root / relative).stat().st_mode & 0o111)}
                                  for relative in inputs},
              "repository_rosters": rosters,
              "consumer_pin_provenance": {
                  entry["name"]: {"role": "captured-consumer-state-not-current-authority",
                                  "runtime_sha": entry.get("pinned_std_sha"),
                                  "capture": entry.get("capture_provenance")}
                  for entry in manifest["repositories"]}}
    result = {f"{SNAPSHOT_DIRECTORY}/{name}.yml": inputs[AUTHORED_WORKFLOW_SOURCES[name]]
              for name in BASE_WORKFLOWS}
    result[f"{SNAPSHOT_DIRECTORY}/source-manifest.json"] = (json.dumps(record, indent=2, sort_keys=True) + "\n").encode()
    return result


def validate_source_snapshots(source_root: Path) -> None:
    for relative, expected in capture_sources(source_root).items():
        if read_owned(source_root, relative) != expected:
            raise ValueError(f"stale canonical source snapshot: {relative}")
