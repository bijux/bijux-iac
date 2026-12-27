"""Bind a bounded GitHub change inventory to the checked-out candidate."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
from urllib.request import HTTPRedirectHandler, Request, build_opener

MAX_RESPONSE = 4 * 1024 * 1024
MAX_FILES = 300
MAX_COMMITS = 100
_SHA = re.compile(r"[0-9a-f]{40}\Z")
_REPOSITORY = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+\Z")


def _sha(value: object) -> str:
    if not isinstance(value, str) or not _SHA.fullmatch(value):
        raise ValueError("invalid commit identity")
    return value


def _path(value: object) -> str:
    if (
        not isinstance(value, str)
        or not value
        or "\\" in value
        or any(ord(c) < 32 or ord(c) == 127 for c in value)
    ):
        raise ValueError("invalid changed path")
    path = PurePosixPath(value)
    if (
        path.is_absolute()
        or any(part in {"", ".", ".."} for part in value.split("/"))
        or path.as_posix() != value
    ):
        raise ValueError("invalid changed path")
    return value


def event_base(event: str, payload: dict, candidate: str) -> str:
    candidate = _sha(candidate)
    if event == "pull_request":
        return _sha(payload["pull_request"]["base"]["sha"])
    if event == "merge_group":
        group = payload["merge_group"]
        if _sha(group["head_sha"]) != candidate:
            raise ValueError("merge group head differs from candidate")
        return _sha(group["base_sha"])
    raise ValueError("unsupported event")


def build_receipt(
    event: str, payload: dict, candidate: str, checkout: str, compare: dict
) -> dict:
    candidate = _sha(candidate)
    if _sha(checkout) != candidate:
        raise ValueError("checkout differs from candidate")
    base = event_base(event, payload, candidate)
    if (
        _sha(compare["base_commit"]["sha"]) != base
        or _sha(compare["merge_base_commit"]["sha"]) != base
    ):
        raise ValueError("comparison base differs")
    count = compare["total_commits"]
    commits = compare["commits"]
    if (
        type(count) is not int
        or not 0 <= count <= MAX_COMMITS
        or not isinstance(commits, list)
        or len(commits) != count
    ):
        raise ValueError("comparison commits incomplete")
    if count:
        if compare["status"] != "ahead" or _sha(commits[-1]["sha"]) != candidate:
            raise ValueError("comparison candidate differs")
    elif compare["status"] != "identical" or candidate != base:
        raise ValueError("empty comparison differs")
    files = compare.get("files")
    if not isinstance(files, list) or len(files) >= MAX_FILES:
        raise ValueError("comparison files incomplete")
    paths = set()
    destinations = set()
    for entry in files:
        if not isinstance(entry, dict) or entry.get("status") not in {
            "added",
            "removed",
            "modified",
            "renamed",
        }:
            raise ValueError("unsupported comparison status")
        name = _path(entry.get("filename"))
        if name in destinations:
            raise ValueError("duplicate comparison path")
        destinations.add(name)
        paths.add(name)
        if entry["status"] == "renamed":
            paths.add(_path(entry.get("previous_filename")))
    return {
        "schema_version": "scientific-change-receipt.v1",
        "event": event,
        "base_sha": base,
        "candidate_sha": candidate,
        "changed_paths": sorted(paths),
    }


class _RejectRedirect(HTTPRedirectHandler):
    """Do not forward the authorization header to a redirected host."""

    def redirect_request(self, *args: object, **kwargs: object) -> None:
        return None


def fetch_comparison(repository: str, base: str, candidate: str, token: str) -> bytes:
    """Read one size-limited comparison without forwarding credentials on redirects."""
    if not _REPOSITORY.fullmatch(repository) or not token:
        raise ValueError("invalid API credentials or repository")
    _sha(base)
    _sha(candidate)
    url = f"https://api.github.com/repos/{repository}/compare/{base}...{candidate}?per_page={MAX_COMMITS}"
    request = Request(
        url,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "bijux-scientific-verification",
        },
    )
    with build_opener(_RejectRedirect()).open(request, timeout=20) as response:
        raw = response.read(MAX_RESPONSE + 1)
    if len(raw) > MAX_RESPONSE:
        raise ValueError("comparison exceeds limit")
    return raw


def main() -> None:
    event = os.environ["GITHUB_EVENT_NAME"]
    candidate = _sha(os.environ["GITHUB_SHA"])
    repository = os.environ["GITHUB_REPOSITORY"]
    token = os.environ["GITHUB_TOKEN"]
    if not _REPOSITORY.fullmatch(repository) or not token:
        raise ValueError("invalid API credentials or repository")
    event_path = Path(os.environ["GITHUB_EVENT_PATH"])
    if event_path.stat().st_size > MAX_RESPONSE:
        raise ValueError("event exceeds limit")
    payload = json.loads(event_path.read_bytes())
    base = event_base(event, payload, candidate)
    checkout = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
        timeout=10,
    ).stdout.strip()
    if checkout != candidate:
        raise ValueError("checkout differs from candidate")
    raw = fetch_comparison(repository, base, candidate, token)
    result = build_receipt(event, payload, candidate, checkout, json.loads(raw))
    result["comparison_sha256"] = hashlib.sha256(raw).hexdigest()
    output = Path("artifacts/bijux-pollenomics-dev/lint/scientific-change/receipt.json")
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf-8") as handle:
        json.dump(result, handle, sort_keys=True, indent=2)
        handle.write("\n")


if __name__ == "__main__":
    main()
