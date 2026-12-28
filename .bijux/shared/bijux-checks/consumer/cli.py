"""The same declaration, discovery, check, plan and explicit update entrypoint."""
from __future__ import annotations

import argparse
from pathlib import Path

from . import ConsumerError, declaration, ownership, source, transaction


def prepare(root: Path):
    value = declaration.load(root)
    checkout = source.cache_path(root, value['source']['revision'])
    if not checkout.exists():
        raise ConsumerError('exact source is unavailable; run materialize explicitly (check/plan never fetch)')
    files, effective = source.payload(checkout, value['source']['revision'], value['capabilities'])
    return ownership.plan(root, value, files, effective)


def execute(arguments) -> tuple[dict, int]:
    root = declaration.physical(arguments.root)
    declaration.runtime()
    if arguments.command == 'recover':
        return transaction.recover(root), 0
    if arguments.command == 'declare':
        value = declaration.validate({'schema': 1, 'source': {'url': declaration.SOURCE_URL, 'revision': arguments.revision},
                                      'capabilities': arguments.capability})
        declaration.conflicts(root, value)
        destination = root / declaration.DECLARATION
        if destination.exists() or destination.is_symlink():
            raise ConsumerError('consumer declaration already exists; edit and review it explicitly')
        with destination.open('xb') as stream:
            stream.write(ownership.canonical(value))
        return {'schema': 1, 'status': 'declared', 'path': declaration.DECLARATION, 'declaration': value}, 0
    value = declaration.load(root)
    checkout = source.cache_path(root, value['source']['revision'])
    if arguments.command == 'discover':
        result = {'schema': 1, 'status': 'discovered', 'declaration': value,
                  'supported_capabilities': list(declaration.CAPABILITIES),
                  'source_status': 'unavailable', 'network_requests': 0}
        if checkout.exists() or checkout.is_symlink():
            files, effective = source.payload(checkout, value['source']['revision'], value['capabilities'])
            result.update(source_status='verified', effective_capabilities=effective, owned_paths=sorted(files))
        return result, 0
    if arguments.command == 'materialize':
        checkout = source.materialize(root, value['source']['revision'], offline=arguments.offline)
        files, effective = source.payload(checkout, value['source']['revision'], value['capabilities'])
        return {'schema': 1, 'status': 'materialized', 'source': value['source'],
                'cache': checkout.relative_to(root).as_posix(), 'effective_capabilities': effective,
                'owned_paths': sorted(files)}, 0
    record, files = prepare(root)
    if arguments.command == 'update':
        result = transaction.apply(root, record, files, expected_plan=arguments.plan_sha256,
                                   reobserve=lambda: prepare(root)[0])
        return result, 0
    if arguments.command == 'check':
        return record, 2 if record['conflicts'] else 1 if record['changes'] else 0
    return record, 2 if record['conflicts'] else 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path.cwd(), help='explicit consumer root; product manifests and repository names are not required')
    commands = parser.add_subparsers(dest='command', required=True)
    declare = commands.add_parser('declare', help='explicitly create the consumer-owned declaration')
    declare.add_argument('--revision', required=True)
    declare.add_argument('--capability', action='append', required=True, choices=declaration.CAPABILITIES)
    commands.add_parser('discover', help='read declaration and any already materialized inventory without fetching')
    materialize = commands.add_parser('materialize', help='explicitly fetch the exact public source into the consumer artifact cache')
    materialize.add_argument('--offline', action='store_true', help='require the previously verified cache')
    commands.add_parser('check', help='read-only ownership and drift check; never fetch')
    commands.add_parser('plan', help='read-only deterministic owned-file plan; never fetch')
    update = commands.add_parser('update', help='apply the exact reviewed plan; never fetch, stage or commit')
    update.add_argument('--plan-sha256', help='required for a changing update; copy the digest from reviewed plan output')
    commands.add_parser('recover', help='explicitly restore an interrupted update; refuse independently changed work')
    arguments = parser.parse_args(argv)
    try:
        result, status = execute(arguments)
    except (ConsumerError, OSError, UnicodeError) as error:
        result, status = {'schema': 1, 'status': 'blocked', 'error': str(error)}, 2
    print(ownership.canonical(result).decode(), end='')
    return status
