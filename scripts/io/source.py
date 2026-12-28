"""Capture bounded ordinary source bytes without file or directory aliases."""
from __future__ import annotations

import os
from pathlib import Path
import stat

MAX_SOURCE_BYTES = 16 * 1024 * 1024


def source_bytes(path: Path) -> bytes:
    path = Path(path).absolute()
    if path.resolve() != path:
        raise ValueError('source paths must be ordinary without aliases')
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, 'rb') as stream:
        before = os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1 or before.st_size > MAX_SOURCE_BYTES:
            raise ValueError('source inputs must be bounded unaliased regular files')
        body = stream.read(MAX_SOURCE_BYTES + 1)
        after = os.fstat(stream.fileno())
    fields = ('st_dev', 'st_ino', 'st_size', 'st_mtime_ns', 'st_ctime_ns', 'st_nlink')
    current = path.lstat()
    if (len(body) != before.st_size or len(body) > MAX_SOURCE_BYTES
            or any(getattr(before, key) != getattr(after, key) for key in fields)
            or any(getattr(after, key) != getattr(current, key) for key in fields)):
        raise ValueError('ordinary source input changed during capture')
    return body
