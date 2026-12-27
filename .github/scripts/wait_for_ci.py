#!/usr/bin/env python3
from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from typing import Any


WAITING_EXTERNAL_EXIT_CODE = 75
OBSERVATION_RUN_LIMIT = 20
PENDING_STATUSES = {"queued", "in_progress", "waiting", "pending", "requested"}
CONCLUSIONS = {"success", "failure", "cancelled", "timed_out", "skipped", "neutral",
               "action_required", "stale", "startup_failure"}
RUN_IDENTITY_FIELDS = ("id", "run_number", "workflow_id", "path", "head_sha", "head_branch", "event", "created_at")


def require_env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise SystemExit(f"missing required environment variable: {name}")
    return value


def parse_github_time(value: str) -> datetime:
    if not isinstance(value, str):
        raise ValueError("run timestamp must be a string")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("run timestamp must include a timezone")
    return parsed.astimezone(timezone.utc)


def requested_branch() -> str:
    """A run's head_branch proves branch identity, never exact tag identity."""
    target = os.environ.get("TARGET_REF_NAME", "").strip()
    ref = os.environ.get("GITHUB_REF", "").strip()
    ref_type = os.environ.get("GITHUB_REF_TYPE", "").strip()
    explicit_branch = target.startswith("refs/heads/")
    branch = target.removeprefix("refs/heads/")
    if (not branch or target.startswith("refs/") and not explicit_branch
            or ref_type not in {"", "branch"}
            or ref and ref != f"refs/heads/{branch}"
            or not (explicit_branch or ref_type == "branch" or ref == f"refs/heads/{branch}")):
        raise ValueError("exact branch identity required; tag and ambiguous refs are unsupported")
    return branch


def workflow_path(identifier: str) -> str:
    path = identifier if identifier.startswith(".github/workflows/") else f".github/workflows/{identifier}"
    if not re.fullmatch(r"\.github/workflows/[^/@]+\.ya?ml", path):
        raise ValueError("CI workflow must be a workflow filename or .github/workflows path")
    return path


def validate_run(run: Any, *, repository: str, target_sha: str, path: str) -> None:
    if not isinstance(run, dict):
        raise ValueError("workflow run must be an object")
    for field in ("id", "run_number", "run_attempt", "workflow_id"):
        if type(run.get(field)) is not int or run[field] < 1:
            raise ValueError(f"invalid workflow run {field}")
    for field in ("repository", "head_repository"):
        identity = run.get(field)
        if not isinstance(identity, dict) or identity.get("full_name") != repository:
            raise ValueError(f"workflow run {field} identity mismatch")
    run_path = run.get("path")
    if (run.get("head_sha") != target_sha or run.get("event") != "push"
            or not isinstance(run_path, str) or run_path.split("@", 1)[0] != path
            or not isinstance(run.get("head_branch"), str) or not run["head_branch"]):
        raise ValueError("workflow run SHA, event, workflow or branch identity mismatch")
    created = parse_github_time(run.get("created_at"))
    updated = parse_github_time(run.get("updated_at"))
    if updated < created:
        raise ValueError("workflow run timestamps conflict")
    status = run.get("status")
    if status == "completed":
        if run.get("conclusion") not in CONCLUSIONS:
            raise ValueError("completed workflow run requires a recognized conclusion")
    elif status not in PENDING_STATUSES or "conclusion" not in run or run["conclusion"] is not None:
        raise ValueError("workflow run status and conclusion conflict")


def complete_runs(payload: Any) -> list[dict[str, Any]]:
    """Do not infer visibility or ordering from API query filters or a partial page."""
    if not isinstance(payload, dict):
        raise ValueError("workflow listing must be an object")
    count, runs = payload.get("total_count"), payload.get("workflow_runs")
    if (type(count) is not int or count < 0 or count > OBSERVATION_RUN_LIMIT
            or not isinstance(runs, list) or len(runs) != count):
        raise ValueError("workflow listing is malformed or exceeds bounded visibility")
    return runs


def github_get_json(url: str, token: str) -> dict[str, Any]:
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def format_run(run: dict[str, Any]) -> str:
    run_id = run.get("id", "unknown")
    created_at = run.get("created_at", "unknown")
    status = run.get("status", "unknown")
    conclusion = run.get("conclusion") or "pending"
    html_url = run.get("html_url", "")
    return (
        f"run_id={run_id} created_at={created_at} "
        f"status={status} conclusion={conclusion} {html_url}"
    ).strip()


def latest_ci_run(
    runs: list[dict[str, Any]],
    target_ref_name: str,
) -> dict[str, Any] | None:
    candidates = [run for run in runs if run["head_branch"] == target_ref_name]
    if not candidates:
        return None

    return max(candidates, key=lambda run: (parse_github_time(run["created_at"]), run["run_number"], run["id"]))


def main() -> int:
    token = require_env("GITHUB_TOKEN")
    repository = require_env("GITHUB_REPOSITORY")
    target_sha = require_env("TARGET_SHA")
    api_root = os.environ.get("GITHUB_API_URL", "https://api.github.com").rstrip("/")
    workflow_file = os.environ.get("GH_RELEASE_CI_WORKFLOW_FILE", "ci.yml")
    try:
        target_ref_name = requested_branch()
        path = workflow_path(workflow_file)
        if not re.fullmatch(r"[0-9a-f]{40}", target_sha):
            raise ValueError("TARGET_SHA must be a full lowercase commit SHA")
    except ValueError as error:
        print(f"CI observation rejected: {error}", file=sys.stderr)
        return 1

    url = (
        f"{api_root}/repos/{repository}/actions/workflows/"
        f"{urllib.parse.quote(path.rsplit('/', 1)[1], safe='')}/runs"
        f"?event=push&head_sha={urllib.parse.quote(target_sha, safe='')}&per_page={OBSERVATION_RUN_LIMIT}"
    )

    print(
        "Observing CI workflow before release publish:",
        f"workflow={workflow_file}",
        f"sha={target_sha}",
        sep=" ",
    )
    try:
        runs = complete_runs(github_get_json(url, token))
        seen = set()
        workflows = set()
        for candidate in runs:
            validate_run(candidate, repository=repository, target_sha=target_sha, path=path)
            if candidate["id"] in seen:
                raise ValueError("duplicate workflow run prevents a coherent listing")
            seen.add(candidate["id"])
            workflows.add(candidate["workflow_id"])
        if len(workflows) > 1:
            raise ValueError("workflow listing contains conflicting workflow identities")
        run = latest_ci_run(runs, target_ref_name)
        if run is not None and run["status"] == "completed":
            # The list can lag a rerun. Re-read the run, not an old attempt endpoint.
            detail = github_get_json(f"{api_root}/repos/{repository}/actions/runs/{run['id']}", token)
            validate_run(detail, repository=repository, target_sha=target_sha, path=path)
            if (any(detail[field] != run[field] for field in RUN_IDENTITY_FIELDS)
                    or detail["run_attempt"] < run["run_attempt"]
                    or parse_github_time(detail["updated_at"]) < parse_github_time(run["updated_at"])
                    or detail["run_attempt"] == run["run_attempt"]
                    and (detail["status"], detail["conclusion"]) != (run["status"], run["conclusion"])):
                raise ValueError("workflow run detail conflicts with selected run or attempt")
            run = detail
    except (ValueError, TypeError, OSError, urllib.error.URLError) as error:
        print(f"CI observation unavailable or rejected: {error}", file=sys.stderr)
        return 1
    if run is None:
        print(
            "CI run is waiting_external; invoke this observation again after the next "
            "workflow event.",
            file=sys.stderr,
        )
        return WAITING_EXTERNAL_EXIT_CODE

    print(f"Observed CI run: {format_run(run)}")
    status = run.get("status")
    conclusion = run.get("conclusion")
    if status != "completed":
        print(
            "CI run is waiting_external; invoke this observation again after the next "
            "workflow event.",
            file=sys.stderr,
        )
        return WAITING_EXTERNAL_EXIT_CODE
    if conclusion == "success":
        print("CI gate passed; release workflow may continue.")
        return 0
    print(f"CI gate failed with conclusion={conclusion}; stopping release publish.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
