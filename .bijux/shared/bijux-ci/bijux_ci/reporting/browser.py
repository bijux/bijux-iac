"""Validate existing browser inventories/shards as data without opening untrusted paths."""
from __future__ import annotations
import hashlib
import math
from pathlib import PurePosixPath
import xml.etree.ElementTree as ET
from ..contracts.discovery import require


def text(value):
    return isinstance(value, str) and bool(value.strip())


def canonical_projects(rows):
    require(isinstance(rows, list) and bool(rows), "Canonical browser projects are required")
    result = {}
    for row in rows:
        require(isinstance(row, dict) and text(row.get("name"))
                and isinstance(row.get("engine"), str) and row["engine"] in {"chromium", "firefox", "webkit"}
                and type(row.get("count")) is int and row["count"] > 0,
                "Malformed canonical browser project")
        require(row["name"] not in result, "Duplicate canonical browser project")
        result[row["name"]] = row
    return result


def inventory_cases(inventory):
    require(isinstance(inventory, dict) and text(inventory.get("qualification_scope"))
            and isinstance(inventory.get("source_identity"), dict)
            and isinstance(inventory.get("fixture_identity"), (str, dict)) and bool(inventory["fixture_identity"]),
            "Malformed browser inventory identity")
    projects = canonical_projects(inventory.get("canonical_projects"))
    cases = inventory.get("cases")
    require(isinstance(cases, list) and bool(cases), "Canonical browser cases are required")
    identities = set()
    for case in cases:
        require(isinstance(case, dict) and text(case.get("id")) and text(case.get("project"))
                and case["project"] in projects and isinstance(case.get("title"), str),
                "Malformed canonical browser case")
        require(case["id"] not in identities, "Duplicate canonical case ID")
        identities.add(case["id"])


def result_metadata(result):
    require(isinstance(result, dict) and text(result.get("case_id")) and text(result.get("project"))
            and result.get("status") == "passed" and type(result.get("retry")) is int
            and result["retry"] == 0 and isinstance(result.get("errors"), list) and not result["errors"],
            "Malformed, failed, skipped or retried case")
    require("title" not in result or isinstance(result["title"], str), "Malformed browser result title")
    if "duration_ms" in result:
        duration = result["duration_ms"]
        require((type(duration) is int or type(duration) is float and math.isfinite(duration)) and duration >= 0,
                "Malformed browser result duration")
    annotations = result.get("annotations")
    require(isinstance(annotations, list) and all(isinstance(row, dict) and text(row.get("type"))
            and ("description" not in row or isinstance(row["description"], str)) for row in annotations),
            "Malformed browser result annotations")
    versions = [row.get("description") for row in annotations if row["type"] == "browser-version"]
    require(len(versions) == 1 and text(versions[0]), "Missing or ambiguous engine version")
    return versions[0]


def junit_count(element, name, *, optional=False):
    value = element.get(name)
    if value is None and optional:
        return 0
    require(isinstance(value, str) and value.isascii() and value.isdecimal(),
            "Malformed or missing JUnit count: " + name)
    return int(value)


def junit_identity(value):
    require(text(value) and "\\" not in value and ".." not in PurePosixPath(value).parts
            and PurePosixPath(value).as_posix() == value and PurePosixPath(value).name not in {"", "."},
            "Canonical owned JUnit member identity is required")
    return value


def aggregate(inventories: list[dict], reports: list[dict], *, junit_bytes) -> dict:
    require(bool(inventories) and bool(reports), "Inventory and shard evidence are required")
    require(isinstance(inventories, list) and isinstance(reports, list), "Browser evidence must be lists")
    for inventory in inventories:
        inventory_cases(inventory)
    scopes = {item["qualification_scope"]: item for item in inventories}
    require(len(scopes) == len(inventories), "Duplicate inventory scope")
    source = inventories[0]["source_identity"]
    require(all(item["source_identity"] == source for item in inventories), "Inventory source mismatch")
    seen: set[tuple[str, str]] = set()
    projects_seen: set[tuple[str, str]] = set()
    versions: dict[str, str] = {}
    junit_members = set()
    for report in reports:
        required = {"qualification_scope", "status", "qualification_kind", "source_identity", "fixture_identity",
                    "canonical_projects", "assigned_project_names", "expected_cases", "projects", "results", "junit"}
        require(isinstance(report, dict) and required <= set(report) and text(report.get("qualification_scope")),
                "Malformed or incomplete browser shard identity")
        scope = report["qualification_scope"]
        require(scope in scopes, "Unexpected qualification scope")
        inventory = scopes[scope]
        require(report["status"] == "passed" and report["qualification_kind"] == "assigned_engine_shard", "Failed or non-shard evidence")
        require(report["source_identity"] == source, "Shard source mismatch")
        require(report["fixture_identity"] == inventory["fixture_identity"], "Shard bundle mismatch")
        require(report["canonical_projects"] == inventory["canonical_projects"], "Canonical project contract mismatch")
        names = report["assigned_project_names"]
        require(isinstance(names, list) and bool(names) and all(text(name) for name in names)
                and len(set(names)) == len(names), "Invalid assigned projects")
        canonical = canonical_projects(inventory["canonical_projects"])
        canonical_projects(report["canonical_projects"])
        require(set(names) <= set(canonical), "Unknown assigned project")
        expected = [case for case in inventory["cases"] if case["project"] in names]
        require(report["expected_cases"] == expected, "Shard case inventory mismatch")
        require(isinstance(report.get("results"), list) and len(report["results"]) == len(expected) > 0,
                "Missing or extra executions")
        require(isinstance(report.get("projects"), dict) and all(isinstance(row, dict)
                and all(type(value) is int for value in row.values()) for row in report["projects"].values()),
                "Malformed project execution counts")
        cases = {case["id"]: case for case in expected}
        require(len(cases) == len(expected), "Duplicate canonical case ID")
        for name in names:
            require((scope, name) not in projects_seen, "Duplicate project shard")
            projects_seen.add((scope, name))
            count = canonical[name]["count"]
            require(sum(case["project"] == name for case in expected) == count, "Canonical count mismatch")
            require(report["projects"].get(name) == {"expected": count, "executed": count, "passed": count, "failed": 0, "skipped": 0}, "Project execution count mismatch")
        require(set(report["projects"]) == set(names), "Unexpected project execution")
        for result in report["results"]:
            version = result_metadata(result)
            identity = result["case_id"]
            require(identity in cases and result["project"] == cases[identity]["project"], "Unknown case execution")
            require((scope, identity) not in seen, "Duplicate case execution")
            seen.add((scope, identity))
            require("title" not in result or result["title"] == cases[identity]["title"], "Browser result title mismatch")
            engine = canonical[result["project"]]["engine"]
            require(engine not in versions or versions[engine] == version, "Engine version mismatch")
            versions[engine] = version
        junit = report.get("junit")
        require(isinstance(junit, dict), "Owned physical JUnit metadata is required")
        member = junit_identity(junit.get("path"))
        require(member not in junit_members, "One physical JUnit member cannot represent multiple shards")
        junit_members.add(member)
        data = junit_bytes(member)
        require(isinstance(data,bytes) and 0<len(data)<=16*1024*1024,"Bounded owned JUnit bytes are required")
        require(hashlib.sha256(data).hexdigest() == junit.get("sha256"), "JUnit digest mismatch")
        try:
            xml = ET.fromstring(data)
        except ET.ParseError:
            raise ValueError("Malformed owned JUnit bytes") from None
        require(xml.tag == "testsuites", "Unexpected JUnit root")
        require(junit_count(xml, "tests") == len(expected), "JUnit total mismatch")
        require(all(junit_count(xml, key) == 0 for key in ("failures", "skipped", "errors")), "JUnit failure or incomplete status")
        suites = xml.findall("testsuite")
        require(bool(suites) and len(suites) == len(xml.findall(".//testsuite"))
                and not xml.findall(".//testsuites"), "Flat owned JUnit suite layout is required")
        require(len(xml.findall(".//testcase")) == len(expected) and not xml.findall(".//failure") and not xml.findall(".//skipped") and not xml.findall(".//error"), "JUnit case status mismatch")
        xml_cases: list[tuple[str, str]] = []
        for suite in suites:
            project = suite.get("hostname")
            require(project in names and junit_count(suite, "tests") == len(suite.findall("testcase")), "JUnit project count mismatch")
            # Playwright may omit child outcome totals. Present totals must agree
            # with the independently enumerated, entirely passing testcases.
            require(all(junit_count(suite, key, optional=True) == 0 for key in ("failures", "skipped", "errors")),
                    "JUnit child outcome contradicts clean root and testcase results")
            xml_cases.extend((project, case.get("name")) for case in suite.findall("testcase"))
        require(sorted(xml_cases) == sorted((case["project"], case["title"]) for case in expected), "JUnit case identity mismatch")
    expected_all = {(scope, case["id"]) for scope, inventory in scopes.items() for case in inventory["cases"]}
    expected_projects = {(scope, project["name"]) for scope, inventory in scopes.items() for project in inventory["canonical_projects"]}
    require(seen == expected_all and projects_seen == expected_projects, "Coverage is incomplete")
    return {"schema": 1, "status": "passed", "qualification_kind": "complete_engine_matrix", "source_identity": source,
            "scopes": {scope: {"case_count": len(item["cases"]), "project_count": len(item["canonical_projects"]), "fixture_identity": item["fixture_identity"]} for scope, item in scopes.items()},
            "executed_cases": len(seen), "expected_case_ids":sorted([list(row) for row in expected_all]),
            "executed_case_ids":sorted([list(row) for row in seen]), "engine_versions": versions,
            "limits": ["Headless engines do not establish physical mobile, actual zoom or human assistive review."]}



def verify_inputs(value,*,reserve=None):
    """Re-evaluate compact original inventories, results and physical JUnit as data."""
    import base64
    require(isinstance(value,dict) and set(value)=={'source_identity','inventories','reports','junit'}
            and isinstance(value['source_identity'],dict) and isinstance(value['inventories'],list)
            and 0<len(value['inventories'])<=128 and isinstance(value['reports'],list)
            and 0<len(value['reports'])<=1000 and isinstance(value['junit'],dict)
            and 0<len(value['junit'])<=1000,'Complete bounded frontend input data is required')
    junit={}
    for name,encoded in value['junit'].items():
        require(isinstance(name,str) and 0<len(name)<=4096 and isinstance(encoded,str)
                and 0<len(encoded)<=24*1024*1024,'Bounded physical JUnit data is required')
        try:body=base64.b64decode(encoded,validate=True)
        except ValueError:raise ValueError('Malformed physical JUnit encoding') from None
        require(0<len(body)<=16*1024*1024,'Physical JUnit data exceeds its member limit')
        if reserve is not None:reserve(len(body))
        junit[name]=body
    def expand(rows):
        require(all(isinstance(row,dict) and 'source_identity' not in row for row in rows),
                'Frontend source identity must have one shared complete owner')
        return [{**row,'source_identity':value['source_identity']} for row in rows]
    reports=expand(value['reports'])
    members=[]
    for row in reports:
        require(isinstance(row.get('junit'),dict),'Owned physical JUnit metadata is required')
        members.append(junit_identity(row['junit'].get('path')))
    require(len(members)==len(set(members)) and set(members)==set(junit),
            'Physical JUnit member population differs from exact shard ownership')
    return aggregate(expand(value['inventories']),reports,junit_bytes=lambda name:junit[name])
