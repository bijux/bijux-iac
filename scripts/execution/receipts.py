"""Publish complete governance receipts while preserving verified prior states."""
from __future__ import annotations

import hashlib
from itertools import islice
import json
import os
from pathlib import Path
import stat
import tempfile
import re

from scripts.io.json import MAX_JSON_BYTES, strict_json

MAX_HISTORY_ENTRIES = 4096
MAX_HISTORY_BYTES = 64 * 1024 * 1024


def regular_file(path: Path) -> bool:
    if not os.path.lexists(path):
        return False
    attributes = path.lstat()
    if not stat.S_ISREG(attributes.st_mode) or attributes.st_nlink != 1:
        raise ValueError('receipt paths require unaliased regular files')
    return True


def complete_bytes(path: Path) -> bytes:
    if path.stat().st_size > MAX_JSON_BYTES:
        raise ValueError('receipt exceeds its byte bound')
    with path.open('rb') as stream:
        body = stream.read(MAX_JSON_BYTES + 1)
    if not isinstance(strict_json(body), dict):
        raise ValueError('receipt must contain one unambiguous object')
    return body


def sync_directory(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def ensure_directory(path: Path) -> None:
    if os.path.lexists(path):
        if not stat.S_ISDIR(path.lstat().st_mode):
            raise ValueError('receipt directories must be ordinary directories')
        sync_directory(path.parent)
        return
    ensure_directory(path.parent)
    path.mkdir(mode=0o700)
    sync_directory(path.parent)


def sync_file(path: Path) -> None:
    with path.open('rb') as stream:
        os.fsync(stream.fileno())


def validate_history(history: Path) -> dict[str, int]:
    entries = list(islice(history.iterdir(), MAX_HISTORY_ENTRIES + 1))
    if len(entries) > MAX_HISTORY_ENTRIES:
        raise ValueError('receipt history exceeds its bounded population')
    observed = {}
    total = 0
    for path in entries:
        if not re.fullmatch(r'[a-f0-9]{64}\.json', path.name) or not regular_file(path):
            raise ValueError('receipt history contains an unrecognized or aliased state')
        total += path.stat().st_size
        if total > MAX_HISTORY_BYTES:
            raise ValueError('receipt history exceeds its byte bound')
        body = complete_bytes(path)
        if hashlib.sha256(body).hexdigest() != path.stem:
            raise ValueError('receipt history content differs from its bound identity')
        observed[path.stem] = len(body)
        sync_file(path)
    sync_directory(history)
    return observed


def publish_bytes(path: Path, body: bytes, staging_directory: Path) -> None:
    staging = None
    try:
        with tempfile.NamedTemporaryFile(dir=staging_directory, prefix='.receipt-', suffix='.json',
                                         delete=False) as stream:
            staging = Path(stream.name)
            stream.write(body)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(staging, path)
        staging = None
        sync_directory(path.parent)
    finally:
        if staging is not None and staging.exists():
            staging.unlink()


def retain(history: Path, body: bytes, staging_directory: Path) -> None:
    path = history / (hashlib.sha256(body).hexdigest() + '.json')
    if regular_file(path):
        if complete_bytes(path) != body:
            raise ValueError('receipt history content differs from its bound identity')
        sync_file(path)
        sync_directory(history)
    else:
        publish_bytes(path, body, staging_directory)


def require_sequence_capacity(path: Path, publications: int) -> None:
    """Admit a sole-writer sequence with room for every maximum-size state."""
    if type(publications) is not int or publications <= 0:
        raise ValueError('receipt sequence requires a positive bounded publication count')
    path = Path(path).absolute()
    if '..' in path.parts or any(os.path.lexists(parent)
            and not stat.S_ISDIR(parent.lstat().st_mode) for parent in path.parents):
        raise ValueError('receipt capacity requires canonical ordinary directories')
    previous = complete_bytes(path) if regular_file(path) else None
    history = path.parent / 'receipt-history'
    if os.path.lexists(history) and not stat.S_ISDIR(history.lstat().st_mode):
        raise ValueError('receipt history requires an ordinary directory')
    observed = validate_history(history) if history.exists() else {}
    if previous is not None:
        observed.setdefault(hashlib.sha256(previous).hexdigest(), len(previous))
    if (len(observed) + publications > MAX_HISTORY_ENTRIES
            or sum(observed.values()) + publications * MAX_JSON_BYTES > MAX_HISTORY_BYTES):
        raise ValueError('receipt sequence capacity requires verified history retirement before remote writes')


def persist_receipt(path: Path, receipt: dict) -> None:
    if not isinstance(receipt, dict):
        raise ValueError('receipt must be an object')
    body = (json.dumps(receipt, indent=2, sort_keys=True, allow_nan=False) + '\n').encode()
    strict_json(body)
    path = Path(path).absolute()
    if '..' in path.parts:
        raise ValueError('receipt paths must be canonical')
    for parent in path.parents:
        if os.path.lexists(parent) and not stat.S_ISDIR(parent.lstat().st_mode):
            raise ValueError('receipt parents require ordinary directories')
    existing = regular_file(path)
    previous = complete_bytes(path) if existing else None
    ensure_directory(path.parent)
    history = path.parent / 'receipt-history'
    if os.path.lexists(history) and not stat.S_ISDIR(history.lstat().st_mode):
        raise ValueError('receipt history requires an ordinary directory')
    ensure_directory(history)
    observed = validate_history(history)
    proposed = {hashlib.sha256(value).hexdigest(): value
                for value in (previous, body) if value is not None}
    additions = {key: value for key, value in proposed.items() if key not in observed}
    if (len(observed) + len(additions) > MAX_HISTORY_ENTRIES
            or sum(observed.values()) + sum(map(len, additions.values())) > MAX_HISTORY_BYTES):
        raise ValueError('receipt history requires verified retirement before extending its bound')
    staging_directory = path.parent / 'receipt-staging'
    ensure_directory(staging_directory)
    if previous is not None:
        retain(history, previous, staging_directory)
    retain(history, body, staging_directory)
    publish_bytes(path, body, staging_directory)
