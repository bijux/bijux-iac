"""Retain an explicit failed admission when an optional native observer cannot run."""
import os
from pathlib import Path
import uuid

from .execution import write_json
from .identity import require


def record(directory, component, error):
    root = Path(os.environ.get("BIJUX_GATE_SOURCE_ROOT", Path.cwd())).resolve()
    output = Path(directory).absolute()
    require(output.is_relative_to(root / "artifacts") and not any(p.is_symlink() for p in (output, *output.parents)),
            "Native refusal reports require ordinary repository artifacts")
    output.mkdir(parents=True, exist_ok=True)
    write_json(output / (component + "-refusal-" + uuid.uuid4().hex + ".json"), {
        "schema_version": 1, "component": component, "status": "unavailable",
        "reason": str(error), "selected_gate_passed": False, "complete_required_decision": False,
        "release_decision": False})
