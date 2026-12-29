"""Derive image declaration fields from the owning executable profile contract."""
from __future__ import annotations

import json
from pathlib import Path

from .contracts import PLATFORMS, PROFILES


def reference(profile):
    fields = {'schema_version': {'type': 'integer', 'const': 1},
              'profile': {'const': profile},
              'image': {'type': 'string', 'pattern': '^' + PROFILES[profile]['image'].replace('.', r'\.') + r'@sha256:[a-f0-9]{64}$'},
              'platform': {'enum': list(PLATFORMS)},
              'source_revision': {'type': 'string', 'pattern': '^[a-f0-9]{40}$'},
              'interface': {'type': 'integer', 'const': 1}}
    return {'type': 'object', 'additionalProperties': False,
            'required': list(fields), 'properties': fields}


def render(value):
    legacy = [row for row in value['oneOf'] if row['properties']['schema']['const'] in (1, 2)]
    if len(legacy) != 2:
        raise ValueError('consumer declaration schema must retain both SHA selection contracts')
    value['$defs']['selection'] = {'oneOf': legacy}
    value['oneOf'] = legacy + [{
        'type': 'object', 'additionalProperties': False,
        'required': ['schema', 'selection', 'runtimes'],
        'properties': {
            'schema': {'type': 'integer', 'const': 3},
            'selection': {'$ref': '#/$defs/selection'},
            'runtimes': {'type': 'object', 'additionalProperties': False, 'required': ['standards'],
                         'properties': {profile: reference(profile) for profile in PROFILES}}}}]
    return (json.dumps(value, indent=2) + '\n').encode()


if __name__ == '__main__':
    path = Path(__file__).parents[1] / 'declaration.schema.json'
    path.write_bytes(render(json.loads(path.read_bytes())))
