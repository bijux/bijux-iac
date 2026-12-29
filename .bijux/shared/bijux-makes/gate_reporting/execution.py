"""Observe physical recipes while GNU Make retains dependency and failure policy."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time
import uuid

from .identity import digest, file_digest, require, source
from .membership import aggregate
from .native_reports import collect, expected as expected_native


def write_json(path, value):
    path = Path(path)
    pending = path.with_suffix(".pending")
    pending.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")
    pending.replace(path)


def shell(arguments):
    """Delegate the original shell invocation; never interpret recipe text ourselves."""
    target = os.environ.get("BIJUX_GATE_TARGET", "")
    directory = os.environ.get("BIJUX_GATE_DIRECTORY", "")
    require(directory, "Missing native Make shell directory")
    config = json.loads(Path(os.environ["BIJUX_GATE_OBSERVER"]).read_text())
    command = [config["shell"], *arguments]
    if not target:
        os.execvpe(command[0], command, os.environ)
    identifier = uuid.uuid4().hex
    event_path = Path(config["events"]) / (identifier + ".json")
    event = {"target": target, "directory": directory, "selection_sha256": config["selection_sha256"],
             "command_sha256": digest(command), "started_ns": time.time_ns(), "status": "running"}
    write_json(event_path, event)
    logger_code = 0
    log = None
    log_path = Path(config["logs"]) / (identifier + ".log")
    try:
        log = log_path.open("xb")
    except OSError:
        logger_code = 74
    descriptors = []
    match = re.search(r"--jobserver-auth=(\d+),(\d+)", os.environ.get("MAKEFLAGS", ""))
    if match:
        for descriptor in map(int, match.groups()):
            try:
                os.fstat(descriptor)
                descriptors.append(descriptor)
            except OSError:
                pass
    started = time.monotonic()
    try:
        environment = dict(os.environ, BIJUX_GATE_TARGET=target)
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, pass_fds=descriptors, env=environment)
        while block := process.stdout.read(65536):
            if log:
                try:
                    log.write(block)
                except OSError:
                    logger_code = 74
            try:
                sys.stdout.buffer.write(block)
                sys.stdout.buffer.flush()
            except (OSError, BrokenPipeError):
                logger_code = 74
        code = process.wait()
    except OSError:
        code = 127
    finally:
        if log:
            try:
                log.close()
            except OSError:
                logger_code = 74
    if not log_path.is_file() or log_path.is_symlink():
        logger_code = 74
    event.update(log_sha256=file_digest(log_path) if logger_code == 0 else None,
                 status="passed" if code == 0 and logger_code == 0 else "failed", exit_code=code,
                 logger_exit_code=logger_code, elapsed_seconds=time.monotonic() - started)
    write_json(event_path, event)
    return code if code > 0 else (128 - code if code < 0 else logger_code)


def recipe_count(row, one_shell):
    logical, continued = 0, False
    for line in row["recipes"]:
        if not continued and line.lstrip("@+- ").strip():
            logical += 1
        continued = line.endswith("\\")
    return min(logical, 1) if one_shell else logical


def run(graph, output, *, policy="fail-fast", jobs=1, timeout=None):
    """Execute the selected native graph once and retain incomplete work explicitly."""
    require(policy in {"fail-fast", "collect-all"} and type(jobs) is int and jobs > 0,
            "Explicit native Make execution policy is required")
    root = Path(graph["root"])
    output = Path(output).absolute()
    require(output.is_relative_to(root / "artifacts") and not any(p.is_symlink() for p in (output, *output.parents)),
            "Execution output must stay under ordinary repository artifacts")
    require(source(root) == graph["source"], "Source changed after effective selection")
    output.mkdir(parents=True, exist_ok=False)
    events, logs = output / "events", output / "recipes"
    events.mkdir()
    logs.mkdir()
    selected = {name: {**row, "directory": graph["directory"], "one_shell": graph["one_shell"]}
                for name, row in graph["targets"].items()}
    physical_ids = {(graph["directory"], name): name for name in graph["targets"]}
    for child in graph["children"]:
        for name, row in child["graph"]["targets"].items():
            identifier = child["id"] + "/" + name
            require((child["graph"]["directory"], name) not in physical_ids, "Ambiguous physical child Make membership")
            physical_ids[(child["graph"]["directory"], name)] = identifier
            selected[identifier] = {**row, "directory": child["graph"]["directory"],
                "one_shell": child["graph"]["one_shell"],
                "prerequisites": [child["id"] + "/" + value for value in row["prerequisites"]],
                "order_only": [child["id"] + "/" + value for value in row["order_only"]]}
    scope = {"kind": "selected-targets"}
    if graph["children"]:
        packages = sorted(child["package"] for child in graph["children"])
        scope = {"kind": "workspace" if set(packages) == set(graph["configuration"]["packages"].split()) else "packages",
                 "packages": packages, "targets": graph["goals"]}
    selection = {"schema_version": 1, "source": graph["source"], "scope": scope,
                 "coverage": "complete-configured-scope", "obligations": [
                     {"id": name, "prerequisites": row["prerequisites"], "order_only": row["order_only"]}
                     for name, row in selected.items()], "exclusions": graph["exclusions"],
                 "tools": [graph["make"]], "native_configuration": graph["configuration"],
                 "entrypoint": graph["entrypoint"], "goals": graph["goals"], "assignments": graph["assignments"],
                 "native_required_population": expected_native(graph),
                 "policy": {"failure": policy, "jobs": jobs}}
    selection_hash = digest(selection)
    write_json(output / "selection.json", selection)
    observer = output / "observer.json"
    write_json(observer, {"shell": graph["configuration"]["shell"], "events": str(events), "logs": str(logs),
                          "selection_sha256": selection_hash})
    wrapper = Path(__file__).resolve().parents[1] / "scripts/gate_shell.py"
    # GNU Make treats .ONESHELL prefixes according to the shell basename. Keep
    # that native identity while the launcher delegates to the source observer.
    launcher_directory = output / "shell"
    launcher_directory.mkdir()
    launcher = launcher_directory / Path(graph["configuration"]["shell"]).name
    require(launcher.name not in {"", ".", ".."}, "Missing native Make shell identity")
    launcher.write_text("#!/usr/bin/env python3\nimport os, sys\n"
                        + "os.execv(sys.executable, [sys.executable, " + repr(str(wrapper)) + ", *sys.argv[1:]])\n")
    launcher.chmod(0o755)
    shell_flags = graph["configuration"]["shell_flags"]
    require(shell_flags and "$" not in shell_flags, "Dynamic shell flags need a product-owned receipt adapter")
    command = [graph["make"]["path"], "--no-print-directory", "-j", str(jobs),
               *( ["-k"] if policy == "collect-all" else []), "-f", str(root / graph["entrypoint"]),
               *graph["assignments"], "SHELL=" + str(launcher), ".SHELLFLAGS=" + shell_flags,
               "--eval=export BIJUX_GATE_TARGET = $@",
               "--eval=export BIJUX_GATE_DIRECTORY = $(CURDIR)", *graph["goals"]]
    environment = dict(os.environ, BIJUX_GATE_OBSERVER=str(observer), LANG="C", LC_ALL="C",
                       BIJUX_GATE_SOURCE_ROOT=str(root), BIJUX_GATE_REPORT_DIR=str(output / "native"),
                       BIJUX_GATE_SELECTION_SHA256=selection_hash)
    started, cancelled = time.monotonic(), False
    with (output / "make.log").open("wb") as log:
        process = subprocess.Popen(command, cwd=graph["directory"], env=environment, stdout=log, stderr=subprocess.STDOUT,
                                   start_new_session=True)
        try:
            code = process.wait(timeout=timeout)
        except (subprocess.TimeoutExpired, KeyboardInterrupt):
            cancelled = True
            os.killpg(process.pid, signal.SIGTERM)
            try:
                code = process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                code = process.wait()
    rows = []
    for path in sorted(events.glob("*.json")):
        row = json.loads(path.read_text())
        if row["status"] == "passed":
            log_path = logs / (path.stem + ".log")
            require(log_path.is_file() and not log_path.is_symlink() and file_digest(log_path) == row["log_sha256"],
                    "Required recipe log is missing or changed")
        rows.append(row)
    require(all(row["selection_sha256"] == selection_hash for row in rows), "Unbound native recipe observation")
    unexpected, by_target = [], {}
    for row in rows:
        identifier = physical_ids.get((row["directory"], row["target"]))
        if identifier is None:
            unexpected.append(row)
        else:
            by_target.setdefault(identifier, []).append(row)
    receipts = []
    for name, target in selected.items():
        physical = by_target.get(name, [])
        failed = any(row["status"] == "failed" for row in physical)
        running = any(row["status"] == "running" for row in physical)
        dependencies = target["prerequisites"] + target["order_only"]
        dependency_failed = any(row["id"] in dependencies and row["status"] != "passed" for row in receipts)
        expected = recipe_count(target, target["one_shell"])
        expected *= graph["utility_counts"].get(name, 1)
        dynamic = any("$(" in recipe or "${" in recipe for recipe in target["recipes"])
        reason = "Native Make completed the selected recipe population"
        if failed:
            status = "failed"
        elif running:
            status, reason = "cancelled", "Physical recipe started without a terminal receipt"
        elif dependency_failed:
            status, reason = "skipped-dependency", "A required native prerequisite did not pass"
        elif expected and (not physical or (not dynamic and len(physical) != expected)):
            status, reason = ("cancelled" if cancelled else "not-run-policy"), "Native Make did not execute every selected recipe"
        elif not expected and target["phony"] and not dependencies:
            status, reason = "disabled", "Native hook has no configured recipe or prerequisite"
        else:
            status = "passed"
        receipts.append({"id": name, "selection_sha256": selection_hash, "status": status,
                         "reason": reason, "exit_code": 0 if status == "passed" else 1,
                         "logger_exit_code": max([row.get("logger_exit_code", 0) for row in physical], default=0),
                         "physical_recipes": physical, "expected_recipe_count": expected})
    result = aggregate(selection, receipts)
    try:
        native = collect(graph, output / "native", selection_hash)
    except (OSError, ValueError) as error:
        native = {"selected_tests_passed": False, "complete_native_tests": False, "admission_error": str(error)}
    result["native_tests"] = native
    if not native["selected_tests_passed"]:
        result["selected_gate_passed"] = False
    if not native["complete_native_tests"]:
        result.update(complete_required_decision=False, complete_workspace=False)
    result.update(native_make_exit_code=code, cancelled=cancelled, elapsed_seconds=time.monotonic() - started,
                  unsupported_recursive_recipes=unexpected)
    terminal_source = source(root)
    source_unchanged = terminal_source == graph["source"]
    if code != 0 or cancelled or unexpected or not source_unchanged:
        result.update(selected_gate_passed=False, complete_required_decision=False, complete_workspace=False)
    result["source_unchanged"] = source_unchanged
    write_json(output / "receipts.json", receipts)
    write_json(output / "decision.json", result)
    return result
