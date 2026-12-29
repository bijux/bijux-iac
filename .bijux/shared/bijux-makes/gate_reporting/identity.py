"""Bind observed source, configuration, tools and reusable artifact bytes."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def file_digest(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def source(root):
    root = Path(root).resolve()
    git = lambda *args: subprocess.check_output(["git", "-C", str(root), *args], text=True).strip()
    require(Path(git("rev-parse", "--show-toplevel")).resolve() == root, "Gate source must be its actual repository root")
    head = git("rev-parse", "HEAD")
    tracked = set(subprocess.check_output(["git", "-C", str(root), "ls-files", "-z"]).decode().split("\0")) - {""}
    untracked = set(subprocess.check_output(["git", "-C", str(root), "ls-files", "--others", "--exclude-standard", "-z"]).decode().split("\0")) - {""}
    inputs = {}
    for name in sorted(tracked | {p for p in untracked if not p.startswith("artifacts/")}):
        path = root / name
        if path.is_symlink():
            resolved = path.resolve()
            require(resolved.is_relative_to(root) and resolved.is_file(),
                    "Source links require bound in-repository regular file bytes")
            inputs[name] = {"kind": "symlink", "target": os.readlink(path),
                            "resolved": str(resolved.relative_to(root)), "sha256": file_digest(resolved)}
        elif path.is_file():
            inputs[name] = {"kind": "file", "sha256": file_digest(path), "executable": bool(path.stat().st_mode & 0o111)}
        else:
            inputs[name] = {"kind": "missing"}
    changed = git("diff", "HEAD", "--name-only")
    return {"commit": head, "snapshot_sha256": digest(inputs),
            "dirty": bool(changed or any(not name.startswith("artifacts/") for name in untracked)), "inputs": inputs}


def tool(argv, *, cwd=None):
    import shutil
    executable = shutil.which(argv[0])
    if executable is None:
        return {"command": argv, "status": "unavailable", "reason": "executable not found"}
    path = Path(executable).resolve()
    try:
        result = subprocess.run([executable, *argv[1:]], cwd=cwd, text=True, capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as error:
        return {"command": argv, "status": "unavailable", "reason": type(error).__name__}
    return {"command": argv, "path": str(Path(executable).absolute()), "realpath": str(path), "sha256": file_digest(path),
            "status": "available" if result.returncode == 0 else "failed",
            "exit_code": result.returncode, "version": result.stdout.strip(), "diagnostic": result.stderr.strip()}


def artifact_context(*, source_identity, lockfiles, compiler, target, features, configuration):
    require(isinstance(source_identity, dict) and {"commit", "snapshot_sha256"} <= set(source_identity), "Reusable artifact requires actual source identity")
    require(isinstance(lockfiles, dict) and lockfiles and isinstance(compiler, dict) and compiler.get("status") == "available"
            and isinstance(target, str) and target and isinstance(features, list)
            and all(isinstance(item, str) for item in features) and len(features) == len(set(features))
            and isinstance(configuration, dict), "Reusable artifact context is incomplete")
    return {"source": source_identity, "lockfiles": lockfiles, "compiler": compiler,
            "target": target, "features": sorted(features), "configuration": configuration}


def artifact_population(paths):
    require(isinstance(paths, list) and paths, "Reusable artifact population must be nonempty and distinct")
    population, names, physical = [], set(), set()
    for submitted in paths:
        require(isinstance(submitted, (str, os.PathLike)), "Reusable artifact path must be a filesystem name")
        name = os.fspath(submitted)
        require(isinstance(name, str) and name, "Reusable artifact path must be a nonempty filesystem name")
        path = Path(name).absolute()
        require(path.is_file() and not path.is_symlink(), "Reusable artifact must be a regular file")
        path = path.resolve()
        identity = path.stat()
        key = (identity.st_dev, identity.st_ino)
        require(str(path) not in names and key not in physical, "Reusable artifact population contains path or physical aliases")
        names.add(str(path))
        physical.add(key)
        population.append((name, path))
    return population


def artifact_receipt(paths, context):
    population = artifact_population(paths)
    members = {str(path): {"sha256": file_digest(path), "size": path.stat().st_size} for _, path in population}
    require(len(members) == len(paths), "Reusable artifact population differs from its submitted members")
    return {"schema_version": 1, "context": context, "context_sha256": digest(context), "members": members}


def verify_artifacts(receipt, context):
    require(isinstance(receipt, dict) and set(receipt) == {"schema_version", "context", "context_sha256", "members"}
            and type(receipt["schema_version"]) is int and receipt["schema_version"] == 1,
            "Unsupported or incomplete reusable artifact receipt")
    require(receipt["context_sha256"] == digest(receipt["context"]) == digest(context),
            "Reusable artifact source, locks, compiler, target, features or configuration differ")
    require(isinstance(receipt["members"], dict) and receipt["members"], "Reusable artifact members are unavailable")
    require(all(isinstance(name, str) and Path(name).is_absolute() for name in receipt["members"]),
            "Recorded reusable artifact names must be absolute filesystem paths")
    population = artifact_population(list(receipt["members"]))
    for name, path in population:
        expected = receipt["members"][name]
        require(isinstance(expected, dict) and type(expected.get("size")) is int
                and expected == {"sha256": file_digest(path), "size": path.stat().st_size},
                "Reusable artifact bytes differ from their producer receipt")
    return sorted(str(path) for _, path in population)
