"""Discover the installed consumer interface without materializing a source."""
from __future__ import annotations

import hashlib
from pathlib import Path

from . import ConsumerError, declaration

VERSION = '0.1.0'


def describe(commands) -> dict:
    root = declaration.physical(Path(__file__).absolute().parent)
    entries = {}
    for path in sorted(root.rglob('*')):
        if path.is_symlink():
            raise ConsumerError('consumer implementation contains an aliased source input')
        if '__pycache__' in path.parts or path.suffix not in ('.py', '.json'):
            continue
        if not declaration.regular(path):
            raise ConsumerError('consumer implementation contains a missing source input')
        entries[path.relative_to(root).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    body = ''.join(digest + '  ' + name + '\n' for name, digest in entries.items()).encode()
    return {'schema_version': 1, 'version': VERSION, 'digest_kind': 'consumer-implementation',
            'content_sha256': hashlib.sha256(body).hexdigest(),
            'interface': {'schema_version': 1, 'commands': sorted(commands),
                          'consumer_schemas': list(declaration.SCHEMAS)},
            'capabilities': list(declaration.CAPABILITIES)}
