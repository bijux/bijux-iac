"""Bind native test sessions to the expected Make targets and package catalog."""
from __future__ import annotations

import json
from pathlib import Path
import re

from .identity import require
from .membership import aggregate


def pytest_reference(recipe):
    """Keep Make references in shell data, excluding only unquoted shell comments."""
    visible, quote, escaped, boundary, comment = [], None, False, True, False
    for character in recipe.lstrip("@+-"):
        if comment:
            if character != "\n":
                continue
            comment = False
        if escaped:
            visible.append(character)
            escaped, boundary = False, False
            continue
        if character == "\\" and quote != "'":
            visible.append(character)
            escaped = True
            continue
        if quote:
            visible.append(character)
            if character == quote:
                quote = None
            boundary = False
            continue
        if character in "\"'":
            quote = character
        elif character == "#" and boundary:
            comment = True
            continue
        visible.append(character)
        boundary = character.isspace() or character in ";|&()<>"
    return bool(re.search(r"\$\(PYTEST\)|\$\{PYTEST\}", "".join(visible)))


def expected(graph):
    configuration = graph["configuration"]
    required = []
    rust = configuration["rust_test_targets"].split()
    for name, row in graph["targets"].items():
        if name in rust:
            required.append({"id": "nextest:" + name, "component": "nextest", "target": name})
        if any(pytest_reference(recipe) for recipe in row["recipes"]):
            required.append({"id": "pytest:" + name, "component": "pytest", "target": name})
    catalog = configuration["packages"].split()
    require(len(catalog) == len(set(catalog)), "Native package catalog contains duplicate membership")
    if graph.get("children"):
        for child in graph["children"]:
            for row in expected(child["graph"]):
                required.append({**row, "id": child["id"] + "/" + row["id"], "package": child["package"]})
        return required
    for goal in graph["goals"]:
        if configuration["test_component_" + goal] != "pytest":
            continue
        members = configuration["selected_packages_" + goal].split()
        if configuration["package"]:
            require(configuration["resolved_package"] in catalog, "Native package alias does not select a declared member")
            members = [configuration["resolved_package"]]
        require(len(members) == len(set(members)) and set(members) <= set(catalog), "Native selected package population is omitted or duplicated")
        for package in members:
            required.append({"id": f"package:{package}:{goal}", "component": "pytest", "package": package, "target": goal})
    return required


def collect(graph, directory, parent_hash):
    directory = Path(directory)
    obligations = expected(graph)
    sessions, observed = [], set()
    refusals = [json.loads(path.read_text()) for path in sorted(directory.glob("*-refusal-*.json"))]
    tools = [json.loads(path.read_text()) for path in sorted(directory.glob("tool-*.json"))]
    require(all(value.get("parent_selection_sha256") == parent_hash for value in tools), "Unbound required tool observation")
    unavailable = [value for value in tools if value.get("status") != "available"]
    for path in sorted(directory.glob("*/selection.json")):
        selection = json.loads(path.read_text())
        require(selection.get("source") == graph["source"] and selection.get("parent_selection_sha256") == parent_hash,
                "Native session source or selected parent differs")
        receipt_path = path.with_name("receipt.json")
        require(receipt_path.is_file(), "Native session has no terminal execution receipt")
        receipt = json.loads(receipt_path.read_text())
        decision = aggregate(selection, [receipt])
        component = "nextest" if path.parent.name.startswith("nextest-") else "pytest"
        candidates = [row for row in obligations if row["component"] == component
                      and row["target"] == selection.get("make_target")
                      and ("package" not in row or row["package"] == selection["scope"].get("package"))]
        require(len(candidates) == 1, "Native execution does not match one independently selected target/package obligation")
        identifier = candidates[0]["id"]
        require(identifier not in observed, "Duplicate native target/package execution receipt")
        observed.add(identifier)
        sessions.append({"id": identifier, "selection": selection, "receipt": receipt, "decision": decision})
    missing = sorted({row["id"] for row in obligations} - observed)
    return {"required_population": obligations, "has_required_native_tests": bool(obligations),
            "sessions": sessions, "missing": missing, "refusals": refusals, "tools": tools, "unavailable_tools": unavailable,
            "selected_tests_passed": not missing and not refusals and not unavailable and all(row["decision"]["selected_gate_passed"] for row in sessions),
            "complete_native_tests": not missing and not refusals and not unavailable and all(row["decision"]["complete_required_decision"] for row in sessions)}
