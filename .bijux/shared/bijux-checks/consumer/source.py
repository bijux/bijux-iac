"""Explicit public materialization and offline immutable source verification."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from . import ConsumerError
from .declaration import CAPABILITIES, SOURCE_URL, physical, regular


def git(root: Path, *arguments: str, input=None) -> bytes:
    environment = {key: value for key, value in os.environ.items() if not key.startswith('GIT_')}
    environment.update(GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull,
                       GIT_TERMINAL_PROMPT='0', GIT_NO_REPLACE_OBJECTS='1', GIT_OPTIONAL_LOCKS='0')
    owner = next((parent for parent in (root, *root.parents) if (parent / '.git').exists()), root)
    command = ['git', '-c', 'safe.directory=' + str(root), '-c', 'safe.directory=' + str(owner),
               '-c', 'core.hooksPath=' + os.devnull, '-c', 'core.fsmonitor=false',
               '-c', 'protocol.ext.allow=never', '-c', 'protocol.file.allow=never', '-C', str(root), *arguments]
    try:
        result = subprocess.run(command, env=environment, input=input, capture_output=True, timeout=180)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ConsumerError('Git is unavailable or exceeded the source operation deadline') from error
    if result.returncode:
        # Transport diagnostics can contain credential-bearing local Git configuration.
        raise ConsumerError(f'Git source operation failed ({arguments[0]}); no alternate source was selected')
    return result.stdout


def cache_path(root: Path, revision: str) -> Path:
    return root / 'artifacts/bijux-std/sources' / revision


def lookup(root: Path, revision: str, embedded: Path | None = None) -> Path:
    if embedded is not None and git(embedded, 'rev-parse', 'HEAD').decode().strip() == revision:
        verify_identity(embedded, revision)
        return embedded
    return cache_path(root, revision)


def install_pack(root: Path, revision: str, body: bytes) -> Path:
    """Import Git objects, never image-supplied hooks, configuration or filesystem paths."""
    target = cache_path(root, revision)
    if target.exists() or target.is_symlink():
        verify_identity(target, revision)
        return target
    parent = target.parent
    for member in (parent, *parent.parents):
        if member == root.parent:
            break
        if member.is_symlink() or (member.exists() and not member.is_dir()):
            raise ConsumerError('source cache path must contain only regular directories')
    parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix='source-', dir=parent))
    stage.chmod(0o755)  # Canonical public source must remain readable by the non-root image.
    try:
        git(stage, 'init', '--quiet', '--object-format=sha1')
        git(stage, 'remote', 'add', 'origin', SOURCE_URL)
        git(stage, 'sparse-checkout', 'init', '--no-cone')
        git(stage, 'sparse-checkout', 'set', '--no-cone', '--stdin', input=b'/shared/\n/LICENSE\n/NOTICE\n')
        git(stage, 'index-pack', '--stdin', input=body)
        (stage / '.git/shallow').write_text(revision + '\n')
        git(stage, 'update-ref', 'HEAD', revision)
        git(stage, 'read-tree', '--reset', '-u', revision)
        verify_identity(stage, revision)
        stage.rename(target)
    finally:
        if stage.exists():
            shutil.rmtree(stage)
    return target


def verify_identity(source: Path, revision: str):
    physical(source)
    if not (source / '.git').is_dir() or (source / '.git').is_symlink():
        raise ConsumerError('materialized source requires its own physical Git directory')
    if git(source, 'rev-parse', '--show-toplevel').decode().strip() != str(source):
        raise ConsumerError('materialized source is not an exact repository root')
    if git(source, 'config', '--null', '--get-all', 'remote.origin.url') != (SOURCE_URL + '\0').encode():
        raise ConsumerError('materialized source must have one exact canonical HTTPS origin')
    if git(source, 'rev-parse', 'HEAD').decode().strip() != revision:
        raise ConsumerError('materialized source HEAD differs from the declaration')
    if git(source, 'status', '--porcelain', '--untracked-files=all'):
        raise ConsumerError('materialized source has modified or untracked inputs')


def materialize(root: Path, revision: str, *, offline=False) -> Path:
    target = cache_path(root, revision)
    if target.exists() or target.is_symlink():
        verify_identity(target, revision)
        return target
    if offline:
        raise ConsumerError('exact source is unavailable offline; explicitly materialize it first')
    # Only explicit materialization writes this cache; discover/check/plan never fetch.
    parent = target.parent
    for member in (parent, *parent.parents):
        if member == root.parent:
            break
        if member.is_symlink() or (member.exists() and not member.is_dir()):
            raise ConsumerError('source cache path must contain only regular directories')
    parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix='source-', dir=parent))
    stage.chmod(0o755)
    try:
        git(stage, 'init', '--quiet')
        git(stage, 'remote', 'add', 'origin', SOURCE_URL)
        git(stage, 'fetch', '--quiet', '--depth', '1', 'origin', revision)
        if git(stage, 'rev-parse', 'FETCH_HEAD^{commit}').decode().strip() != revision:
            raise ConsumerError('public source fetch returned a different commit')
        git(stage, 'checkout', '--quiet', '--detach', revision)
        verify_identity(stage, revision)
        stage.rename(target)
    finally:
        if stage.exists():
            shutil.rmtree(stage)
    return target


def tree_files(source: Path, revision: str, prefix: str) -> dict[str, tuple[bytes, bool]]:
    """Check actual paths against committed blobs, independently of index flags."""
    files = {}
    records = git(source, 'ls-tree', '-rz', '--full-tree', revision, '--', prefix).split(b'\0')
    for record in filter(None, records):
        header, raw_path = record.split(b'\t', 1)
        mode, kind, digest = header.decode().split()
        relative = raw_path.decode('utf-8')
        if (mode not in ('100644', '100755') or kind != 'blob'
                or '\n' in relative or '\\' in relative):
            raise ConsumerError('source requires regular UTF-8 file paths without newline/backslash aliases')
        path = source / relative
        for parent in path.parents:
            if parent == source:
                break
            if parent.is_symlink():
                raise ConsumerError('source contains an aliased directory')
        if not regular(path):
            raise ConsumerError(f'committed source file is missing: {relative}')
        body = path.read_bytes()
        actual = hashlib.sha1(b'blob ' + str(len(body)).encode() + b'\0' + body).hexdigest()
        executable = bool(path.stat().st_mode & 0o111)
        if actual != digest or executable != (mode == '100755'):
            raise ConsumerError(f'source bytes or execute intent differ from the immutable commit: {relative}')
        files[relative] = (body, executable)
    return files


def inventory(source: Path, revision: str) -> dict[str, list[str]]:
    files = tree_files(source, revision, 'shared/bijux-checks/bijux-std-checks.yml')
    body = files.get('shared/bijux-checks/bijux-std-checks.yml')
    if body is None:
        raise ConsumerError('source has no supported broad capability contract')
    contract = {}; selected = None; active = False
    for line in body[0].decode().splitlines():
        if line == 'capabilities:':
            active = True
        elif line and not line.startswith(' '):
            active = False
        elif active and line.startswith('  ') and not line.startswith('    ') and line.endswith(':'):
            selected = line.strip()[:-1]; contract[selected] = []
        elif active and line.startswith('    - ') and selected is not None:
            path = line[6:]
            if not path.startswith('shared/bijux-') or '/' in path.removeprefix('shared/') or '..' in path:
                raise ConsumerError('source capability path is outside shared package ownership')
            contract[selected].append(path)
        elif active and line.strip():
            raise ConsumerError('unsupported source capability contract syntax')
    supported = set(CAPABILITIES)
    names = set(contract)
    # Older accepted revisions may still describe the retired UI capability.
    # Admit its historical catalogue entry without making it selectable.
    if (names not in (supported, supported | {'docs'})
            or ('docs' in contract and contract['docs'] != ['shared/bijux-docs'])
            or any(not paths or len(set(paths)) != len(paths) for paths in contract.values())):
        raise ConsumerError('source capability contract is incomplete or incompatible')
    return contract


def component_directories(source: Path, revision: str) -> set[str]:
    """Read the package inventory independently of legacy capability groupings."""
    path = 'shared/bijux-checks/bijux-std-checks.yml'
    files = tree_files(source, revision, path)
    if set(files) != {path}:
        raise ConsumerError('source has no supported package inventory')
    directories = []
    active = False
    for line in files[path][0].decode().splitlines():
        if line == 'directories:':
            if active or directories:
                raise ConsumerError('duplicate package inventory')
            active = True
        elif active and line and not line.startswith(' '):
            active = False
        elif active and line.startswith('  - '):
            directory = line[4:]
            if not re.fullmatch(r'shared/bijux-[a-z0-9][a-z0-9-]*', directory):
                raise ConsumerError('package inventory path is outside shared ownership')
            directories.append(directory)
        elif active and line.strip():
            raise ConsumerError('unsupported package inventory syntax')
    declared = set(directories)
    broad = {directory for paths in inventory(source, revision).values() for directory in paths}
    if not directories or len(declared) != len(directories) or not broad <= declared:
        raise ConsumerError('package inventory is incomplete or contains duplicates')
    return declared


def payload(source: Path, revision: str, capabilities: list[str]) -> tuple[dict, list[str]]:
    verify_identity(source, revision)
    contract = inventory(source, revision)
    selected = sorted(set(['common', *capabilities]))
    directories = sorted({path for capability in selected for path in contract[capability]})
    return package_payload(source, revision, directories), selected


def package_payload(source: Path, revision: str, directories: list[str], *, expected_inventory=None) -> dict:
    verify_identity(source, revision)
    manifest_files = tree_files(source, revision, 'shared/shared-dir-sha256.txt')
    raw_manifest = manifest_files.get('shared/shared-dir-sha256.txt')
    if raw_manifest is None:
        raise ConsumerError('immutable source directory manifest is unavailable')
    manifest = {}
    for line in raw_manifest[0].decode().splitlines():
        parts = line.split()
        if len(parts) != 2 or len(parts[0]) != 64 or parts[1] in manifest:
            raise ConsumerError('source directory manifest has invalid or duplicate membership')
        manifest[parts[1]] = parts[0]
    if expected_inventory is not None and set(manifest) != set(expected_inventory):
        raise ConsumerError('component checksum manifest has omitted or unexpected package membership')
    output = {}
    for directory in directories:
        files = tree_files(source, revision, directory)
        if not files or directory not in manifest:
            raise ConsumerError('selected source package is empty or missing from its manifest: ' + directory)
        stream = b''
        for relative, (body, executable) in sorted(files.items()):
            inner = relative.removeprefix(directory + '/')
            stream += (hashlib.sha256(body).hexdigest() + '  ./' + inner + '\n').encode()
            output['.bijux/' + relative] = (body, executable)
        if hashlib.sha256(stream).hexdigest() != manifest[directory]:
            raise ConsumerError('selected source package differs from its canonical directory digest: ' + directory)
        actual_files = {p.relative_to(source).as_posix() for p in (source / directory).rglob('*') if p.is_file() or p.is_symlink()}
        if actual_files != set(files):
            raise ConsumerError('source package includes uncommitted or hidden files: ' + directory)
    verify_identity(source, revision)
    return output


def project(checkout: Path, value: dict) -> tuple[dict, list]:
    """Retain broad capability semantics; component mode has no implicit common bundle."""
    from .declaration import selection
    value = selection(value)
    revision = value['source']['revision']
    if value['schema'] == 1:
        return payload(checkout, revision, value['capabilities'])
    from . import components
    verify_identity(checkout, revision)
    effective = components.resolve(checkout, revision, value['components'])
    inventory = components.catalogue(checkout, revision)
    expected = {path for row in inventory.values() for path in row['directories']}
    directories = sorted({path for row in effective for path in row['directories']})
    return package_payload(checkout, revision, directories, expected_inventory=expected), effective
