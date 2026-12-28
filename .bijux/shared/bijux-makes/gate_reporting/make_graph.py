"""Read GNU Make's expanded dependency graph and existing selection variables."""
from __future__ import annotations

import os
from pathlib import Path
import re
import shlex
import subprocess

from .identity import file_digest, require, source, tool

TARGET = re.compile(r"[A-Za-z0-9_./][A-Za-z0-9_./+-]*")


def database(text):
    require("\n# Files\n" in text, "Native Make target database is unavailable")
    section = text.split("\n# Files\n", 1)[1].split("\n# files hash-table stats:", 1)[0]
    targets, scoped, current = {}, {}, None
    for line in section.splitlines():
        if line.startswith("\t"):
            if current is not None:
                current["recipes"].append(line[1:])
            continue
        if line.startswith("#") or not line:
            if current is not None and "Phony target" in line:
                current["phony"] = True
            continue
        match = re.match(r"^([^\s:=]+)(::?)(?:\s*(.*))?$", line)
        if not match:
            current = None
            continue
        name, separator, dependencies = match.groups()
        variable = re.match(r"^(?:(?:override|private|export|unexport)\s+)*([A-Za-z_.][A-Za-z0-9_.-]*)\s*[:+?!]?=", dependencies or "")
        if variable:
            scoped.setdefault(name, []).append(variable.group(1))
            current = None
            continue
        dependencies = (dependencies or "").split()
        order = dependencies.index("|") if "|" in dependencies else len(dependencies)
        row = {"id": name, "prerequisites": dependencies[:order], "order_only": dependencies[order + 1:],
               "recipes": [], "phony": False, "double_colon": separator == "::"}
        require(name not in targets, "Independent duplicate Make definitions need a product-owned receipt adapter")
        targets[name] = current = row
    for name, row in targets.items():
        row["scoped_variables"] = scoped.get(name, [])
    return targets


def closure(targets, goals):
    require(goals and len(goals) == len(set(goals)), "Selected Make goals must be nonempty and distinct")
    selected, active = {}, set()
    def visit(name):
        require(TARGET.fullmatch(name), "Unsupported native Make target spelling")
        require(name not in active, "Native Make membership contains a cycle")
        if name in selected:
            return
        require(name in targets, f"Required Make target is unavailable: {name}")
        row = targets[name]
        require(not row["double_colon"], "Independent double-colon recipes need a product-owned receipt adapter")
        require(not {"SHELL", ".SHELLFLAGS"} & set(row["scoped_variables"]),
                "Target-specific shell contracts need a product-owned receipt adapter")
        active.add(name)
        for dependency in row["prerequisites"] + row["order_only"]:
            visit(dependency)
        active.remove(name)
        selected[name] = row
    for goal in goals:
        visit(goal)
    return selected


def discover(root, makefile, goals, output, *, make="make", assignments=(), directory=None, nested=False):
    root, makefile, output = Path(root).resolve(), Path(makefile).resolve(), Path(output).absolute()
    directory = root if directory is None else Path(directory).resolve()
    require(directory.is_dir() and directory.is_relative_to(root), "Native Make directory must stay in the selected source")
    require(goals and all(isinstance(goal, str) and TARGET.fullmatch(goal) for goal in goals), "Explicit native Make goals are required")
    require(makefile.is_file() and makefile.is_relative_to(root), "Make entrypoint must be a repository source file")
    require(output.is_relative_to(root / "artifacts") and not any(p.is_symlink() for p in (output, *output.parents)),
            "Discovery output must stay under ordinary repository artifacts")
    require(not any(character in str(output) for character in "$(),\n\r"), "Unsupported Make discovery output path")
    identity = tool([make, "--version"], cwd=root)
    version = re.match(r"GNU Make ([0-9]+)\.([0-9]+)", identity.get("version", ""))
    require(identity["status"] == "available" and version and tuple(map(int, version.groups())) >= (4, 3),
            "Effective gate membership requires native GNU Make 4.3 or later")
    require(all(isinstance(value, str) and re.match(r"[A-Za-z_][A-Za-z0-9_]*=", value) for value in assignments),
            "Make assignments must retain explicit variable identities")
    output.mkdir(parents=True, exist_ok=False)
    before = source(root)
    fields = {"shell": "$(SHELL)", "shell_flags": "$(.SHELLFLAGS)", "makefiles": "$(MAKEFILE_LIST)",
              "packages": "$(ALL_PACKAGES)", "package": "$(PACKAGE)", "package_records": "$(PACKAGE_RECORDS)",
              "project_slug": "$(PROJECT_SLUG)", "test_roots": "$(TEST_PATHS)", "rootdir": "$(PYTEST_ROOTDIR)"}
    fields.update({"resolved_package": "$(call resolve_package,$(PACKAGE))", "pytest": "$(PYTEST)",
                   "rust_test_targets": "$(BIJUX_TEST_TARGETS) $(BIJUX_TEST_SLOW_TARGETS) $(BIJUX_TEST_ALL_TARGETS)",
                   "rust_gate": "$(RUST_GATE_BIN)", "package_profiles": "$(PACKAGE_PROFILE_MAPPINGS)"})
    fields.update({"package_dispatch": "$(BIJUX_PY_ROOT_DISPATCH)", "dispatch_targets": "$(ROOT_PACKAGE_TARGETS)",
                   "cleanup_target": "$(ROOT_PACKAGE_CLEANUP_TARGET)", "shared_env_target": "$(ROOT_PACKAGE_SHARED_ENV_TARGET)",
                   "shared_env_overrides": "$(ROOT_SHARED_CHECK_OVERRIDES)"})
    fields.update({"selected_packages_" + goal: "$(ROOT_TARGET_PACKAGES_" + goal + ")" for goal in goals})
    fields.update({"test_component_" + goal: "$(ROOT_TARGET_TEST_COMPONENT_" + goal + ")" for goal in goals})
    probe = output / "native-query.mk"
    probe.write_text("".join(f"$(file >{output / name},{value})\n" for name, value in fields.items())
                     + "$(foreach goal,$(ROOT_PACKAGE_TARGETS),$(file >" + str(output)
                     + "/dispatch-packages-$(goal),$(ROOT_TARGET_PACKAGES_$(goal)))$(file >" + str(output)
                     + "/dispatch-env-$(goal),$(ROOT_TARGET_SHARED_ENV_$(goal))))\n"
                     + "$(foreach package,$(ALL_PACKAGES),$(file >" + str(output)
                     + "/child-context-$(package),$(call ROOT_PACKAGE_CONTEXT_OVERRIDES,$(package))))\n"
                     + ".PHONY: __bijux_gate_query\n__bijux_gate_query:\n")
    environment = dict(os.environ, LANG="C", LC_ALL="C")
    command = [make, "--no-print-directory", "--print-data-base", "-f", str(makefile), "-f", str(probe),
               *assignments, "__bijux_gate_query"]
    result = subprocess.run(command, cwd=directory, env=environment, text=True, capture_output=True, timeout=60)
    (output / "make-database.txt").write_text(result.stdout)
    (output / "make-diagnostics.txt").write_text(result.stderr)
    require(result.returncode == 0, "Native Make configuration evaluation failed")
    require(source(root) == before, "Source changed during native Make configuration evaluation")
    configuration = {name: (output / name).read_text().strip() for name in fields}
    files = [(directory / name).resolve() for name in configuration["makefiles"].split() if name != str(probe)]
    require(files and all(p.is_file() and p.is_relative_to(root) for p in files), "Make includes need bounded repository source files")
    targets = database(result.stdout)
    require(".SECONDEXPANSION" not in targets, "Deferred Make dependencies need a product-owned receipt adapter")
    selected = closure(targets, goals)
    children, utility_counts = [], {}
    if configuration["package_dispatch"] == "1":
        require(not nested, "Nested package catalog dispatch needs a product-owned receipt adapter")
        dispatch = sorted(set(configuration["dispatch_targets"].split()) & set(selected))
        profiles = dict(item.split("=", 1) for item in configuration["package_profiles"].split())
        used_packages = set()
        for goal in dispatch:
            members = (output / ("dispatch-packages-" + goal)).read_text().strip().split()
            if configuration["package"]:
                members = [configuration["resolved_package"]]
            require(members and len(members) == len(set(members)), "Native package dispatcher selected no distinct members")
            shared = (output / ("dispatch-env-" + goal)).read_text().strip() == "1"
            utilities = [configuration["cleanup_target"]] + ([configuration["shared_env_target"]] if shared else [])
            for utility in utilities:
                require(TARGET.fullmatch(utility), "Native package helper target is unavailable")
                utility_counts[utility] = utility_counts.get(utility, 0) + 1
            for member in members:
                require(member in profiles and member not in used_packages and TARGET.fullmatch(member),
                        "Repeated package dispatch needs invocation-bound child receipts")
                used_packages.add(member)
                context = shlex.split((output / ("child-context-" + member)).read_text())
                overrides = shlex.split(configuration["shared_env_overrides"]) if shared else []
                child = discover(root, directory / profiles[member], [goal], output / "children" / (member + "-" + goal),
                    make=make, assignments=[*assignments, "PROJECT_SLUG=" + member, *context, *overrides],
                    directory=root / "packages" / member, nested=True)
                require(child["source"] == before and all(child["configuration"][name] == configuration[name]
                        for name in ("shell", "shell_flags")), "Child source or shell contract differs from its native parent")
                children.append({"id": "package:" + member + ":" + goal, "package": member, "graph": child})
        selected = closure(targets, [*goals, *utility_counts])
    for name, row in selected.items():
        if not row["phony"] and not row["recipes"] and not row["prerequisites"] and not row["order_only"]:
            path = (directory / name).resolve()
            require(path.is_relative_to(root) and path.exists(), f"Required native Make input is unavailable: {name}")
    return {"schema_version": 1, "root": str(root), "directory": str(directory), "source": before, "entrypoint": str(makefile.relative_to(root)),
            "goals": goals, "make": identity, "assignments": list(assignments),
            "configuration": configuration, "makefiles": {str(p.relative_to(root)): file_digest(p) for p in files},
            "children": children, "utility_counts": utility_counts,
            "targets": selected, "one_shell": ".ONESHELL" in targets, "exclusions": [{"id": name, "required": False,
                "reason": "not reachable from the selected native Make goals"} for name, row in targets.items()
                if row["phony"] and name not in selected and name != "__bijux_gate_query"]}
