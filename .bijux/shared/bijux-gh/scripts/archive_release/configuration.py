"""Resolve typed archive publication configuration before matrix expansion."""
from __future__ import annotations

import json
import os
from pathlib import PurePosixPath
import re


SLUG = r"[a-z0-9]+(?:[._-][a-z0-9]+)*"
COMPONENT = r"[a-z0-9]+(?:(?:[._]|__|-+)[a-z0-9]+)*"
REFERENCE = r"ghcr\.io/" + COMPONENT + r"(?:/" + COMPONENT + r")+"
MEDIA = r"[a-z0-9][a-z0-9!#$&^_.+-]*/[a-z0-9][a-z0-9!#$&^_.+-]*"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def boolean(value):
    require(type(value) is bool or value in ("true", "false"), "Release boolean must be true or false")
    return value if type(value) is bool else value == "true"


def string(value, pattern, label):
    require(isinstance(value, str) and re.fullmatch(pattern, value), f"Invalid {label}")
    return value


def relative(value):
    require(isinstance(value, str) and value and re.fullmatch(r"[A-Za-z0-9_.+/-]+", value),
            "Build path must be a bounded relative path")
    path = PurePosixPath(value)
    require(not path.is_absolute() and ".." not in path.parts and str(path) == value,
            "Build path must be canonical and relative")


def matrix(raw, *, build=False):
    def distinct(pairs):
        result = {}
        for key, value in pairs:
            require(key not in result, "Release matrix has duplicate object fields")
            result[key] = value
        return result
    rows = json.loads(raw, object_pairs_hook=distinct)
    require(isinstance(rows, list) and len(rows) <= 256, "Release matrix must be a bounded JSON array")
    names = set()
    for row in rows:
        allowed = ({"package_slug", "package_dir", "artifacts_dir", "makefile_path", "build_targets", "dist_subdir"}
                   if build else {"package_slug", "artifact_name", "package_ref", "artifact_type", "archive_media_type", "push_latest"})
        require(isinstance(row, dict) and not set(row) - (allowed | {"release_role"}), "Release matrix has unknown fields")
        if "release_role" in row:
            require(isinstance(row["release_role"], str) and row["release_role"] in {"compat", "library", "runtime"}, "Invalid release role")
        slug = string(row.get("package_slug"), SLUG, "package slug")
        require(slug not in names, "Release matrix has duplicate package slugs")
        names.add(slug)
        if build:
            for key in ("package_dir", "artifacts_dir"):
                relative(row.get(key))
            for key in ("makefile_path", "dist_subdir"):
                if key in row:
                    relative(row[key])
            if "build_targets" in row:
                string(row["build_targets"], r"[A-Za-z0-9_.:/+-]+(?: [A-Za-z0-9_.:/+-]+)*", "build targets")
        else:
            for key in ("artifact_name",):
                if key in row:
                    string(row[key], r"[A-Za-z0-9_.+-]+", key)
            if "package_ref" in row:
                string(row["package_ref"], REFERENCE, "package destination")
            for key in ("artifact_type", "archive_media_type"):
                if key in row:
                    string(row[key], MEDIA, key)
            if "push_latest" in row:
                require(type(row["push_latest"]) is bool, "Per-package push_latest must be a JSON boolean")
    return rows


def resolve(environment):
    def choose(key, default="", *, input_key=None, env_key=None):
        values = (environment.get(input_key or "INPUT_" + key, ""),
                  environment.get(env_key or "BIJUX_GHCR_RELEASE_" + key, ""),
                  environment.get("REPOSITORY_" + key, ""), default)
        for index, value in enumerate(values):
            require(isinstance(value, str), "Configuration values must be strings")
            if value != "" and not (index == 0 and input_key in {"INPUT_ENABLED_RAW", "INPUT_PUSH_LATEST_RAW"} and value == "null"):
                return value
        return ""

    enabled = boolean(choose("ENABLED", "false", input_key="INPUT_ENABLED_RAW"))
    latest = boolean(choose("PUSH_LATEST", "true", input_key="INPUT_PUSH_LATEST_RAW"))
    release_tag = choose("TAG", input_key="INPUT_RELEASE_TAG", default=(
        environment.get("GITHUB_REF_NAME", "") if environment.get("GITHUB_REF_TYPE") == "tag" else ""))
    if release_tag:
        string(release_tag, r"v[A-Za-z0-9][A-Za-z0-9._+-]*", "release tag")
    require(not enabled or release_tag, "Enabled archive publication requires an explicit release tag")
    build = matrix(choose("BUILD_MATRIX_JSON", "[]", env_key="BIJUX_RELEASE_BUILD_MATRIX_JSON"), build=True)
    packages = matrix(choose("PACKAGE_MATRIX_JSON", "[]"))
    allowed_raw = choose("ALLOWED_PACKAGES")
    allowed = [part for part in re.split(r"[\s,;]+", allowed_raw) if part]
    for name in allowed:
        string(name, SLUG, "allowed package")
    if allowed:
        packages = [row for row in packages if row["package_slug"] in allowed]
    prefix = string(choose("PACKAGE_REF_PREFIX", "ghcr.io/" + environment.get("GITHUB_REPOSITORY", "").lower()),
                    REFERENCE, "package destination prefix")
    suffix = string(choose("ARTIFACT_SUFFIX", "-release"), r"[A-Za-z0-9_.+-]+", "artifact suffix")
    artifact_type = string(choose("ARTIFACT_TYPE", "application/vnd.bijux.release-bundle.v1+tar"), MEDIA, "artifact type")
    media = string(choose("ARCHIVE_MEDIA_TYPE", "application/gzip"), MEDIA, "archive media type")
    version = choose("ORAS_VERSION", "1.2.3")
    require(version == "1.2.3", "ORAS version lacks an approved archive and executable identity")
    for row in packages:
        slug = row["package_slug"]
        row.setdefault("artifact_name", slug + suffix)
        row.setdefault("package_ref", prefix + "/" + slug)
        row.setdefault("artifact_type", artifact_type)
        row.setdefault("archive_media_type", media)
        # Presence, rather than truthiness, gives an explicit package false priority.
        row.setdefault("push_latest", latest)
    enabled = enabled and bool(build) and bool(packages)
    require(environment.get("GITHUB_EVENT_NAME") != "workflow_dispatch" or enabled,
            "Manual archive dispatch resolved to a no-op; require enabled=true and nonempty matrices")
    compact = lambda value: json.dumps(value, separators=(",", ":"), sort_keys=True)
    return {"enabled": str(enabled).lower(), "release_tag": release_tag,
            "build_matrix_json": compact(build), "package_matrix_json": compact(packages),
            "allowed_packages": " ".join(allowed), "artifact_suffix": suffix,
            "package_ref_prefix": prefix, "push_latest": str(latest).lower(),
            "artifact_type": artifact_type, "archive_media_type": media, "oras_version": version}


if __name__ == "__main__":
    try:
        result = resolve(os.environ)
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
            output.write("".join(f"{key}={value}\n" for key, value in result.items()))
    except (ValueError, OSError, KeyError) as error:
        raise SystemExit(str(error)) from None
