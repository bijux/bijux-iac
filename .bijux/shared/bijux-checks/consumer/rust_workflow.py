"""Propose a read-only GitHub Rust check from one consumer declaration."""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

from . import ConsumerError, declaration, ownership, source

CHECKOUT = 'actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1'
RUST_TOOLCHAIN = 'dtolnay/rust-toolchain@d915a31d3cb64096b97269d1c7dd6373c82e7d31'
WORKFLOW_PATH = '.github/workflows/bijux-std-rust.yml'


def plan(root: Path, value: dict, toolchain: str) -> dict:
    if (not isinstance(toolchain, str) or len(toolchain) > 20
            or not re.fullmatch(r'[1-9][0-9]*\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)', toolchain)):
        raise ConsumerError('Rust workflow requires an explicit stable x.y.z toolchain')
    value = declaration.validate(value)
    if value['schema'] == 3:
        raise ConsumerError('Rust workflow image-mode execution is not yet qualified; select a supported source declaration')
    selected = declaration.selection(value)
    revision = selected['source']['revision']
    checkout = source.lookup(root, revision)
    if not checkout.is_dir():
        raise ConsumerError('exact source is unavailable; explicitly materialize it before generating a workflow')
    _, effective = source.project(checkout, value)
    declaration.conflicts(root, value, effective_components=effective if selected['schema'] == 2 else ())
    if selected['schema'] == 1:
        admitted = 'rust' in effective
    else:
        admitted = any(row['id'] == 'make-rust' for row in effective)
    if not admitted:
        raise ConsumerError('Rust workflow requires the selected rust capability or make-rust component')
    cache = 'artifacts/bijux-std/sources/' + revision
    bootstrap = '\n'.join([
        'set -eu',
        'for parent in artifacts artifacts/bijux-std artifacts/bijux-std/sources; do',
        '  if [ -L "$parent" ] || { [ -e "$parent" ] && [ ! -d "$parent" ]; }; then',
        '    echo "standard cache requires unaliased directories" >&2; exit 1',
        '  fi',
        '  mkdir -p "$parent"',
        'done',
        f'if [ -e "{cache}" ] || [ -L "{cache}" ]; then echo "standard cache already exists" >&2; exit 1; fi',
        f'git init --quiet "{cache}"',
        f'git -C "{cache}" remote add origin https://github.com/bijux/bijux-std.git',
        f'git -C "{cache}" -c core.hooksPath=/dev/null fetch --quiet --depth 1 origin {revision}',
        f'git -C "{cache}" -c core.hooksPath=/dev/null checkout --quiet --detach FETCH_HEAD',
    ])
    workflow = {
        'name': 'Bijux Rust standards',
        'on': {'pull_request': {}, 'merge_group': {}},
        'permissions': {'contents': 'read'},
        'jobs': {'rust': {'name': 'standards / rust format', 'runs-on': 'ubuntu-24.04',
                          'timeout-minutes': 10, 'steps': [
            {'name': 'Checkout consumer', 'uses': CHECKOUT, 'with': {'persist-credentials': False}},
            {'name': 'Fetch exact public standard', 'run': bootstrap,
             'env': {'GIT_CONFIG_NOSYSTEM': '1', 'GIT_CONFIG_GLOBAL': '/dev/null',
                     'GIT_TERMINAL_PROMPT': '0', 'GIT_ALLOW_PROTOCOL': 'https'}},
            {'name': 'Install selected Rust toolchain', 'uses': RUST_TOOLCHAIN,
             'with': {'toolchain': toolchain, 'components': 'rustfmt'}},
            {'name': 'Verify selected standard',
             'run': f'python3 -B "{cache}/shared/bijux-checks/bijux-std.py" --root . check'},
            {'name': 'Check Rust formatting',
             'run': 'make -f .bijux/shared/bijux-makes/bijux.mk BIJUX_MAKE_COMPONENTS=rust fmt',
             'env': {'RUSTUP_TOOLCHAIN': toolchain, 'CARGO_NET_OFFLINE': 'true'}},
        ]}},
    }
    content = ownership.canonical(workflow)
    return {'schema': 1, 'path': WORKFLOW_PATH, 'source_revision': revision,
            'content_sha256': hashlib.sha256(content).hexdigest(), 'content': content.decode()}
