"""Versioned component dependencies and ownership from the exact selected source."""
from __future__ import annotations

import json
import re
from pathlib import Path

from . import ConsumerError, declaration, source

CATALOGUE = 'shared/bijux-checks/components.json'


def requests(value) -> list[dict]:
    if not isinstance(value, list) or not 1 <= len(value) <= 64:
        raise ConsumerError('components require a nonempty bounded list of versioned selections')
    seen = set()
    for item in value:
        if (not isinstance(item, dict) or set(item) != {'id', 'version'}
                or not isinstance(item['id'], str) or not re.fullmatch('[a-z][a-z0-9-]{0,63}', item['id'])
                or type(item['version']) is not int or item['version'] < 1 or item['id'] in seen):
            raise ConsumerError('components require distinct id/version objects with a positive integer version')
        seen.add(item['id'])
    return sorted(value, key=lambda item: item['id'])


def catalogue(checkout: Path, revision: str) -> dict:
    files = source.tree_files(checkout, revision, CATALOGUE)
    if set(files) != {CATALOGUE} or len(files[CATALOGUE][0]) > 65536:
        raise ConsumerError('selected source has no bounded component catalogue')
    try:
        value = json.loads(files[CATALOGUE][0], object_pairs_hook=declaration.unique_object)
    except (ValueError, UnicodeError) as error:
        raise ConsumerError('invalid component catalogue') from error
    if (not isinstance(value, dict) or set(value) != {'schema', 'components'}
            or type(value['schema']) is not int or value['schema'] != 1
            or not isinstance(value['components'], dict) or not 1 <= len(value['components']) <= 64):
        raise ConsumerError('unsupported component catalogue')
    rows = value['components']; owned = set()
    allowed = {directory for paths in source.inventory(checkout, revision).values() for directory in paths}
    for name, row in rows.items():
        requests([{'id': name, 'version': 1}])
        if (not isinstance(row, dict) or set(row) != {'version', 'dependencies', 'directories', 'validation'}
                or type(row['version']) is not int or row['version'] < 1
                or not isinstance(row['dependencies'], list) or len(row['dependencies']) > 64
                or not isinstance(row['directories'], list) or not row['directories']
                or any(not isinstance(path, str) or path not in allowed or path in owned for path in row['directories'])
                or len(set(row['directories'])) != len(row['directories'])
                or not isinstance(row['validation'], list) or not row['validation']
                or any(not isinstance(text, str) or not text.strip() or len(text) > 1024 for text in row['validation'])):
            raise ConsumerError('component catalogue has invalid ownership or validation: ' + name)
        owned.update(row['directories'])
        if row['dependencies']:
            requests(row['dependencies'])
    if owned != allowed:
        raise ConsumerError('component catalogue must own the complete independently declared package inventory')
    for name, row in rows.items():
        for dependency in row['dependencies']:
            if dependency['id'] not in rows or rows[dependency['id']]['version'] != dependency['version']:
                raise ConsumerError('component dependency is unavailable or incompatible: ' + name)
    return rows


def resolve(checkout: Path, revision: str, selected: list[dict]) -> list[dict]:
    selected = requests(selected)
    rows = catalogue(checkout, revision)
    complete = set(); active = set()

    def visit(name: str, version: int):
        if name not in rows or rows[name]['version'] != version:
            raise ConsumerError('unknown or incompatible selected component: ' + name)
        if name in active:
            raise ConsumerError('component dependency cycle: ' + name)
        if name in complete:
            return
        active.add(name)
        for dependency in rows[name]['dependencies']:
            visit(dependency['id'], dependency['version'])
        active.remove(name); complete.add(name)

    # An invalid catalogue is refused even when the broken component is unselected.
    for name, row in rows.items():
        visit(name, row['version'])
    complete.clear()
    for item in selected:
        visit(item['id'], item['version'])
    return [dict(id=name, **rows[name]) for name in sorted(complete)]
