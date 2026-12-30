"""Read managed publication choices through the public standards data contract."""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
import copy
import re

from scripts.inventory.repositories import FAMILY_REPOSITORIES, ROOT
from scripts.inventory.standard_snapshot import identity, read_json

CONTRACT = ROOT / '.bijux/shared/bijux-checks/consumer/workflow-contract.json'
TARGETS = ROOT / 'inventory/publication-targets.json'
_snapshot: ContextVar[dict | None] = ContextVar('publication_snapshot', default=None)
PRODUCT_WORKFLOWS = frozenset({'deploy-docs', 'release-github', 'release-ghcr',
                               'release-crates', 'release-pypi', 'release-npm'})
IMAGE = 'release-foundation-image'


def load() -> dict:
    try:
        before = {path: identity(path.lstat()) for path in (CONTRACT, TARGETS)}
    except OSError as error:
        raise ValueError('publication input is unavailable') from error
    contract = read_json(CONTRACT, max_bytes=256 * 1024)
    targets = read_json(TARGETS)
    try:
        changed = any(identity(path.lstat()) != before[path] for path in (CONTRACT, TARGETS))
    except OSError as error:
        raise ValueError('publication input changed during snapshot capture') from error
    if changed:
        raise ValueError('publication inputs changed during snapshot capture')
    if (not isinstance(contract, dict)
            or set(contract) != {'schema', 'workflow_inventory', 'component_catalogue',
                                 'publication_workflows', 'publication_rules'}
            or type(contract['schema']) is not int or contract['schema'] != 1):
        raise ValueError('unsupported public workflow contract schema')
    workflows = contract['workflow_inventory']
    if (not isinstance(workflows, dict) or set(workflows) != {'version', 'managed_workflows'}
            or type(workflows['version']) is not int or workflows['version'] != 1
            or not isinstance(workflows['managed_workflows'], list)):
        raise ValueError('unsupported public workflow inventory')
    known = set()
    for row in workflows['managed_workflows']:
        if not isinstance(row, dict) or set(row) != {'id', 'source', 'consumer_runtime'}:
            raise ValueError('invalid public workflow identity')
        name = row['id']
        if (not isinstance(name, str) or not re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*', name) or name in known
                or row['source'] != f'shared/bijux-gh/workflows/{name}.yml'
                or row['consumer_runtime'] != f'.github/workflows/{name}.yml'):
            raise ValueError('invalid or duplicate public workflow identity')
        known.add(name)
    publishers = contract['publication_workflows']
    if (not isinstance(publishers, list) or any(not isinstance(x, str) for x in publishers)
            or len(set(publishers)) != len(publishers) or set(publishers) != PRODUCT_WORKFLOWS | {IMAGE}
            or not set(publishers) <= known):
        raise ValueError('unsupported public publication workflow catalogue')
    if contract['publication_rules'] != {
        'modes': ['canonical', 'manual-only'], 'controllers': ['iac'],
        'documentation_refs': ['canonical', 'main-only'],
        'controller_requires_mode': 'manual-only', 'main_only_requires_mode': 'manual-only',
    }:
        raise ValueError('unsupported public publication rules')
    if (not isinstance(targets, dict) or set(targets) != {'schema', 'repositories'}
            or type(targets['schema']) is not int or targets['schema'] != 1
            or not isinstance(targets['repositories'], list)):
        raise ValueError('unsupported managed publication targets schema')
    result = {}
    for row in targets['repositories']:
        if (not isinstance(row, dict)
                or set(row) != {'name', 'workflow_allowlist', 'publication_entrypoints', 'npm_enabled'}
                or not isinstance(row['name'], str) or row['name'] in result):
            raise ValueError('managed publication target is malformed or duplicate')
        name = row['name']; selected = row['workflow_allowlist']; declared = row['publication_entrypoints']
        if (name not in FAMILY_REPOSITORIES or not isinstance(selected, list)
                or any(not isinstance(x, str) for x in selected) or len(set(selected)) != len(selected)
                or not set(selected) <= known or not isinstance(declared, dict)
                or set(declared) != set(selected) or not set(selected) <= set(publishers)
                or type(row['npm_enabled']) is not bool):
            raise ValueError('managed publication target selection is invalid')
        for workflow, controls in declared.items():
            if workflow == 'deploy-docs':
                if name == 'bijux-ontology':
                    raise ValueError('documentation destination requires an approved managed repository')
                destination = {'repository': name, 'path': '/' if name == 'bijux.github.io' else f'/{name}/'}
                accepted = [destination]
                if name in {'bijux-std', 'bijux-iac'}:
                    accepted.append({'repository': 'bijux.github.io',
                                     'path': '/standards/' if name == 'bijux-std' else '/infrastructure/'})
                if (not isinstance(controls, dict)
                        or set(controls) != {'mode', 'controller', 'refs', 'destination'}
                        or controls['mode'] != 'manual-only' or controls['controller'] != 'iac'
                        or controls['refs'] != 'main-only' or controls['destination'] not in accepted):
                    raise ValueError('managed documentation destination or control is invalid')
            elif controls != {'mode': 'manual-only', 'controller': 'iac'}:
                raise ValueError('managed publisher must require manual IaC control')
            if workflow == IMAGE and name not in {'bijux-std', 'bijux-iac'}:
                raise ValueError('foundation image capability requires its owning namespace')
        result[name] = copy.deepcopy(row)
    if set(result) != set(FAMILY_REPOSITORIES):
        raise ValueError('managed publication targets differ from independently approved inventory')
    return result


@contextmanager
def snapshot_scope():
    if _snapshot.get() is not None:
        yield
        return
    token = _snapshot.set(load())
    try:
        yield
    finally:
        _snapshot.reset(token)


def current() -> dict:
    value = _snapshot.get()
    return copy.deepcopy(value if value is not None else load())
