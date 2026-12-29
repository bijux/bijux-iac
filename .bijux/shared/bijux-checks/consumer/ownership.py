"""Read-only plans derived from the selected source and prior ownership receipt."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path, PurePosixPath

from . import ConsumerError
from . import declaration, source

LEDGER = '.bijux/standards/managed.json'


def canonical(value) -> bytes:
    try:
        return (json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + '\n').encode()
    except (TypeError, ValueError, UnicodeError, RecursionError) as error:
        raise ConsumerError('managed JSON requires finite, serializable values') from error


def digest(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


def target(root: Path, relative: str) -> Path:
    path = PurePosixPath(relative)
    if (not isinstance(relative, str) or path.as_posix() != relative or path.is_absolute()
            or any(part in ('.', '..') for part in path.parts)
            or not (relative == LEDGER or relative.startswith('.bijux/shared/'))):
        raise ConsumerError('managed path is outside standards ownership')
    destination = root.joinpath(*path.parts)
    for member in (destination, *destination.parents):
        if member == root:
            break
        if member.is_symlink():
            raise ConsumerError('managed path contains a symbolic alias: ' + relative)
        if member != destination and member.exists() and not member.is_dir():
            raise ConsumerError('managed path has a non-directory parent: ' + relative)
    declaration.regular(destination)
    return destination


def describe(body: bytes, executable: bool) -> dict:
    return {'sha256': digest(body), 'executable': executable}


def observe(root: Path, relative: str) -> dict | None:
    path = target(root, relative)
    return describe(path.read_bytes(), bool(path.stat().st_mode & 0o111)) if path.exists() else None


def receipt(value: dict, files: dict, effective: list) -> dict:
    effective_key = 'effective_capabilities' if declaration.selection(value)['schema'] == 1 else 'effective_components'
    return {'schema': value['schema'], 'declaration': value, effective_key: effective,
            'files': {path: describe(*data) for path, data in sorted(files.items())}}


def previous(root: Path, *, embedded=None) -> dict | None:
    path = target(root, LEDGER)
    if not path.exists():
        return None
    record = declaration.json_file(path)
    if not isinstance(record, dict) or not isinstance(record.get('declaration'), dict):
        raise ConsumerError('unsupported managed receipt; no existing ownership was inferred')
    try:
        value = declaration.validate(record['declaration'])
    except ConsumerError as error:
        raise ConsumerError('managed receipt has an invalid prior consumer declaration') from error
    effective_key = 'effective_capabilities' if declaration.selection(value)['schema'] == 1 else 'effective_components'
    if (set(record) != {'schema', 'declaration', effective_key, 'files'}
            or type(record['schema']) is not int or record['schema'] != value['schema']):
        raise ConsumerError('unsupported managed receipt; no existing ownership was inferred')
    old_source = source.lookup(root, declaration.selection(value)['source']['revision'], embedded)
    if not old_source.is_dir():
        raise ConsumerError('prior verified source is required to establish ownership and rollback; retain its cache')
    files, effective = source.project(old_source, value)
    if canonical(record) != canonical(receipt(value, files, effective)):
        raise ConsumerError('managed receipt membership or hashes differ from its independently verified source')
    return record


def staged(root: Path) -> set[str]:
    if not any((parent / '.git').exists() for parent in (root, *root.parents)):
        return set()
    rows = source.git(root, 'diff', '--cached', '--name-only', '--relative', '-z', '--', '.bijux/shared', '.bijux/standards')
    return {row.decode() for row in rows.split(b'\0') if row}


def plan(root: Path, value: dict, files: dict, effective: list, *, embedded=None) -> tuple[dict, dict]:
    journal = root / 'artifacts/bijux-std/transactions/active'
    if journal.exists() or journal.is_symlink():
        raise ConsumerError('an interrupted update requires explicit recover before checking or planning')
    old = previous(root, embedded=embedded)
    owned = old['files'] if old else {}
    desired = receipt(value, files, effective)
    payload = {**files, LEDGER: (canonical(desired), False)}
    changes = []; conflicts = []
    selected_paths = set(files) | set(owned)
    # The directory boundaries are owned as well as their existing file population.
    packages = {PurePosixPath(path).parts[2] for path in selected_paths}
    for package in sorted(packages):
        directory = root / '.bijux/shared' / package
        if directory.is_symlink():
            raise ConsumerError('managed package directory is a symbolic alias')
        if directory.exists():
            for path in directory.rglob('*'):
                relative = path.relative_to(root).as_posix()
                if (path.is_file() or path.is_symlink()) and relative not in owned:
                    conflicts.append({'path': relative, 'reason': 'consumer-owned path collision; no ownership receipt permits replacement'})
    for path in sorted(selected_paths | {LEDGER}):
        actual = observe(root, path)
        expected_old = describe(canonical(old), False) if path == LEDGER and old else owned.get(path)
        expected_new = describe(*payload[path]) if path in payload else None
        if actual is not None and expected_old is None:
            conflicts.append({'path': path, 'reason': 'existing path has no verified ownership receipt'})
        elif expected_old is not None and actual != expected_old:
            conflicts.append({'path': path, 'reason': 'managed file is modified or missing; local work is preserved'})
        if actual != expected_new:
            changes.append({'path': path, 'operation': 'remove' if expected_new is None else 'create' if actual is None else 'replace',
                            'before': actual, 'after': expected_new})
    if staged(root) & {change['path'] for change in changes}:
        conflicts.append({'path': '.bijux', 'reason': 'planned changes overlap staged work; preserve or commit it before updating'})
    selected = declaration.selection(value)
    selected_key = 'capabilities' if selected['schema'] == 1 else 'components'
    effective_key = 'effective_capabilities' if selected['schema'] == 1 else 'effective_components'
    record = {'schema': value['schema'], 'source': selected['source'], selected_key: selected[selected_key],
              effective_key: effective, 'owned_paths': sorted(files),
              'changes': changes, 'conflicts': conflicts, 'status': 'blocked' if conflicts else 'drift' if changes else 'matched'}
    if value['schema'] == 3:
        record['runtimes'] = value['runtimes']
    record['plan_sha256'] = digest(canonical(record))
    return record, payload
