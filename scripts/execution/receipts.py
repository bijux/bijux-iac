"""Publish complete governance receipts while preserving verified prior states."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import stat
import tempfile

from scripts.io.json import MAX_JSON_BYTES, strict_json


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
        return
    ensure_directory(path.parent)
    path.mkdir(mode=0o700)
    sync_directory(path.parent)


def publish_bytes(path: Path, body: bytes) -> None:
    staging = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix='.receipt-', suffix='.json',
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


def retain(history: Path, body: bytes) -> None:
    path = history / (hashlib.sha256(body).hexdigest() + '.json')
    if regular_file(path):
        if complete_bytes(path) != body:
            raise ValueError('receipt history content differs from its bound identity')
    else:
        publish_bytes(path, body)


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
    if previous is not None:
        retain(history, previous)
    retain(history, body)
    publish_bytes(path, body)
