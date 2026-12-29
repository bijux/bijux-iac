"""Derive the complete physical owner graph from existing owning registries."""
from __future__ import annotations
import ast
import json
from pathlib import Path
from ..contracts.partitioning import configured_partitions
ROOT=Path(__file__).resolve().parents[4]


def literal(path: Path, name: str):
    declarations = [node.value for node in ast.parse(path.read_text()).body
                    if isinstance(node, ast.Assign)
                    and any(isinstance(target, ast.Name) and target.id == name
                            for target in node.targets)]
    if len(declarations) != 1:
        raise ValueError(f"Exactly one owned {name} declaration is required")
    return ast.literal_eval(declarations[0])


def owners(root: Path = ROOT, *, standards_only: bool = False) -> dict:
    partition_count=configured_partitions()
    jobs = {}

    def add(name, operation, *, stage="validation", frontend=False, args=(), paths=(), needs=None):
        jobs[name] = dict(operation=operation, stage=stage, frontend=frontend,
                          args=list(args), paths=list(paths), needs=needs,
                          timeout_seconds=300 if operation=="renderer" else 180 if frontend else 1800 if operation=="contracts" else 1200)

    add("std / input plan", "plan", stage="planning", paths=["artifacts/bijux-docs/input-plan"])
    add("std / standard", "standard", needs=[])
    add("std / contracts", "contracts", args=[0], needs=[])
    for index in range(1, partition_count):
        add(f"std / contracts / partition {index + 1}", "contracts", args=[index], needs=[])
    add("policy / canonical review", "policy", needs=[])
    if standards_only:
        add("std / report", "report", stage="acceptance", paths=["artifacts/ci/report", "artifacts/bijux-checks"])
        return jobs
    execution = root / "tests/bijux-docs/execution"
    engines = json.loads((execution / "browser_partitions.json").read_text())["engines"]
    batches = json.loads((execution / "browser_ownership/registry.json").read_text())["batches"]
    catalogue = literal(root / "tests/bijux-docs/catalogue/execution.py", "GROUPS")
    catalogue_paths = literal(root / "tests/bijux-docs/catalogue/execution.py", "ARTIFACT_PATHS")
    renderers = literal(execution / "renderer_controls.py", "GROUPS")
    plan = ["std / input plan"]
    for group in catalogue:
        add("std / catalogue " + group, "catalogue", frontend=True, args=[group], needs=plan,
            paths=["artifacts/bijux-docs/catalogue/reports/" + group]
                  + ["artifacts/" + path for path in catalogue_paths[group]])
    add("std / publication commands", "commands", frontend=True, needs=plan,
        paths=["artifacts/bijux-docs/publication-commands"])
    for group in renderers:
        add("std / renderer controls / " + group, "renderer", frontend=True,
            args=[group], needs=plan, paths=["artifacts/bijux-docs/renderer-controls/" + group])
    fixture_paths = ["browser-fixtures.tar.gz", "browser-fixtures.sha256", "browser-packages.tar.gz",
                     "browser-packages.json", "producer-envelope.json", "inventories", "renderer-source-observation.json"]
    add("std / navigation fixtures", "fixtures", stage="fixtures", frontend=True, needs=plan,
        paths=["artifacts/bijux-docs/" + path for path in fixture_paths])
    fixture = ["std / navigation fixtures"]
    for batch in batches:
        for engine in engines:
            add(f"std / navigation {batch} / {engine}", "browser", stage="browsers",
                frontend=True, args=[batch, engine], needs=fixture,
                paths=["artifacts/bijux-docs/shards"])
    add("std / persisted native reader / chromium", "persisted", stage="browsers",
        frontend=True, needs=fixture, paths=["artifacts/bijux-docs/persisted-reader"])
    for engine in engines:
        add("std / frontend fault controls / " + engine, "browser-faults", stage="browsers",
            frontend=True, args=[engine], needs=fixture,
            paths=["artifacts/bijux-docs/frontend-faults/" + engine])
    add("std / frontend public artifact fault controls", "public-faults", frontend=True,
        needs=plan, paths=["artifacts/bijux-docs/frontend-faults/public"])
    add("std / diagram dependency qualification", "diagram-dependency", frontend=True,
        needs=plan, paths=["artifacts/website-security/dependencies/renderer",
                           "artifacts/website-security/dependencies/browser-corpus.json"])
    add("std / navigation", "navigation", stage="qualification", frontend=True,
        paths=["artifacts/bijux-docs/navigation-qualification.json",
               "artifacts/bijux-docs/frontend-faults/qualification.json"])
    add("std / report", "report", stage="acceptance", paths=["artifacts/ci/report", "artifacts/bijux-checks"])
    return jobs
