"""Use native nextest JSON/JUnit and the existing invocation's build selectors."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import time
import tomllib
import uuid
import xml.etree.ElementTree as ET

from .execution import write_json
from .identity import artifact_context, artifact_receipt, digest, file_digest, require, source, tool, verify_artifacts
from .membership import aggregate


VALUES = {"--config-file", "--profile", "-P", "--target-dir", "--target", "--features", "-F", "--package", "-p",
          "--exclude", "-E", "--filter-expr", "--run-ignored", "--status-level", "--final-status-level", "--retries",
          "-j", "--test-threads", "--failure-output", "--success-output", "--cargo-profile"}
SWITCHES = {"--workspace", "--all-features", "--locked", "--frozen", "--offline", "--no-default-features",
            "--no-fail-fast", "--fail-fast", "--ignore-default-filter", "--release", "--lib", "--all-targets"}
RUNTIME = {"--status-level", "--final-status-level", "--retries", "-j", "--test-threads", "--failure-output",
           "--success-output", "--no-fail-fast", "--fail-fast"}
BUILD = {"--workspace", "--all-features", "--locked", "--frozen", "--offline", "--no-default-features", "--release",
         "--lib", "--all-targets", "--target-dir", "--target", "--features", "-F", "--package", "-p", "--exclude", "--cargo-profile"}


def arguments(command):
    require(len(command) >= 3 and command[1:3] == ["nextest", "run"], "Expected the existing cargo nextest run invocation")
    rows, index = [], 3
    while index < len(command):
        flag = command[index]
        require(flag in VALUES | SWITCHES, f"Native nextest option needs an explicit receipt adapter: {flag}")
        size = 2 if flag in VALUES else 1
        require(index + size <= len(command), "Native nextest option is missing its value")
        rows.append(command[index:index + size])
        index += size
    return rows


def inventory(value):
    require(isinstance(value, dict) and isinstance(value.get("rust-suites"), dict), "Native nextest inventory is unavailable")
    tests, exclusions, binaries, packages = [], [], [], set()
    for binary_id, suite in value["rust-suites"].items():
        require(suite.get("status") == "listed" and isinstance(suite.get("testcases"), dict), "Native nextest suite was not listed")
        binaries.append(suite["binary-path"])
        packages.add(suite["package-name"])
        for name, case in suite["testcases"].items():
            identifier = json.dumps([binary_id, name], separators=(",", ":"))
            status = case.get("filter-match", {}).get("status")
            require(status in {"matches", "mismatch"}, "Native nextest selection status is unavailable")
            if status == "matches":
                tests.append(identifier)
            else:
                exclusions.append({"id": identifier, "required": True,
                    "reason": "native nextest: " + case["filter-match"].get("reason", "filter mismatch")})
    require(len(tests) == len(set(tests)), "Native nextest inventory contains duplicate membership")
    return tests, exclusions, binaries, sorted(packages)


def cargo_metadata(root, command):
    root = Path(root).resolve()
    rows = arguments(command)
    require((root / "Cargo.lock").is_file(), "Reusable Rust products require an existing Cargo.lock")
    metadata_args = [row for row in rows if row[0] in {"--all-features", "--features", "-F", "--no-default-features", "--locked", "--frozen", "--offline"}]
    metadata = subprocess.check_output([command[0], "metadata", "--no-deps", "--format-version", "1",
                                       *sum(metadata_args, [])], cwd=root, text=True)
    metadata = json.loads(metadata)
    require(Path(metadata["workspace_root"]).resolve() == root, "Native Cargo workspace differs from selected source")
    require(all(Path(row["manifest_path"]).resolve().is_relative_to(root) for row in metadata["packages"]),
            "External local Cargo packages need a separately bound source owner")
    require(all(not dependency.get("path") or Path(dependency["path"]).resolve().is_relative_to(root)
                for package in metadata["packages"] for dependency in package.get("dependencies", [])),
            "External local Cargo dependencies need a separately bound source owner")
    return metadata


def contain_build(root, command):
    root = Path(root).resolve()
    rows = arguments(command)
    metadata = cargo_metadata(root, command)
    explicit = [row[1] for row in rows if row[0] == "--target-dir"]
    require(len(explicit) <= 1, "Multiple native Cargo target directories are unsupported")
    target = (root / explicit[0]).absolute() if explicit else Path(metadata["target_directory"]).absolute()
    require(target.resolve().is_relative_to(root / "artifacts") and not any(path.is_symlink() for path in (target, *target.parents)),
            "Native Cargo compilation must stay under ordinary repository artifacts")


def context(root, command, listed):
    root = Path(root).resolve()
    rows = arguments(command)
    metadata = cargo_metadata(root, command)
    compiler = tool(["rustc", "--version", "--verbose"], cwd=root)
    require(compiler["status"] == "available", "Native Rust compiler is unavailable")
    sysroot = subprocess.check_output(["rustc", "--print", "sysroot"], cwd=root, text=True).strip()
    actual_compiler = Path(sysroot) / "bin/rustc"
    require(actual_compiler.is_file(), "Native Rust compiler bytes are unavailable")
    compiler["compiler_sha256"] = file_digest(actual_compiler)
    target = listed["rust-build-meta"]["target-platforms"]
    require(len(target) == 1 and target[0].get("triple"), "An exact native Rust target is required")
    config, configured_targets = {}, []
    config_paths = [root / ".config/nextest.toml"]
    config_paths += [Path(row[1]) if Path(row[1]).is_absolute() else root / row[1] for row in rows if row[0] == "--config-file"]
    for ancestor in [root, *root.parents]:
        config_paths += [ancestor / ".cargo/config", ancestor / ".cargo/config.toml"]
    cargo_home = Path(os.environ.get("CARGO_HOME", Path.home() / ".cargo"))
    config_paths += [cargo_home / "config", cargo_home / "config.toml"]
    for path in config_paths:
        if path.is_file():
            config[str(path.resolve())] = file_digest(path)
            if path.name in {"config", "config.toml"}:
                build = tomllib.loads(path.read_text()).get("build", {})
                require(not any(build.get(key) for key in ("rustc", "rustc-wrapper", "rustc-workspace-wrapper")),
                        "Custom Cargo compiler commands need a compiler-bound artifact producer")
                if build.get("target"):
                    configured_targets.append(build["target"])
    explicit_targets = [row[1] for row in rows if row[0] == "--target"]
    require(len(explicit_targets) <= 1 and all(isinstance(value, str) for value in configured_targets),
            "Multiple or custom Rust targets need an independently resolved target identity")
    host = re.search(r"^host: (.+)$", compiler["version"], re.MULTILINE)
    require(host, "Native Rust compiler host is unavailable")
    if explicit_targets:
        effective_target = explicit_targets[0]
    elif os.environ.get("CARGO_BUILD_TARGET"):
        effective_target = os.environ["CARGO_BUILD_TARGET"]
    elif configured_targets:
        require(len(set(configured_targets)) == 1, "Conflicting implicit Cargo targets require an explicit --target")
        effective_target = configured_targets[0]
    else:
        effective_target = host.group(1)
    require(re.fullmatch(r"[A-Za-z0-9_-]+", effective_target) and target[0]["triple"] == effective_target,
            "Compiled Rust target differs from the independently selected compiler/configuration target")
    # Hash values rather than retaining credentials or other private environment
    # contents. Keep project build variables without maintaining a second roster.
    environment = {key: digest(value) for key, value in os.environ.items()
                   if not key.startswith("BIJUX_GATE_")
                   and key not in {"PWD", "OLDPWD", "SHLVL", "_", "PYTHONPYCACHEPREFIX", "PYTHONDONTWRITEBYTECODE"}}
    require(not any(os.environ.get(key) for key in ("RUSTC", "RUSTC_WRAPPER", "RUSTC_WORKSPACE_WRAPPER",
            "CARGO_BUILD_RUSTC", "CARGO_BUILD_RUSTC_WRAPPER", "CARGO_BUILD_RUSTC_WORKSPACE_WRAPPER")),
            "Custom compiler wrappers need a compiler-bound artifact producer")
    features = sum([row for row in rows if row[0] in {"--all-features", "--features", "-F", "--no-default-features"}], [])
    return artifact_context(source_identity=source(root), lockfiles={"Cargo.lock": file_digest(root / "Cargo.lock")},
        compiler=compiler, target=target[0]["triple"], features=list(dict.fromkeys(features)),
        configuration={"files": config, "build_arguments": [row for row in rows if row[0] in BUILD],
                       "environment": environment, "cargo": tool([command[0], "--version"], cwd=root),
                       "nextest": tool(["cargo-nextest", "nextest", "--version"], cwd=root),
                       "workspace_metadata_sha256": digest(metadata),
                       "workspace_packages": sorted(row["name"] for row in metadata["packages"])})


def junit_path(root, rows, listed):
    config_file = next((row[1] for row in rows if row[0] == "--config-file"), ".config/nextest.toml")
    profile = next((row[1] for row in rows if row[0] in {"--profile", "-P"}), os.environ.get("NEXTEST_PROFILE", "default"))
    config = tomllib.loads((Path(root) / config_file).read_text())
    profiles = config.get("profile", {})
    junit = profiles.get(profile, {}).get("junit", profiles.get("default", {}).get("junit", {}))
    require(isinstance(junit.get("path"), str) and junit["path"], "Native nextest requires a configured JUnit receipt")
    store = config.get("store", {}).get("dir", "target/nextest")
    path = Path(root) / store / profile / junit["path"]
    require(path.resolve().is_relative_to(Path(root) / "artifacts"), "Native nextest JUnit must stay under repository artifacts")
    return path


def run(command, directory):
    root = Path(os.environ.get("BIJUX_GATE_SOURCE_ROOT", Path.cwd())).resolve()
    output = Path(directory).absolute() / ("nextest-" + uuid.uuid4().hex)
    require(output.is_relative_to(root / "artifacts") and not any(p.is_symlink() for p in (output, *output.parents)),
            "Native nextest reports require ordinary repository artifacts")
    output.mkdir(parents=True, exist_ok=False)
    rows = arguments(command)
    before = source(root)
    tools = [tool([command[0], "--version"], cwd=root), tool(["cargo-nextest", "nextest", "--version"], cwd=root)]
    require(all(value["status"] == "available" for value in tools), "Native Cargo/nextest tools are unavailable")
    contain_build(root, command)
    actual_command = command
    reuse = os.environ.get("BIJUX_GATE_RUST_REUSE_RECEIPT")
    if reuse:
        from .rust_archive import reuse_command
        actual_command = reuse_command(root, command, reuse, output / "extracted")
        (output / "extracted").mkdir()
        # Build flags are represented by the checked producer tuple. Native
        # archive options are added only after the original invocation is parsed.
        list_flags = sum([row for row in rows if row[0] not in RUNTIME | BUILD], []) + actual_command[-6:]
    else:
        list_flags = sum([row for row in rows if row[0] not in RUNTIME], [])
    list_command = [command[0], "nextest", "list", *list_flags, "--message-format", "json"]
    started = time.monotonic()
    result = subprocess.run(list_command, cwd=root, text=True, capture_output=True)
    (output / "inventory.json").write_text(result.stdout)
    (output / "inventory.log").write_text(result.stderr)
    require(result.returncode == 0, "Native nextest inventory failed")
    listed = json.loads(result.stdout)
    tests, exclusions, binaries, packages = inventory(listed)
    if not tests:
        exclusions.append({"id": "nextest-tests", "required": True, "reason": "native nextest selected no tests"})
    selected_packages = [row[1] for row in rows if row[0] in {"--package", "-p"}]
    excluded_packages = [row[1] for row in rows if row[0] == "--exclude"]
    workspace = any(row[0] == "--workspace" for row in rows) and not selected_packages and not excluded_packages
    scope = {"kind": "workspace" if workspace else "crates", "packages": packages,
             "selectors": selected_packages, "excluded_packages": excluded_packages}
    compiled_context = context(root, command, listed)
    workspace_packages = compiled_context["configuration"]["workspace_packages"]
    require(all(name in workspace_packages for name in selected_packages + excluded_packages),
            "Crate receipt scopes require exact native Cargo package names")
    expected_packages = workspace_packages if workspace else (selected_packages or packages)
    for package in workspace_packages:
        if package not in expected_packages:
            exclusions.append({"id": "crate:" + package, "required": False,
                               "reason": "outside the selected native Cargo package scope"})
        elif not any(suite["package-name"] == package and any(case["filter-match"]["status"] == "matches"
                    for case in suite["testcases"].values()) for suite in listed["rust-suites"].values()):
            exclusions.append({"id": "crate:" + package, "required": True,
                               "reason": "native nextest selected no tests for this required crate"})
    selection = {"schema_version": 1, "source": before, "scope": scope,
                 "parent_selection_sha256": os.environ.get("BIJUX_GATE_SELECTION_SHA256"),
                 "make_target": os.environ.get("BIJUX_GATE_TARGET"),
                 "coverage": "complete-configured-scope", "obligations": [{"id": "nextest", "tests": tests}],
                 "tools": tools, "exclusions": exclusions, "arguments": command,
                 "policy": {"native_arguments": [row for row in rows if row[0] in RUNTIME]}}
    write_json(output / "selection.json", selection)
    if not tests:
        decision = aggregate(selection, [{"id": "nextest", "selection_sha256": digest(selection),
            "status": "disabled", "reason": "native nextest selected no tests", "exit_code": 2, "logger_exit_code": 0}])
        write_json(output / "decision.json", decision)
        return 2
    compiled = artifact_receipt(binaries, compiled_context)
    write_json(output / "compiled-products.json", compiled)
    # The native command may rebuild through Cargo. These bytes are checked before
    # consumption; an external reused archive requires its own producer receipt.
    verify_artifacts(compiled, context(root, command, listed))
    path = junit_path(root, rows, listed)
    if path.exists():
        (output / "previous-junit.xml").write_bytes(path.read_bytes())
    execution_started = time.time_ns()
    if reuse:
        from .rust_archive import verify
        verify(root, command, reuse)
        # The inventory extracted this exact verified archive already.
        actual_command += ["--extract-overwrite"]
    code = subprocess.run(actual_command, cwd=root).returncode
    require(path.is_file() and path.stat().st_mtime_ns >= execution_started, "Fresh native nextest JUnit is unavailable")
    (output / "junit.xml").write_bytes(path.read_bytes())
    junit = ET.fromstring(path.read_bytes())
    actual, failures = [], []
    for case in junit.iter("testcase"):
        actual.append(json.dumps([case.attrib["classname"], case.attrib["name"]], separators=(",", ":")))
        failures.extend(child.tag for child in case if child.tag not in {"system-out", "system-err"})
    require(len(actual) == len(set(actual)), "Native nextest JUnit contains duplicate membership")
    passed = bool(tests) and code == 0 and not failures and set(actual) == set(tests) and before == source(root)
    receipt = {"id": "nextest", "selection_sha256": digest(selection), "status": "passed" if passed else "failed",
               "exit_code": code, "logger_exit_code": 0, "tests": actual, "not_run": sorted(set(tests) - set(actual)),
               "elapsed_seconds": time.monotonic() - started, "source_unchanged": before == source(root)}
    decision = aggregate(selection, [receipt])
    write_json(output / "receipt.json", receipt)
    write_json(output / "decision.json", decision)
    return code or (0 if decision["selected_gate_passed"] else 2)
