#!/usr/bin/env python3
"""Admit immutable workflow job and step references through canonical YAML parsing."""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path, PurePosixPath

from workflow_execution.yaml_io import parse_workflow
from workflow_execution.schema import validate_inventory, validate_manifest
from workflow_execution.canonical_sources import AUTHORED_WORKFLOW_SOURCES, BASE_WORKFLOWS

PINNED_PATTERN = re.compile(
    r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*@[0-9a-f]{40}"
)


def manifest_managed_paths(manifest_path: Path, profile: str, repository: str | None) -> tuple[list[str], dict[str, str]]:
    """Select required paths from declarations, never from files that happen to exist."""
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(manifest, dict):
        raise ValueError("manifest must be an object")
    known = validate_inventory(manifest.get("workflow_inventory"))
    if profile == "source":
        if repository not in {None, "bijux-std"}:
            raise ValueError("source profile requires repository bijux-std")
        repository = "bijux-std"
    elif not repository:
        raise ValueError("consumer profile requires --repository")
    validate_manifest(manifest, [repository])
    repo = next(entry for entry in manifest["repositories"] if entry["name"] == repository)
    allowed = repo.get("workflow_allowlist")
    if (not isinstance(allowed, list) or any(not isinstance(name, str) or name not in known for name in allowed)
            or len(allowed) != len(set(allowed))):
        raise ValueError("workflow_allowlist must contain distinct canonical inventory names")
    required = {f".github/workflows/{name}.yml" for name in BASE_WORKFLOWS}
    excluded: dict[str, str] = {}
    for entry in manifest["workflow_inventory"]["managed_workflows"]:
        excluded[".bijux/" + entry["source"]] = "raw synchronized mirror; owned by projection/checksum integrity"
        if profile == "source":
            required.add(entry["source"])
        else:
            excluded[entry["source"]] = "source-only input; consumer validates its selected runtime"
        if entry["id"] in allowed:
            required.add(entry["consumer_runtime"])
        else:
            excluded[entry["consumer_runtime"]] = "not selected by repository workflow_allowlist"
    if profile == "source":
        required.update(AUTHORED_WORKFLOW_SOURCES.values())
    wrappers = repo.get("workflow_wrappers", {})
    if not isinstance(wrappers, dict) or set(wrappers) - {"ci", "verify"}:
        raise ValueError("workflow_wrappers must use the canonical ci/verify names")
    required.update(f".github/workflows/{name}.yml" for name, definition in wrappers.items() if definition is not None)
    owned = repo.get("repository_owned_workflows", [])
    if not isinstance(owned, list) or any(not isinstance(name, str) for name in owned) or len(owned) != len(set(owned)):
        raise ValueError("repository_owned_workflows must contain distinct workflow paths")
    for name in owned:
        path = PurePosixPath(name)
        if (path.parent != PurePosixPath(".github/workflows") or path.suffix not in {".yml", ".yaml"}
                or str(path) != name):
            raise ValueError("repository-owned workflow must use a canonical .github/workflows path")
        required.add(name)
    return sorted(required), excluded


def gather_workflow_files(raw_paths: list[str], *, allow_empty: bool = False) -> tuple[list[Path], list[str]]:
    files: list[Path] = []
    missing: list[str] = []
    seen: set[Path] = set()

    for raw_path in raw_paths:
        path = Path(raw_path)
        if not path.exists():
            missing.append(raw_path)
            continue
        if path.is_dir():
            recursive_matches = sorted(path.rglob("*.yml")) + sorted(path.rglob("*.yaml"))
            if not any(item.is_file() for item in recursive_matches) and not allow_empty:
                missing.append(f"no workflow files in directory: {raw_path}")
            for item in recursive_matches:
                if not item.is_file():
                    continue
                resolved = item.resolve()
                if resolved in seen:
                    continue
                seen.add(resolved)
                files.append(item)
            continue

        resolved = path.resolve()
        if resolved in seen:
            continue
        seen.add(resolved)
        files.append(path)

    return files, missing


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest-managed", type=Path, help="canonical repository manifest")
    parser.add_argument("--profile", choices=("source", "consumer", "workflow-free"))
    parser.add_argument("--repository", help="manifest repository name; required for consumer selection")
    parser.add_argument("paths", nargs="*", help="additional required files or directories of workflows")
    args = parser.parse_args()
    profile = args.profile or ("source" if args.manifest_managed else "explicit")
    required: list[str] = []
    excluded: dict[str, str] = {}
    try:
        if args.manifest_managed:
            if profile == "workflow-free":
                raise ValueError("workflow-free cannot replace a manifest-managed profile")
            required, excluded = manifest_managed_paths(args.manifest_managed, profile, args.repository)
        elif profile in {"source", "consumer"} or args.repository:
            raise ValueError("managed profile and repository selection require --manifest-managed")
        elif not args.paths and profile != "workflow-free":
            parser.error("provide workflow paths or --manifest-managed")
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1

    # Every runtime workflow present is inspected, including repository-owned optional inputs.
    # Required declarations remain in this list even when the directory is absent or partial.
    raw_paths = args.paths + required
    if args.manifest_managed and Path(".github/workflows").is_dir():
        raw_paths.append(".github/workflows")
    if profile == "workflow-free" and not args.paths and Path(".github/workflows").exists():
        raw_paths.append(".github/workflows")
    workflow_files, missing_paths = gather_workflow_files(raw_paths, allow_empty=profile == "workflow-free")
    violations = [f"missing path: {missing}" for missing in missing_paths]
    violations.extend(f"required workflow must be a file: {path}" for path in required
                      if Path(path).exists() and not Path(path).is_file())
    if profile == "workflow-free":
        if workflow_files:
            violations.append("workflow-free profile requires no workflow files")
    elif not workflow_files:
        violations.append("no workflow files inspected; select workflow-free explicitly when none are expected")
    outside: list[dict] = []
    for path in workflow_files:
        try:
            document = parse_workflow(path.read_bytes(), str(path))
            for job_name, job in document["jobs"].items():
                if not isinstance(job, dict):
                    raise ValueError(f"job {job_name!r} must be a mapping")
                if "container" in job:
                    container = job["container"]
                    outside.append({"path": str(path), "location": f"jobs.{job_name}.container",
                                    "kind": "job-container", "reference": container.get("image") if isinstance(container, dict) else container})
                services = job.get("services", {})
                if isinstance(services, dict):
                    for name, service in services.items():
                        outside.append({"path": str(path), "location": f"jobs.{job_name}.services.{name}",
                                        "kind": "service-container", "reference": service.get("image") if isinstance(service, dict) else service})
                references = []
                if "uses" in job:
                    references.append((f"jobs.{job_name}.uses", job["uses"]))
                steps = job.get("steps", [])
                if not isinstance(steps, list):
                    raise ValueError(f"job {job_name!r} steps must be a sequence")
                for index, step in enumerate(steps):
                    if not isinstance(step, dict):
                        raise ValueError(f"job {job_name!r} step {index} must be a mapping")
                    if "uses" in step:
                        references.append((f"jobs.{job_name}.steps[{index}].uses", step["uses"]))
                for location, reference in references:
                    if not isinstance(reference, str) or not reference:
                        violations.append(f"{path}:{location}: action reference must be a nonempty string")
                    elif reference.startswith("./") or reference.startswith("docker://"):
                        outside.append({"path": str(path), "location": location, "reference": reference,
                                        "kind": "local-reference" if reference.startswith("./") else "container-reference"})
                    elif not PINNED_PATTERN.fullmatch(reference) or any(
                        part in {".", ".."} for part in reference.split("@", 1)[0].split("/")
                    ):
                        violations.append(f"{path}:{location}: unpinned action reference '{reference}'")
        except (OSError, ValueError, RuntimeError) as error:
            violations.append(f"{path}: {error}")

    inspected = [str(path) for path in workflow_files]
    resolved = {path.resolve() for path in workflow_files}
    declared_files = {Path(path).resolve() for path in args.paths + required if Path(path).is_file()}
    print(json.dumps({"status": "failed" if violations else "passed", "profile": profile,
                      "repository": args.repository or ("bijux-std" if profile == "source" else None),
                      "required_inputs": sorted(set(args.paths + required)), "inspected_inputs": inspected,
                      "optional_inputs": [str(path) for path in workflow_files if path.resolve() not in declared_files],
                      "excluded_inputs": {path: reason for path, reason in sorted(excluded.items())
                                          if Path(path).resolve() not in resolved},
                      "outside_pin_guarantee": outside,
                      "pin_guarantee": "remote GitHub job/step uses references only; transitive action/composite internals and images remain under their owning policy"},
                     indent=2, sort_keys=True))
    if violations:
        print("Workflow action reference validation failed:", file=sys.stderr)
        for violation in violations:
            print(f"  - {violation}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
