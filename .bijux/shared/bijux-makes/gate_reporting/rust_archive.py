"""Bind native nextest archives before any consumer extracts or executes them."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess

from .execution import write_json
from .identity import artifact_receipt, require, source, verify_artifacts
from .nextest_observer import BUILD, RUNTIME, arguments, contain_build, context


def produce(root, command, output):
    root, output = Path(root).resolve(), Path(output).absolute()
    require(output.is_relative_to(root / "artifacts") and not any(p.is_symlink() for p in (output, *output.parents)),
            "Compiled archive producer output must stay under ordinary repository artifacts")
    output.mkdir(parents=True, exist_ok=False)
    rows = arguments(command)
    contain_build(root, command)
    before = source(root)
    listed = subprocess.check_output([command[0], "nextest", "list",
        *sum([row for row in rows if row[0] not in RUNTIME], []), "--message-format", "json"], cwd=root, text=True)
    inventory = json.loads(listed)
    producer_context = context(root, command, inventory)
    archive = output / "tests.tar.zst"
    compile_rows = [row for row in rows if row[0] in BUILD | {"--config-file", "--profile", "-P"}]
    subprocess.run([command[0], "nextest", "archive", *sum(compile_rows, []), "--archive-file", str(archive)], cwd=root, check=True)
    require(before == source(root) and producer_context == context(root, command, inventory),
            "Native archive producer source or build context changed")
    receipt = {"schema_version": 1, "inventory": inventory, "archive": artifact_receipt([archive], producer_context)}
    write_json(output / "producer.json", receipt)
    return output / "producer.json"


def verify(root, command, receipt_path):
    root = Path(root).resolve()
    receipt_path = Path(receipt_path).absolute()
    require(receipt_path.is_relative_to(root / "artifacts") and receipt_path.is_file() and not receipt_path.is_symlink(),
            "Reused Rust archives need a retained repository producer receipt")
    receipt = json.loads(receipt_path.read_text())
    require(isinstance(receipt, dict) and set(receipt) == {"schema_version", "inventory", "archive"}
            and type(receipt["schema_version"]) is int and receipt["schema_version"] == 1,
            "Incomplete native Rust archive producer receipt")
    actual_context = context(root, command, receipt["inventory"])
    paths = verify_artifacts(receipt["archive"], actual_context)
    require(len(paths) == 1 and Path(paths[0]).is_relative_to(root / "artifacts") and paths[0].endswith(".tar.zst"),
            "A single bound native nextest archive is required")
    return paths[0]


def reuse_command(root, command, receipt_path, extraction):
    archive = verify(root, command, receipt_path)
    rows = arguments(command)
    return [command[0], "nextest", "run", *sum([row for row in rows if row[0] not in BUILD], []),
            "--archive-file", archive, "--extract-to", str(extraction), "--workspace-remap", str(Path(root).resolve())]
