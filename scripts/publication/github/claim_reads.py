"""Read claim sources through the pinned read-only native proof transport."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re
import subprocess

from scripts.execution import inputs
from scripts.governance.transition.github import proof_transport
from scripts.governance.transition.providers import InvocationBudget
from scripts.io.source import source_bytes
from scripts.publication.credentials import require
from scripts.standards import runtime
from scripts.standards.source import clean_checkout, git


def fresh_directory(path):
    path = Path(path).absolute()
    require(path.resolve() == path and not any(parent.is_symlink() for parent in (path, *path.parents))
            and not path.exists(), 'Claim evidence requires a fresh ordinary owned destination')
    path.parent.mkdir(parents=True, exist_ok=True)
    path.mkdir(mode=0o700)
    return path


def accepted_inputs(root, revision):
    """Bind every selected physical byte to its committed ordinary Git blob."""
    root = clean_checkout(root, revision); expected = {}; total = 0
    for row in filter(None, git(root, 'ls-tree', '-rz', '--full-tree', revision, binary=True).split(b'\0')):
        header, name = row.split(b'\t', 1); name = name.decode()
        if not inputs.selected(name):
            continue
        mode, kind, oid = header.decode().split()
        require(kind == 'blob' and mode in {'100644', '100755'},
                'Claim input inventory cannot use committed aliases or special files')
        body = source_bytes(root / name); total += len(body)
        require(hashlib.sha1(b'blob ' + str(len(body)).encode() + b'\0' + body).hexdigest() == oid
                and bool((root / name).stat().st_mode & 0o111) == (mode == '100755'),
                'Physical claim input bytes or execute intent differ from accepted Git source')
        expected[name] = hashlib.sha256(body).hexdigest()
        require(len(expected) <= 2000 and total <= 64 * 1024 * 1024,
                'Claim source inventory exceeds its bounded population or bytes')
    require(inputs.FILES <= set(expected) and inputs.local(root) == expected,
            'Claim input inventory omits committed inputs or adds uncommitted selected bytes')
    return dict(sorted(expected.items()))


class Broker:
    """The explicit built-in read credential is never a settings or package writer."""
    def __init__(self, root, *, gh, token, home, execute=subprocess.run):
        require(isinstance(token, str) and 0 < len(token) <= 16384
                and all(32 < ord(char) < 127 for char in token), 'Explicit native read-only claim token required')
        row = runtime.release(Path(root) / 'configs/publication/gh-runtime.json')['platforms'][runtime.target_platform()]
        path = Path(gh).absolute()
        self.pins = {'github': {'path': str(path), 'sha256': row['executable_sha256'], 'version': runtime.VERSION}}
        self.write_enabled = False; self.execute = InvocationBudget(execute=execute)
        self.home = fresh_directory(home)
        self.environment = {'PATH': '/usr/bin:/bin', 'HOME': str(self.home), 'GH_CONFIG_DIR': str(self.home / 'gh'),
            'GH_TOKEN': token, 'GH_HOST': 'github.com', 'GH_PROMPT_DISABLED': '1', 'LANG': 'C', 'LC_ALL': 'C'}
        self.initial_environment = dict(self.environment)
        self.check_binary('github'); self.check_environment()

    def check_binary(self, provider):
        require(provider == 'github' and self.write_enabled is False, 'Claim transport supplies no provider writer')
        pin = self.pins['github']; path = Path(pin['path'])
        require(path.resolve() == path and os.access(path, os.X_OK)
                and runtime.digest(path, runtime.MAX_EXECUTABLE) == pin['sha256'],
                'Claim verifier executable differs from the source-owned release lock')

    def check_environment(self):
        require(self.write_enabled is False and self.environment == self.initial_environment
                and not self.home.is_symlink() and self.home.resolve() == self.home,
                'Claim reader environment or read-only mode changed')

    def check_origin(self, provider):
        require(provider == 'github', 'Claim reader cannot select another API provider')
        self.check_environment(); self.check_binary(provider)
        # All configuration lives in the fresh owning home. No ambient profile,
        # host, proxy, token helper or socket setting is inherited.
        config = Path(self.environment['GH_CONFIG_DIR'])
        require(not config.is_symlink() and (not config.exists() or config.is_dir()
                and not any(config.iterdir())), 'Claim transport does not admit mutable CLI configuration')


class Reader(proof_transport.Reader):
    """Read only fixed production roots and their accepted official action graph."""
    def namespace(self, repository):
        require(repository in proof_transport.FOUNDATIONS or repository == 'ruby/setup-ruby'
                or isinstance(repository, str) and re.fullmatch(r'actions/[A-Za-z0-9_.-]+', repository),
                'Claim closure left its fixed foundation and official action domains')

    def repository_identity(self, repository, value):
        if repository != 'ruby/setup-ruby':
            return super().repository_identity(repository, value)
        self.namespace(repository)
        require(isinstance(value, dict) and value.get('nameWithOwner', value.get('full_name')) == repository
                and value.get('isPrivate', value.get('private')) is False
                and type(value.get('databaseId', value.get('id'))) is int
                and value.get('databaseId', value.get('id')) > 0
                and value.get('owner', {}).get('login') == 'ruby',
                'Accepted Ruby action public source ownership differs')


def source_closure(reader, parse, *, repository, revision, path):
    source = proof_transport.Sources(reader)
    root = {'kind': 'root', 'repository': repository, 'revision': revision, 'path': path}
    # The same node serves the explicitly admitted inline signer; there is no
    # candidate-selected reusable signer or duplicated workflow owner.
    graph = proof_transport.build_closure(source, parse, root, root)
    return graph, source
