"""Closed public input contracts for sanitized, explicitly scoped observations."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import re

VERSION = "0.1.0"
MAX_INPUT_BYTES = 1024 * 1024
SETTINGS = {
    "visibility": str, "has_issues": bool, "has_discussions": bool, "has_projects": bool,
    "has_wiki": bool, "allow_merge_commit": bool, "allow_squash_merge": bool,
    "allow_rebase_merge": bool, "delete_branch_on_merge": bool, "allow_auto_merge": bool,
    "web_commit_signoff_required": bool,
}


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON object member")
        result[key] = value
    return result


def finite_float(value):
    result = float(value)
    if not math.isfinite(result):
        raise ValueError("non-finite JSON number")
    return result


def reject_constant(value):
    raise ValueError("non-finite JSON constant")


def load(path: Path):
    with path.open("rb") as stream:
        data = stream.read(MAX_INPUT_BYTES + 1)
    if len(data) > MAX_INPUT_BYTES:
        raise ValueError("input exceeds one MiB")
    value = json.loads(data.decode("utf-8"), object_pairs_hook=unique_keys,
                       parse_float=finite_float, parse_constant=reject_constant)
    return value, sha256(data)


def object_fields(value, expected, label):
    if not isinstance(value, dict) or set(value) != set(expected):
        raise ValueError(f"{label}: unexpected or missing fields")


def digest(value, size=64):
    if not isinstance(value, str) or re.fullmatch(f"[0-9a-f]{{{size}}}", value) is None:
        raise ValueError("invalid immutable digest or revision")
    return value


def identity(value):
    object_fields(value, {"id", "full_name", "default_branch"}, "repository")
    if type(value["id"]) is not int or value["id"] <= 0:
        raise ValueError("repository ID must be a positive integer")
    if (not isinstance(value["full_name"], str)
            or re.fullmatch(r"[a-z0-9][a-z0-9-]*/[a-z0-9][a-z0-9._-]*", value["full_name"]) is None
            or value["full_name"].endswith(".git")):
        raise ValueError("repository identity must be an exact owner/name")
    if value["default_branch"] != "main":
        raise ValueError("this profile supports the main default branch")


def settings(value):
    if not isinstance(value, dict) or any(key not in SETTINGS or type(v) is not SETTINGS[key]
                                          for key, v in value.items()):
        raise ValueError("settings must contain only typed public repository settings")
    if "visibility" in value and value["visibility"] not in {"public", "private", "internal"}:
        raise ValueError("invalid repository visibility")


def validate_profile(profile):
    object_fields(profile, {"schema_version", "name", "repository", "max_age_seconds",
                            "settings", "required_status_checks", "required_approving_review_count"}, "profile")
    if type(profile["schema_version"]) is not int or profile["schema_version"] != 1:
        raise ValueError("unsupported profile schema")
    if profile["name"] != "github-main":
        raise ValueError("unsupported governance profile")
    identity(profile["repository"])
    if type(profile["max_age_seconds"]) is not int or not 1 <= profile["max_age_seconds"] <= 86400:
        raise ValueError("max_age_seconds must be between one second and one day")
    from scripts.github.protection import configuration
    configuration(profile["required_approving_review_count"])
    settings(profile["settings"])
    checks = profile["required_status_checks"]
    if (not isinstance(checks, list) or not checks
            or any(not isinstance(v, str) or not v.strip() or v != v.strip()
                   or len(v) > 200 or any(ord(c) < 32 for c in v) for v in checks)
            or len(set(checks)) != len(checks)):
        raise ValueError("required checks must be nonempty unique context names")


def timestamp(value):
    if not isinstance(value, str) or re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", value) is None:
        raise ValueError("timestamp must use UTC YYYY-MM-DDTHH:MM:SSZ")
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def validate_snapshot(snapshot, profile, profile_hash):
    object_fields(snapshot, {"schema_version", "repository", "profile_sha256", "observed_revision",
                             "observed_at", "complete", "settings", "ruleset"}, "snapshot")
    if type(snapshot["schema_version"]) is not int or snapshot["schema_version"] != 1:
        raise ValueError("unsupported snapshot schema")
    identity(snapshot["repository"])
    if snapshot["repository"] != profile["repository"]:
        raise ValueError("snapshot repository identity differs from requested profile")
    if digest(snapshot["profile_sha256"]) != profile_hash:
        raise ValueError("snapshot is bound to another profile input")
    digest(snapshot["observed_revision"], 40)
    timestamp(snapshot["observed_at"])
    if type(snapshot["complete"]) is not bool:
        raise ValueError("snapshot completeness must be explicit")
    if snapshot["settings"] is not None:
        settings(snapshot["settings"])
    if snapshot["ruleset"] is not None and not isinstance(snapshot["ruleset"], dict):
        raise ValueError("ruleset must be an observation object or authoritative null")


def payload_files(directory):
    """The complete public implementation; operational siblings are never packaged."""
    root = directory.parent
    paths = [*directory.glob('*.py'), *(directory / 'resources').glob('*.schema.json'),
             root / '__init__.py', root / 'github/__init__.py', root / 'github/protection.py']
    if any(path.is_symlink() or not path.is_file() for path in paths):
        raise ValueError('consumer inputs must be ordinary implementation files')
    return {path.relative_to(root).as_posix(): path for path in paths}


def tool_identity():
    directory = Path(__file__).resolve().parent
    manifest, manifest_hash = load(directory / 'resources/manifest.json')
    object_fields(manifest, {'schema_version', 'version', 'files'}, 'consumer manifest')
    if type(manifest['schema_version']) is not int or manifest['schema_version'] != 1 or manifest['version'] != VERSION:
        raise ValueError('unsupported consumer manifest')
    files = manifest['files']
    actual = payload_files(directory)
    if not isinstance(files, dict) or set(files) != set(actual):
        raise ValueError('consumer manifest lacks complete source and schema membership')
    for name, path in actual.items():
        if sha256(path.read_bytes()) != digest(files[name]):
            raise ValueError('consumer source or schema differs from its manifest')
    return {'version': VERSION, 'content_sha256': manifest_hash, 'digest_kind': 'consumer-source',
            'interface': {'schema_version': 1, 'commands': ['version', 'validate', 'compare'],
                          'profile_schemas': [1], 'snapshot_schemas': [1]}}
