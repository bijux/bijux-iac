"""Run a reviewed immutable image with read-only inputs and no container authority."""
from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path
import selectors
import shutil
import subprocess
import tempfile
import time
import uuid

from .. import ConsumerError, declaration, source
from . import resolver

MAX_OUTPUT = 32 * 1024 * 1024
ENTRYPOINT = ['python', '-I', '/opt/bijux-std/entrypoint.py']


def invoke(engine: str, arguments: list[str], *, deadline=180) -> tuple[bytes, int]:
    executable = shutil.which(engine)
    if executable is None:
        raise ConsumerError('container engine is unavailable; no host source or mutable tag fallback was selected')
    environment = {key: value for key, value in os.environ.items()
                   if key in {'PATH', 'HOME', 'DOCKER_HOST', 'DOCKER_CONTEXT', 'DOCKER_CONFIG', 'SSH_AUTH_SOCK'}}
    try:
        process = subprocess.Popen([executable, *arguments], env=environment,
                                   stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except OSError as error:
        raise ConsumerError('container engine could not start') from error
    streams = selectors.DefaultSelector()
    for pipe in (process.stdout, process.stderr):
        streams.register(pipe, selectors.EVENT_READ)
    output = bytearray(); count = 0; started = time.monotonic()
    try:
        while streams.get_map():
            remaining = deadline - (time.monotonic() - started)
            if remaining <= 0:
                raise ConsumerError('container engine exceeded its operation deadline')
            for key, _ in streams.select(min(remaining, 1)):
                body = os.read(key.fileobj.fileno(), 65536)
                if not body:
                    streams.unregister(key.fileobj)
                    continue
                count += len(body)
                if count > MAX_OUTPUT:
                    raise ConsumerError('container engine output exceeded its bounded interface')
                if key.fileobj is process.stdout:
                    output.extend(body)
        return bytes(output), process.wait(timeout=max(0.001, deadline - (time.monotonic() - started)))
    except (ConsumerError, subprocess.TimeoutExpired):
        process.kill(); process.wait()
        raise ConsumerError('container engine deadline or output bound refused the operation')
    except BaseException:
        process.kill(); process.wait()
        raise
    finally:
        streams.close()
        process.stdout.close(); process.stderr.close()


def decode(body: bytes):
    try:
        return json.loads(body, object_pairs_hook=declaration.unique_object,
                          parse_constant=lambda _: (_ for _ in ()).throw(ValueError('nonfinite JSON')))
    except (ValueError, UnicodeError) as error:
        raise ConsumerError('container engine returned an invalid JSON interface') from error


def resolve(value: dict, *, command: str, candidate=None, profile='standards') -> dict:
    if value['schema'] != 3:
        raise ConsumerError('image resolution requires an explicit schema 3 declaration')
    if profile not in value['runtimes']:
        raise ConsumerError('requested runtime profile is not declared')
    path = candidate or Path(__file__).with_name('releases.json')
    return resolver.resolve(value['runtimes'][profile], declaration.json_file(path), command=command,
                            source_revision=declaration.selection(value)['source']['revision'] if profile == 'standards' else None,
                            allow_candidate=candidate is not None)


def inspect(engine: str, resolved: dict) -> str:
    """The reviewed catalogue binds index/platform/config before any image executes."""
    reference = resolved['reference']
    identifier = resolved['manifest_digest']
    lookup = reference['image'].split('@', 1)[1]
    raw, status = invoke(engine, ['image', 'inspect', '--platform', reference['platform'], lookup])
    if status:
        # Classic Docker stores local images by config ID; containerd exposes
        # their leaf manifest. Both are bound by the same reviewed OCI graph.
        lookup = resolved['configuration_digest']
        raw, status = invoke(engine, ['image', 'inspect', '--platform', reference['platform'], lookup])
    if status:
        raise ConsumerError('exact runtime is unavailable offline; explicitly materialize it first')
    rows = decode(raw)
    if not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict):
        raise ConsumerError('container image inspection has an unexpected population')
    row = rows[0]; config = row.get('Config', {})
    if not isinstance(config, dict) or not isinstance(config.get('Labels'), dict):
        raise ConsumerError('physical image has no supported executable configuration')
    labels = config['Labels']
    physical = row.get('Id')
    descriptor = row.get('Descriptor')
    if (physical not in (identifier, resolved['configuration_digest'])
            or (physical == identifier and (not isinstance(descriptor, dict) or descriptor.get('digest') != identifier))
            or row.get('Os') != 'linux'
            or 'linux/' + str(row.get('Architecture')) != reference['platform']
            or config.get('User') not in ('65532', '65532:65532')
            or config.get('Entrypoint') != ENTRYPOINT
            or labels.get('org.opencontainers.image.revision') != reference['source_revision']
            or labels.get('org.opencontainers.image.version') != resolved['version']
            or labels.get('io.bijux.interface') != str(reference['interface'])):
        raise ConsumerError('physical image configuration, platform or executable identity differs from reviewed metadata')
    if resolved['scope'] == 'reviewed-release' and reference['image'] not in (row.get('RepoDigests') or []):
        raise ConsumerError('physical image is not bound to the reviewed repository/index digest')
    return lookup


def mount(path: Path) -> str:
    if path.is_dir():
        path = declaration.physical(path)
    else:
        if not declaration.regular(path):
            raise ConsumerError('container metadata bind is not an ordinary file')
        path = declaration.physical(path.parent) / path.name
    if any(char in str(path) for char in ',\n\r\0'):
        raise ConsumerError('container bind paths cannot contain delimiter or control aliases')
    for reserved in (Path('/opt/bijux-std'), Path('/output'), Path('/proc'), Path('/sys'), Path('/dev'), Path('/tmp')):
        if path == reserved or path in reserved.parents or (reserved != Path('/tmp') and reserved in path.parents):
            raise ConsumerError('consumer bind would replace a reserved runtime boundary: ' + str(path))
    return 'type=bind,src=' + str(path) + ',dst=' + str(path) + ',readonly'


def input_mounts(root: Path) -> list[str]:
    paths = {root}
    # A linked worktree keeps its metadata elsewhere. Preserve the real paths and
    # mount both metadata directories read-only rather than inventing a .git tree.
    worktree = next((parent for parent in (root, *root.parents) if (parent / '.git').exists()), None)
    if worktree is not None:
        paths.add(worktree / '.git')
        for option in ('--absolute-git-dir', '--git-common-dir'):
            raw = source.git(worktree, 'rev-parse', option).decode().strip()
            path = Path(raw)
            if not path.is_absolute():
                path = worktree / path
            paths.add(declaration.physical(path))
    return [part for path in sorted(paths, key=str) for part in ('--mount', mount(path))]


def run(engine: str, root: Path, resolved: dict, command: str, *, export=False,
        stage_parent=None, plan_sha256=None) -> tuple[dict, int]:
    identifier = inspect(engine, resolved)
    arguments = ['create', '--pull=never', '--platform', resolved['reference']['platform'],
                 '--network=none', '--read-only', '--cap-drop=ALL', '--security-opt=no-new-privileges',
                 '--pids-limit=64', '--memory=512m', '--cpus=2', '--user=65532:65532',
                 '--tmpfs', '/tmp:rw,noexec,nosuid,nodev,size=16m', *input_mounts(root)]
    if stage_parent is not None:
        parent = declaration.physical(stage_parent)
        if any(char in str(parent) for char in ',\n\r\0'):
            raise ConsumerError('stage output bind contains delimiter or control aliases')
        arguments += ['--mount', 'type=bind,src=' + str(parent) + ',dst=/output']
    arguments.append(identifier)
    if export:
        arguments += ['export-source']
    elif stage_parent is not None:
        arguments += ['--root', str(root), '--output', '/output/stage', command,
                      '--plan-sha256', plan_sha256]
    else:
        arguments += ['--root', str(root), command]
    body, status = execute_owned(engine, arguments)
    result = decode(body)
    if not isinstance(result, dict) or status not in (0, 1, 2):
        raise ConsumerError('runtime did not return a supported machine-readable result')
    return result, status


def execute_owned(engine: str, create_arguments: list[str]) -> tuple[bytes, int]:
    """Attach only after exact CID receipt and clean that owned CID on every exit."""
    if (not isinstance(create_arguments, list) or not create_arguments or create_arguments[0] != 'create'
            or not all(isinstance(value, str) for value in create_arguments)
            or any(value == '--name' or value.startswith('--name=') for value in create_arguments)):
        raise ConsumerError('owned execution requires create arguments without a caller-selected container identity')
    name = 'bijux-standards-' + uuid.uuid4().hex
    arguments = ['create', '--name', name, *create_arguments[1:]]
    # Creating an inert container first gives cleanup a positively owned identity.
    # Killing an attached Docker client alone does not stop a daemon-side workload.
    try:
        body, status = invoke(engine, arguments)
    except (ConsumerError, KeyboardInterrupt) as error:
        raise ConsumerError('container creation is unconfirmed; no workload was started; preserve this name: ' + name) from error
    identifier = body.decode('ascii', errors='replace').strip()
    if status or len(identifier) != 64 or any(char not in '0123456789abcdef' for char in identifier):
        raise ConsumerError('container creation did not return its exact owned identity; no workload was started: ' + name)
    try:
        body, status = invoke(engine, ['start', '--attach', identifier])
    finally:
        try:
            _, removed = invoke(engine, ['rm', '--force', identifier], deadline=30)
        except (ConsumerError, OSError) as error:
            raise ConsumerError('owned container cleanup is unconfirmed; preserve this identity: ' + identifier) from error
        if removed:
            raise ConsumerError('owned container cleanup is unconfirmed; preserve this identity: ' + identifier)
    return body, status


def stage(engine: str, root: Path, resolved: dict, record: dict, payload: dict) -> Path:
    """Retain a separate image proposal; verify all bytes before host application."""
    from .. import ownership, transaction
    directory = transaction.artifact_path(root, 'artifacts/bijux-std/stages')
    directory.mkdir(parents=True, exist_ok=True)
    parent = Path(tempfile.mkdtemp(prefix='proposal-', dir=directory))
    # The image stays UID65532; only this new output directory is writable by it.
    parent.chmod(0o777)
    result, status = run(engine, root, resolved, 'update', stage_parent=parent,
                         plan_sha256=record['plan_sha256'])
    output = parent / 'stage'
    expected_files = [{'path': row['path'], **row['after']} for row in record['changes'] if row['after'] is not None]
    expected = {'schema_version': 1, 'status': 'staged', 'plan': record,
                'staged_files': expected_files,
                'removed_paths': [row['path'] for row in record['changes'] if row['after'] is None]}
    if status or ownership.canonical(result) != ownership.canonical(expected):
        raise ConsumerError('image staged proposal differs from the independently verified host plan; retained output was not applied')
    declaration.physical(output)
    receipt = declaration.json_file(output / 'stage.json')
    if ownership.canonical(receipt) != ownership.canonical(expected):
        raise ConsumerError('staged receipt differs from the image result; no proposal was applied')
    actual = set()
    for path in output.rglob('*'):
        if path.is_symlink():
            raise ConsumerError('staged output contains an alias; no proposal was applied')
        if path.is_dir():
            continue
        declaration.regular(path)
        actual.add(path.relative_to(output).as_posix())
    wanted = {'stage.json'} | {'after/' + item['path'] for item in expected_files}
    if actual != wanted:
        raise ConsumerError('staged output has omitted or unowned files; no proposal was applied')
    for item in expected_files:
        path = ownership.target(output / 'after', item['path'])
        body, executable = payload[item['path']]
        if path.read_bytes() != body or bool(path.stat().st_mode & 0o111) != executable:
            raise ConsumerError('physical staged bytes or execute intent differ from independently verified source; no proposal was applied')
    parent.chmod(0o755)
    return output


def materialize(engine: str, root: Path, resolved: dict, *, offline: bool) -> Path:
    if not offline:
        if resolved['scope'] == 'local-candidate':
            inspect(engine, resolved)
        else:
            _, status = invoke(engine, ['pull', '--platform', resolved['reference']['platform'], resolved['reference']['image']])
            if status:
                raise ConsumerError('exact immutable image materialization failed; no alternate source was selected')
    result, status = run(engine, root, resolved, 'materialize', export=True)
    if status or set(result) != {'schema_version', 'source_revision', 'pack_sha256', 'pack_base64'}:
        raise ConsumerError('runtime source export is incomplete')
    try:
        body = base64.b64decode(result['pack_base64'], validate=True)
    except (ValueError, TypeError) as error:
        raise ConsumerError('runtime source export is not canonical base64') from error
    if (type(result['schema_version']) is not int or result['schema_version'] != 1
            or result['source_revision'] != resolved['reference']['source_revision']
            or hashlib.sha256(body).hexdigest() != result['pack_sha256']):
        raise ConsumerError('runtime exported a different immutable source')
    return source.install_pack(root, result['source_revision'], body)
