"""Reconcile independently selected obligations with physical execution receipts."""
from __future__ import annotations

from .identity import digest, require


STATES = {"passed", "failed", "cancelled", "not-run-policy", "skipped-dependency", "unavailable", "disabled", "unsupported"}


def native_test_population(values, *, required):
    require(isinstance(values, list) and (values or not required)
            and all(isinstance(value, str) and value.strip() for value in values)
            and len(values) == len(set(values)),
            "Native test identities must be nonempty strings with distinct membership")
    return values


def aggregate(selection, receipts):
    require(isinstance(selection, dict) and type(selection.get("schema_version")) is int and selection["schema_version"] == 1
            and isinstance(selection.get("obligations"), list) and isinstance(selection.get("exclusions"), list),
            "An independently derived effective selection is required")
    expected = {}
    for row in selection["obligations"]:
        require(isinstance(row, dict) and isinstance(row.get("id"), str) and row["id"] and row["id"] not in expected,
                "Required obligation membership is missing or duplicated")
        if "tests" in row:
            native_test_population(row["tests"], required=True)
        expected[row["id"]] = row
    require(expected, "No required checks selected")
    require(all(isinstance(row, dict) and isinstance(row.get("reason"), str) and row["reason"]
                and ("required" not in row or type(row["required"]) is bool) for row in selection["exclusions"]),
            "Every excluded obligation requires a reason")
    require(isinstance(selection.get("tools", []), list) and all(isinstance(row, dict) for row in selection.get("tools", [])),
            "Required tools must be an explicit array")
    observed = {}
    for receipt in receipts:
        require(isinstance(receipt, dict) and isinstance(receipt.get("id"), str)
                and receipt.get("selection_sha256") == digest(selection)
                and receipt.get("id") in expected and receipt["id"] not in observed
                and isinstance(receipt.get("status"), str) and receipt["status"] in STATES,
                "Duplicate, unselected or unbound execution receipt")
        if "tests" in receipt:
            native_test_population(receipt["tests"], required=False)
        observed[receipt["id"]] = receipt
    missing = sorted(set(expected) - set(observed))
    outcomes = []
    for name, obligation in expected.items():
        row = observed.get(name, {"id": name, "status": "not-run-policy", "reason": "No physical execution receipt"})
        if row["status"] == "passed":
            require(type(row.get("exit_code")) is int and row["exit_code"] == 0
                    and type(row.get("logger_exit_code")) is int and row["logger_exit_code"] == 0,
                    "Successful check requires both command and logger success")
            if "tests" in obligation:
                universe = obligation["tests"]
                actual = row.get("tests", [])
                require(set(actual) == set(universe),
                        "Native executed test membership is omitted or duplicated")
        outcomes.append(row)
    unavailable = [row for row in selection.get("tools", []) if row.get("status") != "available"]
    passed = not missing and not unavailable and all(row["status"] == "passed" for row in outcomes)
    complete = passed and selection.get("coverage") == "complete-configured-scope" and not any(row.get("required", True) for row in selection["exclusions"])
    return {"schema_version": 1, "selection_sha256": digest(selection), "selected_gate_passed": passed,
            "complete_required_decision": complete, "release_decision": False,
            "decision_scope": selection.get("scope", {"kind": "selected-targets"}),
            "complete_workspace": complete and selection.get("scope", {}).get("kind") == "workspace",
            "missing_obligations": missing, "unavailable_tools": unavailable,
            "outcomes": outcomes, "exclusions": selection["exclusions"]}
