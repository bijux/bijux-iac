"""One consumer-owned declaration, independent of product manifests and rosters."""
from __future__ import annotations

import json
import platform
import re
import stat
import sys
from pathlib import Path
import tomllib

from . import ConsumerError

DECLARATION = 'bijux-std.json'
SCHEMAS = (1, 2, 3)
SOURCE_URL = 'https://github.com/bijux/bijux-std.git'
CAPABILITIES = ('common', 'python', 'rust', 'node', 'gitlab')
PIN = '.github/standards/bijux-std.sha'


def regular(path: Path) -> bool:
    """Refuse aliasing before reading or replacing consumer-owned paths."""
    if path.is_symlink():
        raise ConsumerError(f'symbolic links are not supported: {path}')
    if not path.exists():
        return False
    info = path.stat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ConsumerError(f'expected an unaliased regular file: {path}')
    return True


def physical(path: Path) -> Path:
    path = path.absolute()
    for member in (path, *path.parents):
        if member.is_symlink():
            raise ConsumerError(f'symbolic path aliases are not supported: {member}')
    if not path.is_dir():
        raise ConsumerError(f'consumer root is not a directory: {path}')
    return path.resolve()


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ConsumerError(f'duplicate JSON field: {key}')
        result[key] = value
    return result


def json_file(path: Path, limit=16 * 1024 * 1024):
    if not regular(path) or path.stat().st_size > limit:
        raise ConsumerError(f'missing or oversized JSON input: {path}')
    try:
        return json.loads(path.read_text(), object_pairs_hook=unique_object)
    except (ValueError, UnicodeError) as error:
        raise ConsumerError(f'invalid JSON input {path}: {error}') from error


def runtime():
    if (sys.version_info < (3, 11) or platform.system() not in ('Darwin', 'Linux')
            or platform.machine().lower() not in ('arm64', 'aarch64', 'x86_64', 'amd64')):
        raise ConsumerError('supported runtime: Python >=3.11 and Git on Linux/macOS, amd64/arm64')


def validate(value) -> dict:
    runtime()
    if not isinstance(value, dict) or type(value.get('schema')) is not int or value['schema'] not in SCHEMAS:
        raise ConsumerError('unsupported consumer schema; supported schemas are 1 (capabilities), 2 (components) and 3 (explicit runtime)')
    if value['schema'] == 3:
        if set(value) != {'schema', 'selection', 'runtimes'}:
            raise ConsumerError('runtime declaration requires exactly schema, selection and runtimes')
        selected = value['selection']
        if not isinstance(selected, dict) or selected.get('schema') not in (1, 2):
            raise ConsumerError('runtime selection requires a capability or component declaration')
        validate(selected)
        from .runtime.contracts import reference
        runtimes = value['runtimes']
        if (not isinstance(runtimes, dict) or 'standards' not in runtimes
                or not set(runtimes) <= {'standards', 'governance-read-only'}):
            raise ConsumerError('runtime declaration requires standards and permits only governance-read-only additionally')
        for profile, runtime_reference in runtimes.items():
            if reference(runtime_reference)['profile'] != profile:
                raise ConsumerError('runtime mapping and profile disagree')
        if runtimes['standards']['source_revision'] != selected['source']['revision']:
            raise ConsumerError('runtime image and standards source pin disagree')
        return value
    selected_key = 'capabilities' if value['schema'] == 1 else 'components'
    if set(value) != {'schema', 'source', selected_key}:
        raise ConsumerError('bijux-std.json requires exactly schema, source and ' + selected_key)
    source = value['source']
    if (not isinstance(source, dict) or set(source) != {'url', 'revision'}
            or source['url'] != SOURCE_URL
            or not isinstance(source['revision'], str)
            or not re.fullmatch('[0-9a-f]{40}', source['revision'])):
        raise ConsumerError('source requires the canonical HTTPS GitHub URL and a full lowercase commit SHA; mutable refs and alternate hosts are refused')
    if value['schema'] == 2:
        from .components import requests
        selected_components = requests(value['components'])
        if any(item['id'] == 'docs' for item in selected_components):
            raise ConsumerError('documentation moved to bijux-ui; use a pinned bijux-ui source or retain your historical bijux-std pin')
        return value
    selected = value['capabilities']
    if isinstance(selected, list) and 'docs' in selected:
        raise ConsumerError('documentation moved to bijux-ui; use a pinned bijux-ui source or retain your historical bijux-std pin')
    if (not isinstance(selected, list) or not selected
            or any(not isinstance(item, str) or item not in CAPABILITIES for item in selected)
            or len(selected) != len(set(selected))):
        raise ConsumerError('capabilities must be a nonempty distinct list from: ' + ', '.join(CAPABILITIES))
    return value


def selection(value: dict) -> dict:
    return value['selection'] if value['schema'] == 3 else value


def conflicts(root: Path, value: dict, *, effective_components=()):
    value = selection(value)
    for other in ('bijux-std.toml', '.bijux/standards.json'):
        if (root / other).exists() or (root / other).is_symlink():
            raise ConsumerError(f'conflicting declaration: {other}; use only {DECLARATION}')
    for filename, keys in (('pyproject.toml', ('tool', 'bijux', 'std')),
                           ('Cargo.toml', ('package', 'metadata', 'bijux', 'std')),
                           ('Cargo.toml', ('workspace', 'metadata', 'bijux', 'std')),
                           ('package.json', ('bijux', 'std'))):
        path = root / filename
        if not regular(path):
            continue
        try:
            document = json_file(path) if filename.endswith('.json') else tomllib.loads(path.read_text())
        except (ValueError, UnicodeError) as error:
            raise ConsumerError(f'invalid product manifest {filename}: {error}') from error
        for key in keys:
            if not isinstance(document, dict) or key not in document:
                break
            document = document[key]
        else:
            raise ConsumerError(f'embedded standards declaration conflicts with {DECLARATION}: {filename}')
    pin = root / PIN
    if regular(pin) and pin.read_text().strip() != value['source']['revision']:
        raise ConsumerError(f'{PIN} conflicts with consumer source; existing SHA pins are never silently rewritten')


def load(root: Path) -> dict:
    value = validate(json_file(root / DECLARATION, 65536))
    conflicts(root, value)
    return value
