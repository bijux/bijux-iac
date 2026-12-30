"""Bound and share one projected standards snapshot within a validation."""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
import copy
import os
from pathlib import Path
import stat

from scripts.inventory.repositories import ROOT
from scripts.io.json import MAX_JSON_BYTES, strict_json

PATH = ROOT / '.github/standards/repo-config.manifest.json'
_snapshot: ContextVar[dict | None] = ContextVar('standard_snapshot', default=None)


def identity(value):
    return (value.st_dev, value.st_ino, value.st_mode, value.st_nlink,
            value.st_size, value.st_mtime_ns, value.st_ctime_ns)


def read_json(path: Path, *, max_bytes: int = MAX_JSON_BYTES) -> object:
    if any(member.is_symlink() for member in (path, *path.parents)):
        raise ValueError('projected standard must use unaliased directories and file')
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError as error:
        raise ValueError('projected standard could not be opened safely') from error
    with os.fdopen(descriptor, 'rb') as stream:
        before = os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
            raise ValueError('projected standard must be an unaliased regular file')
        content = stream.read(max_bytes + 1)
        after = os.fstat(stream.fileno())
        try:
            observed = path.lstat()
        except OSError as error:
            raise ValueError('projected standard changed while being read') from error
        if (identity(before) != identity(after) or identity(after) != identity(observed)
                or any(member.is_symlink() for member in path.parents)):
            raise ValueError('projected standard changed while being read')
    return strict_json(content, max_bytes=max_bytes)


def load_standard(path: Path | None = None) -> dict:
    path = PATH if path is None else path
    value = read_json(path)
    if not isinstance(value, dict) or type(value.get('version')) is not int or value['version'] != 2:
        raise ValueError('unsupported projected standard version')
    return value


@contextmanager
def snapshot_scope():
    current = _snapshot.get()
    if current is not None:
        yield
        return
    token = _snapshot.set(load_standard())
    try:
        yield
    finally:
        _snapshot.reset(token)


def current() -> dict:
    value = _snapshot.get()
    return copy.deepcopy(value) if value is not None else load_standard()
