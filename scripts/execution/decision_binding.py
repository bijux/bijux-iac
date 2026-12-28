"""Bind a separately reviewed semantic decision to a fresh execution plan."""
from __future__ import annotations

import copy
import hashlib
import json
import math
import re
import time

REPOSITORY = "bijux/bijux-iac"
WORKFLOW = ".github/workflows/github-governance-apply.yml"
REVIEW_SECONDS = 24 * 60 * 60


def json_semantics(value: object) -> tuple:
    """Preserve JSON kinds while retaining equality between finite JSON numbers."""
    def project(item):
        kind = type(item)
        if item is None:
            return ('null',)
        if kind is bool:
            return ('boolean', item)
        if kind is str:
            return ('string', item)
        if kind is int or kind is float and math.isfinite(item):
            return ('number', item)
        if kind is list:
            return ('array', tuple(project(member) for member in item))
        if kind is dict and all(type(key) is str for key in item):
            return ('object', tuple((key, project(item[key])) for key in sorted(item)))
        raise ValueError('review decisions require finite JSON values and string object keys')
    try:
        return project(value)
    except RecursionError:
        raise ValueError('review JSON nesting is excessive or cyclic') from None


def canonical_digest(value: object) -> str:
    json_semantics(value)
    try:
        body = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    except (TypeError, ValueError, RecursionError):
        raise ValueError('review descriptor cannot be represented as finite JSON') from None
    return hashlib.sha256(body).hexdigest()


def require_source(source: dict) -> None:
    if (not isinstance(source, dict) or set(source) != {"repository", "workflow", "run_id", "attempt", "sha"}
            or source["repository"] != REPOSITORY or source["workflow"] != WORKFLOW
            or any(type(source[key]) is not int or source[key] <= 0 for key in ("run_id", "attempt"))
            or not isinstance(source["sha"], str) or not re.fullmatch(r"[0-9a-f]{40}", source["sha"])):
        raise ValueError("review needs the exact protected preflight source identity")


def decision(receipt: dict) -> dict:
    if (receipt.get("status") != "planned" or receipt.get("privileged") is not True
            or receipt.get("transport", "terraform") not in {"terraform", "github-api"}
            or not isinstance(receipt.get("commit"), str)
            or not isinstance(receipt.get("input_digests"), dict)
            or not isinstance(receipt.get("settings"), dict)
            or not isinstance(receipt.get("ruleset_before_images"), dict)
            or not isinstance(receipt.get("ruleset_plan"), list)):
        raise ValueError("review requires a complete successful protected preflight")
    # Private binary plans, local workspaces and changing producer diagnostics do
    # not authorize scope. The complete baseline and intended effects do.
    fields = ("commit", "input_digests", "settings", "ruleset_before_images", "ruleset_plan")
    value = {key: copy.deepcopy(receipt[key]) for key in fields}
    value["transport"] = receipt.get("transport", "terraform")
    for key in ("api_version", "provider_schema_digest"):
        if key in receipt:
            value[key] = receipt[key]
    json_semantics(value)
    return value


def create_review(receipt: dict, source: dict, *, now: int | None = None) -> dict:
    require_source(source)
    scope = decision(receipt)
    if scope["commit"] != source["sha"]:
        raise ValueError("review source differs from the protected preflight")
    issued = int(time.time()) if now is None else now
    return {"schema": 1, "operation": "preflight", "source": copy.deepcopy(source),
            "issued_at": issued, "expires_at": issued + REVIEW_SECONDS, "decision": scope}


def require_review_current(review: dict, *, now: int | None = None) -> None:
    observed = int(time.time()) if now is None else now
    if (type(review.get("issued_at")) is not int or type(review.get("expires_at")) is not int
            or review["expires_at"] - review["issued_at"] != REVIEW_SECONDS
            or not review["issued_at"] <= observed < review["expires_at"]):
        raise ValueError("expired or future decision requires a new reviewed decision")


def bind_review(receipt: dict, review: dict, supplied_digest: str, source: dict, *, now: int | None = None) -> None:
    require_source(source)
    if (not isinstance(review, dict) or set(review) != {"schema", "operation", "source", "issued_at", "expires_at", "decision"}
            or type(review["schema"]) is not int or review["schema"] != 1 or review["operation"] != "preflight"
            or review["source"] != source or not isinstance(supplied_digest, str)
            or not re.fullmatch(r"[0-9a-f]{64}", supplied_digest)
            or canonical_digest(review) != supplied_digest):
        raise ValueError("explicit prior review digest and verified source must match")
    require_source(review["source"])
    require_review_current(review, now=now)
    if json_semantics(review["decision"]) != json_semantics(decision(receipt)):
        raise ValueError("scope, baseline or source changed; obtain a new reviewed decision")
    receipt["reviewed_decision"] = {"digest": supplied_digest, "source": copy.deepcopy(source),
                                    "issued_at": review["issued_at"], "expires_at": review["expires_at"]}
