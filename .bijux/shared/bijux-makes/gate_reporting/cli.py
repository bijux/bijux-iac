"""Report the existing Make selection and run it with native outcome observers."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from .execution import run, write_json
from .make_graph import discover


def main(arguments=None):
    import sys
    arguments = list(sys.argv[1:] if arguments is None else arguments)
    if arguments == ["make-entrypoint"]:
        assignments = json.loads(os.environ["BIJUX_GATE_ASSIGNMENTS"])
        if not isinstance(assignments, list) or not all(isinstance(value, str) for value in assignments):
            raise ValueError("GATE_ASSIGNMENTS_JSON must be an array of native Make assignments")
        arguments = [os.environ["BIJUX_GATE_OPERATION"].removeprefix("gate-")]
        arguments += ["--repo", os.environ["BIJUX_GATE_ROOT"], "--makefile", os.environ["BIJUX_GATE_MAKEFILE"],
                      "--directory", os.environ["BIJUX_GATE_DIRECTORY"],
                      "--make", os.environ["BIJUX_GATE_MAKE"], "--output", os.environ["BIJUX_GATE_OUTPUT"],
                      "--policy", os.environ["BIJUX_GATE_POLICY"], "--jobs", os.environ["BIJUX_GATE_JOBS"]]
        for target in os.environ["BIJUX_GATE_GOALS"].split():
            arguments += ["--target", target]
        for assignment in assignments:
            arguments += ["--set", assignment]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("plan", "run"))
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument("--makefile", type=Path, default=Path("Makefile"))
    parser.add_argument("--directory", type=Path)
    parser.add_argument("--make", default="make")
    parser.add_argument("--target", action="append", required=True)
    parser.add_argument("--set", action="append", default=[])
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--policy", choices=("fail-fast", "collect-all"), default="fail-fast")
    parser.add_argument("--jobs", type=int, default=1)
    parser.add_argument("--timeout", type=float)
    options = parser.parse_args(arguments)
    root = options.repo.resolve()
    output = root / options.output
    graph = discover(root, root / options.makefile, options.target, output / "discovery", make=options.make,
                     assignments=options.set, directory=options.directory)
    write_json(output / "graph.json", graph)
    if options.operation == "plan":
        print(json.dumps({"selection": str(output / "graph.json"), "executed": False}))
        return 0
    decision = run(graph, output / "execution", policy=options.policy, jobs=options.jobs, timeout=options.timeout)
    print(json.dumps({"decision": str(output / "execution/decision.json"),
                      "selected_gate_passed": decision["selected_gate_passed"],
                      "complete_required_decision": decision["complete_required_decision"], "release_decision": False}))
    return 0 if decision["selected_gate_passed"] else 2
