"""Read and project the versioned, consumer-neutral workflow data contract."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from . import ConsumerError, declaration

CONTRACT = 'shared/bijux-checks/consumer/workflow-contract.json'
MAX_BYTES = 256 * 1024
NAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,99}\Z')


def parse(data: bytes):
    if len(data) > MAX_BYTES:
        raise ConsumerError('workflow contract input exceeds its size limit')
    try:
        return json.loads(data, object_pairs_hook=declaration.unique_object)
    except (ValueError, UnicodeError) as error:
        raise ConsumerError('workflow contract requires valid JSON with unique keys') from error


def read_contract(path: Path) -> dict:
    contract = parse(path.read_bytes())
    if (not isinstance(contract, dict) or set(contract) != {'schema', 'workflow_inventory', 'component_catalogue', 'publication_workflows', 'publication_rules'}
            or type(contract['schema']) is not int or contract['schema'] != 1):
        raise ConsumerError('unsupported workflow contract schema')
    inventory = contract['workflow_inventory']
    if (not isinstance(inventory, dict) or set(inventory) != {'version', 'managed_workflows'}
            or type(inventory['version']) is not int or inventory['version'] != 1
            or not isinstance(inventory['managed_workflows'], list)):
        raise ConsumerError('invalid workflow inventory')
    names = set()
    for row in inventory['managed_workflows']:
        if not isinstance(row, dict) or set(row) != {'id', 'source', 'consumer_runtime'}:
            raise ConsumerError('invalid workflow inventory entry')
        name = row['id']
        if (not isinstance(name, str) or not re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*', name)
                or name in names or row['source'] != f'shared/bijux-gh/workflows/{name}.yml'
                or row['consumer_runtime'] != f'.github/workflows/{name}.yml'):
            raise ConsumerError('invalid or duplicate workflow inventory entry')
        names.add(name)
    published = contract['publication_workflows']
    if (not isinstance(published, list) or not published or any(not isinstance(x, str) for x in published)
            or len(set(published)) != len(published) or not set(published) <= names):
        raise ConsumerError('invalid publication workflow catalogue')
    rules = contract['publication_rules']
    if rules != {'modes': ['canonical', 'manual-only'], 'controllers': ['iac'],
                 'documentation_refs': ['canonical', 'main-only'],
                 'controller_requires_mode': 'manual-only', 'main_only_requires_mode': 'manual-only'}:
        raise ConsumerError('unsupported publication rules')
    catalogue = contract['component_catalogue']
    if (not isinstance(catalogue, dict) or set(catalogue) != {'schema', 'components'}
            or type(catalogue['schema']) is not int or catalogue['schema'] != 1
            or not isinstance(catalogue['components'], dict)):
        raise ConsumerError('invalid component catalogue')
    return contract


def project(contract: dict, value: object) -> dict:
    if (not isinstance(value, dict) or set(value) != {'schema', 'repository', 'workflow_allowlist', 'publication_entrypoints'}
            or type(value['schema']) is not int or value['schema'] != 1):
        raise ConsumerError('workflow selection requires schema 1 and explicit input fields')
    name, selected, publication = value['repository'], value['workflow_allowlist'], value['publication_entrypoints']
    if not isinstance(name, str) or not NAME.fullmatch(name):
        raise ConsumerError('repository must be an explicit repository name')
    rows = {row['id']: row for row in contract['workflow_inventory']['managed_workflows']}
    if (not isinstance(selected, list) or any(not isinstance(item, str) for item in selected)
            or len(selected) != len(set(selected)) or not set(selected) <= rows.keys()):
        raise ConsumerError('workflow selection must contain distinct known identities')
    if not isinstance(publication, dict) or set(publication) - set(selected) or set(publication) - set(contract['publication_workflows']):
        raise ConsumerError('publication requires an explicitly selected supported workflow')
    rules = contract['publication_rules']
    for identity, entry in publication.items():
        fields = {'mode', 'controller'} | ({'refs', 'destination'} if identity == 'deploy-docs' else set())
        if (not isinstance(entry, dict) or not set(entry) <= fields or entry.get('mode') not in rules['modes']
                or ('controller' in entry and (entry['controller'] not in rules['controllers'] or entry['mode'] != rules['controller_requires_mode']))):
            raise ConsumerError('invalid explicit publication controls')
        if 'refs' in entry and (entry['refs'] not in rules['documentation_refs'] or
                                entry['refs'] == 'main-only' and entry['mode'] != rules['main_only_requires_mode']):
            raise ConsumerError('invalid documentation reference selection')
        if 'destination' in entry:
            destination = entry['destination']
            if (entry.get('controller') != 'iac' or entry.get('refs') != 'main-only'
                    or not isinstance(destination, dict) or set(destination) != {'repository', 'path'}
                    or not isinstance(destination['repository'], str) or not NAME.fullmatch(destination['repository'])
                    or not isinstance(destination['path'], str) or not re.fullmatch(r'/(?:[A-Za-z0-9_.-]+/)*', destination['path'])
                    or any(segment in {'.', '..'} for segment in destination['path'].split('/'))):
                raise ConsumerError('invalid explicit documentation destination')
    canonical = json.dumps(contract, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode('ascii')
    return {'schema': 1, 'contract_sha256': hashlib.sha256(canonical).hexdigest(),
            'repository': name, 'workflows': [rows[item] for item in sorted(selected)],
            'publication_entrypoints': {item: publication[item] for item in sorted(publication)}}
