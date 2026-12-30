"""The same declaration, discovery, check, plan and explicit update entrypoint."""
from __future__ import annotations

import argparse
from pathlib import Path

from . import ConsumerError, declaration, interface, ownership, source, transaction


def project(root: Path, checkout: Path, value: dict):
    files, effective = source.project(checkout, value)
    declaration.conflicts(root, value, effective_components=effective if declaration.selection(value)['schema'] == 2 else ())
    return files, effective


def prepare(root: Path, *, embedded=None):
    value = declaration.load(root)
    checkout = source.lookup(root, declaration.selection(value)['source']['revision'], embedded)
    if not checkout.exists():
        raise ConsumerError('exact source is unavailable; run materialize explicitly (check/plan never fetch)')
    files, effective = project(root, checkout, value)
    return ownership.plan(root, value, files, effective, embedded=embedded)


def execute(arguments) -> tuple[dict, int]:
    if arguments.embedded_source is not None:
        from .runtime.contracts import PROFILES
        if arguments.command not in PROFILES['standards']['commands']:
            raise ConsumerError('image commands cannot invoke declaration, materialization, resolution or recovery host operations')
    if arguments.command == 'version':
        return interface.describe(arguments.interface_commands), 0
    if arguments.command == 'workflow-contract':
        from . import workflow_contract
        contract = workflow_contract.read_contract(Path(__file__).with_name('workflow-contract.json'))
        return workflow_contract.project(contract, workflow_contract.parse(arguments.input.read_bytes())), 0
    root = declaration.physical(arguments.root)
    declaration.runtime()
    if arguments.command == 'rust-workflow-plan':
        from . import rust_workflow
        return rust_workflow.plan(root, declaration.load(root), arguments.toolchain), 0
    if arguments.command == 'recover':
        return transaction.recover(root), 0
    if arguments.command == 'declare':
        selected_key = 'capabilities' if arguments.capability else 'components'
        selected = arguments.capability if arguments.capability else arguments.component
        value = declaration.validate({'schema': 1 if arguments.capability else 2,
                                      'source': {'url': declaration.SOURCE_URL, 'revision': arguments.revision},
                                      selected_key: selected})
        declaration.conflicts(root, value)
        destination = root / declaration.DECLARATION
        if destination.exists() or destination.is_symlink():
            raise ConsumerError('consumer declaration already exists; edit and review it explicitly')
        with destination.open('xb') as stream:
            stream.write(ownership.canonical(value))
        return {'schema': 1, 'status': 'declared', 'path': declaration.DECLARATION, 'declaration': value}, 0
    value = declaration.load(root)
    selected = declaration.selection(value)
    if arguments.command == 'resolve':
        from .runtime import engine
        return engine.resolve(value, command=arguments.operation, candidate=arguments.candidate_catalogue,
                              profile=arguments.profile), 0
    image = value['schema'] == 3 and arguments.embedded_source is None
    if image:
        from .runtime import engine
        resolved = engine.resolve(value, command='check' if arguments.command == 'materialize' else arguments.command,
                                  candidate=arguments.candidate_catalogue)
        if arguments.command in ('discover', 'check', 'plan'):
            return engine.run(arguments.engine, root, resolved, arguments.command)
        if arguments.command == 'materialize':
            checkout = engine.materialize(arguments.engine, root, resolved, offline=arguments.offline)
        else:
            observed, status = engine.run(arguments.engine, root, resolved, 'plan')
            if status or observed.get('conflicts'):
                return observed, 2
            current = prepare(root)[0]
            if ownership.canonical(observed) != ownership.canonical(current):
                raise ConsumerError('image and independently verified host plan disagree; no changes were applied')
    else:
        checkout = source.lookup(root, selected['source']['revision'], arguments.embedded_source)
    effective_key = 'effective_capabilities' if selected['schema'] == 1 else 'effective_components'
    if arguments.command == 'discover':
        result = {'schema': 1, 'status': 'discovered', 'declaration': value,
                  'supported_capabilities': list(declaration.CAPABILITIES),
                  'source_status': 'unavailable', 'network_requests': 0}
        if value['schema'] == 3:
            available = any((parent / '.git').exists() for parent in (root, *root.parents))
            result['consumer_context'] = {
                'git_metadata': 'available' if available else 'unavailable',
                'diagnostic': 'Git staging checks use retained real metadata' if available else
                              'source archive has no Git metadata; ownership checks remain active, staged-index checks are unavailable'}
        if checkout.exists() or checkout.is_symlink():
            files, effective = project(root, checkout, value)
            result.update(source_status='verified', **{effective_key: effective}, owned_paths=sorted(files))
        return result, 0
    if arguments.command == 'materialize':
        if not image:
            if arguments.embedded_source is not None:
                raise ConsumerError('embedded runtime never fetches; materialize explicitly through the reviewed host bootstrap')
            checkout = source.materialize(root, selected['source']['revision'], offline=arguments.offline)
        files, effective = project(root, checkout, value)
        return {'schema': 1, 'status': 'materialized', 'source': selected['source'],
                'cache': checkout.relative_to(root).as_posix(), effective_key: effective,
                'owned_paths': sorted(files)}, 0
    record, files = prepare(root) if arguments.embedded_source is None else prepare(root, embedded=arguments.embedded_source)
    if arguments.command == 'update':
        if arguments.embedded_source is not None:
            raise ConsumerError('image input is read-only; stage its reviewed plan and apply using the host transaction interface')
        staged = None
        if image and record['changes'] and not record['conflicts']:
            if arguments.plan_sha256 != record['plan_sha256']:
                raise ConsumerError('explicit update requires the exact reviewed plan_sha256; no proposal was applied')
            staged = engine.stage(arguments.engine, root, resolved, record, files)
        result = transaction.apply(root, record, files, expected_plan=arguments.plan_sha256,
                                   reobserve=lambda: prepare(root)[0])
        if staged is not None:
            result['staged_proposal'] = staged.relative_to(root).as_posix()
        return result, 0
    if arguments.command == 'check':
        return record, 2 if record['conflicts'] else 1 if record['changes'] else 0
    return record, 2 if record['conflicts'] else 0


def component_argument(text: str) -> dict:
    import re
    match = re.fullmatch(r'([a-z][a-z0-9-]{0,63})@([1-9][0-9]*)', text)
    if not match:
        raise argparse.ArgumentTypeError('component selection requires ID@VERSION, for example make-rust@1')
    return {'id': match[1], 'version': int(match[2])}


def main(argv=None, *, embedded_source=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path.cwd(), help='explicit consumer root; product manifests and repository names are not required')
    parser.add_argument('--engine', default='docker', help='explicit Docker-compatible local engine; no automatic fallback')
    parser.add_argument('--candidate-catalogue', type=Path, help='separately reviewed local candidate metadata; no release claim')
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('version', help='report the installed interface without fetching or writing')
    workflow = commands.add_parser('workflow-contract', help='read-only projection of explicitly selected workflow identities')
    workflow.add_argument('--input', required=True, type=Path, help='consumer-owned JSON selection; never grants publication authority')
    rust = commands.add_parser('rust-workflow-plan', help='propose a read-only GitHub Rust formatting check')
    rust.add_argument('--toolchain', required=True, help='explicit stable Rust toolchain version, for example 1.85.0')
    declare = commands.add_parser('declare', help='explicitly create the consumer-owned declaration')
    declare.add_argument('--revision', required=True)
    selection = declare.add_mutually_exclusive_group(required=True)
    selection.add_argument('--capability', action='append', choices=declaration.CAPABILITIES)
    selection.add_argument('--component', action='append', type=component_argument, metavar='ID@VERSION')
    commands.add_parser('discover', help='read declaration and any already materialized inventory without fetching')
    resolve = commands.add_parser('resolve', help='validate independently trusted immutable runtime metadata without executing or fetching')
    resolve.add_argument('--profile', choices=('standards', 'governance-read-only'), default='standards')
    resolve.add_argument('--operation', default='check')
    resolve.add_argument('--candidate-catalogue', type=Path, default=argparse.SUPPRESS,
                         help='explicitly reviewed local candidate metadata; never publication evidence')
    materialize = commands.add_parser('materialize', help='explicitly fetch the exact public source into the consumer artifact cache')
    materialize.add_argument('--offline', action='store_true', help='require the previously verified cache')
    commands.add_parser('check', help='read-only ownership and drift check; never fetch')
    commands.add_parser('plan', help='read-only deterministic owned-file plan; never fetch')
    update = commands.add_parser('update', help='apply the exact reviewed plan; never fetch, stage or commit')
    update.add_argument('--plan-sha256', help='required for a changing update; copy the digest from reviewed plan output')
    commands.add_parser('recover', help='explicitly restore an interrupted update; refuse independently changed work')
    arguments = parser.parse_args(argv)
    arguments.embedded_source = embedded_source
    if embedded_source is None:
        arguments.interface_commands = tuple(commands.choices)
    else:
        from .runtime.contracts import PROFILES
        arguments.interface_commands = tuple(name for name in commands.choices if name in PROFILES['standards']['commands'])
    try:
        result, status = execute(arguments)
    except (ConsumerError, OSError, UnicodeError) as error:
        result, status = {'schema': 1, 'status': 'blocked', 'error': str(error)}, 2
    print(ownership.canonical(result).decode(), end='')
    return status
