#!/usr/bin/env python3
"""Record a required native tool at the existing executable admission boundary."""
import os
from pathlib import Path
import sys
import uuid

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from gate_reporting.execution import write_json
from gate_reporting.identity import require, tool

if __name__ == "__main__":
    root = Path(os.environ.get("BIJUX_GATE_SOURCE_ROOT", Path.cwd())).resolve()
    output = Path(os.environ["BIJUX_GATE_REPORT_DIR"]).absolute()
    require(output.is_relative_to(root / "artifacts") and not any(path.is_symlink() for path in (output, *output.parents)),
            "Tool observations require ordinary repository artifacts")
    output.mkdir(parents=True, exist_ok=True)
    name = sys.argv[1]
    command = [name, "nextest", "--version"] if name == "cargo-nextest" else [name, "--version"]
    value = tool(command)
    value.update(parent_selection_sha256=os.environ.get("BIJUX_GATE_SELECTION_SHA256"),
                 make_target=os.environ.get("BIJUX_GATE_TARGET"))
    write_json(output / ("tool-" + uuid.uuid4().hex + ".json"), value)
