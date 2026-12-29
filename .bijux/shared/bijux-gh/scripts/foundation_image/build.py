"""Build one admitted source/platform once and qualify those exact OCI bytes.

The caller authenticates accepted GitHub source before supplying this checkout.
Local Git identity is necessary, not accepted-main or operator approval. A failed
or uncertain build is retained under its fresh output; this driver never retries.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import selectors
import signal
import shutil
import subprocess
import time

from consumer import source as git_source
from . import builder, contracts, evidence, layout, local_image, oci, payload, qualification
from .source import captured

MAX_COMMAND_BYTES = 32 * 1024 * 1024
COMMAND_TIMEOUT = 180
BUILD_TIMEOUT = 600


def require(condition, message):
    if not condition:
        raise ValueError(message)


def run_bounded(argv, *, cwd, env, timeout):
    """Bound client bytes/time; an uncertain daemon-side build remains unresolved."""
    process = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
    streams = selectors.DefaultSelector()
    for stream in (process.stdout, process.stderr):
        streams.register(stream, selectors.EVENT_READ)
    stdout = bytearray();stderr = bytearray();started = time.monotonic()
    try:
        while streams.get_map():
            remaining = timeout - (time.monotonic() - started)
            require(remaining > 0, 'build command exceeded its operation deadline')
            for key, _ in streams.select(min(remaining, 1)):
                body = os.read(key.fileobj.fileno(), 65536)
                if not body:
                    streams.unregister(key.fileobj);continue
                (stdout if key.fileobj is process.stdout else stderr).extend(body)
                require(len(stdout) + len(stderr) <= MAX_COMMAND_BYTES, 'build command output exceeded its byte bound')
        status = process.wait(timeout=max(0.001, timeout - (time.monotonic() - started)))
        return bytes(stdout), bytes(stderr), status
    except BaseException as error:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.wait()
        error.captured_stdout = bytes(stdout)
        error.captured_stderr = bytes(stderr)
        raise
    finally:
        streams.close();process.stdout.close();process.stderr.close()


def admit_source(root, request):
    root = qualification.physical(root)
    revision = git_source.git(root, 'rev-parse', 'HEAD').decode().strip()
    require(revision == request['source_revision'], 'source checkout HEAD differs from the independently accepted commit')
    require(git_source.git(root, 'rev-parse', '--show-toplevel').decode().strip() == str(root),
            'image source must be the exact physical repository root')
    origins = git_source.git(root, 'config', '--null', '--get-all', 'remote.origin.url')
    require(origins in ((('https://github.com/' + request['repository']) + '\0').encode(),
                        (('https://github.com/' + request['repository'] + '.git') + '\0').encode(),
                        (('git@github.com:' + request['repository'] + '.git') + '\0').encode()),
            'image source requires one exact canonical owning origin')
    require(not git_source.git(root, 'status', '--porcelain', '--untracked-files=no'),
            'image source has modified or staged tracked inputs')
    require(not git_source.git(root, 'ls-files', '--others', '--', '.', ':(exclude)artifacts'),
            'image source has untracked or ignored inputs outside its owned artifacts')
    return {'commit': revision, 'tree': git_source.git(root, 'rev-parse', 'HEAD^{tree}').decode().strip(),
            'repository': request['repository'], 'clean_tracked': True, 'untracked_code_outside_artifacts': False}


def candidate_request(request):
    require(isinstance(request, dict) and request.get('operation') == 'candidate',
            'build driver accepts only normalized read-only candidate requests')
    identity = contracts.request_identity(request)
    return identity['subject']


def build_platform(source_root, request, platform, output, *, engine='docker', run_command=None, run_owned=None):
    request = candidate_request(request)
    owned = contracts.profile(request['repository'], request['repository_id'], request['owner_id'])
    require(platform in owned['platforms'], 'image build platform is outside the owning profile')
    root = qualification.physical(source_root)
    output = Path(output).absolute()
    require(output == output.resolve() and output.is_relative_to(root / 'artifacts')
            and output != root / 'artifacts' and not output.exists() and not output.is_symlink()
            and not any(char in str(output) for char in ',\n\r\0'),
            'image build output must be a fresh directory under the source-owned artifacts root')
    for parent in output.parents:
        require(not parent.is_symlink() and (not parent.exists() or parent.is_dir()),
                'image build output parent is unavailable or aliased')
    before = admit_source(root, request)
    require(isinstance(engine, str) and engine, 'installed container engine is unavailable')
    executable = shutil.which(engine)
    require(executable is not None, 'installed container engine is unavailable; no installer or alternate image was selected')
    runner = run_bounded if run_command is None else run_command
    require(callable(runner), 'image build requires its bounded command capability')
    environment = {key: value for key, value in os.environ.items()
                   if key in {'PATH', 'HOME', 'LANG', 'LC_ALL', 'TMPDIR', 'DOCKER_HOST', 'DOCKER_CONTEXT', 'DOCKER_CONFIG'}}
    environment['PYTHONDONTWRITEBYTECODE'] = '1'
    output.mkdir(parents=True)
    environment['BUILDX_CONFIG'] = str(output / 'buildx')
    (output / 'buildx').mkdir(mode=0o700)
    records = [];operation = 'tool-versions';build_attempted = False

    def run(name, argv, *, expected_status=0, timeout=COMMAND_TIMEOUT, check_source=True, retain_operation=True):
        nonlocal operation
        if retain_operation:
            operation = name
        started = time.monotonic()
        if check_source:
            require(admit_source(root, request) == before, 'accepted source changed before a build command')
        try:
            result = runner(list(argv), cwd=root, env=dict(environment), timeout=timeout)
        except BaseException as error:
            stdout = getattr(error, 'captured_stdout', b'')
            stderr = getattr(error, 'captured_stderr', b'')
            if not isinstance(stdout, bytes) or not isinstance(stderr, bytes) or len(stdout) + len(stderr) > MAX_COMMAND_BYTES:
                stdout = stderr = b''
            (output / (name + '.stdout')).write_bytes(stdout)
            (output / (name + '.stderr')).write_bytes(stderr)
            records.append({'name': name, 'argv': list(argv), 'exit_status': None, 'outcome': 'unconfirmed',
                            'error_kind': type(error).__name__, 'seconds': time.monotonic() - started,
                            'stdout_sha256': hashlib.sha256(stdout).hexdigest(),
                            'stderr_sha256': hashlib.sha256(stderr).hexdigest()})
            (output / 'commands.json').write_bytes(evidence.canonical(records))
            raise
        require(isinstance(result, tuple) and len(result) == 3 and isinstance(result[0], bytes)
                and isinstance(result[1], bytes) and type(result[2]) is int,
                'build command capability returned an unsupported result')
        stdout, stderr, status = result
        require(len(stdout) + len(stderr) <= MAX_COMMAND_BYTES, 'build command result exceeded its byte bound')
        (output / (name + '.stdout')).write_bytes(stdout);(output / (name + '.stderr')).write_bytes(stderr)
        records.append({'name': name, 'argv': list(argv), 'exit_status': status, 'seconds': time.monotonic() - started,
                        'stdout_sha256': hashlib.sha256(stdout).hexdigest(), 'stderr_sha256': hashlib.sha256(stderr).hexdigest()})
        (output / 'commands.json').write_bytes(evidence.canonical(records))
        require(status == expected_status, 'source-owned build command refused: ' + name)
        return stdout

    def source_observe(command, fixture):
        if owned['profile'] == 'standards':
            embedded = output / 'context/source'
            program = ('from pathlib import Path\nimport sys\nsys.path.insert(0,' + repr(str(root / 'shared/bijux-checks'))
                       + ')\nfrom consumer import cli\nraise SystemExit(cli.main('
                       + repr(['--root', str(fixture), command]) + ',embedded_source=Path(' + repr(str(embedded)) + ')))\n')
            argv = [owned['source_version'][0], '-I', '-B', '-c', program]
            expected_status = 1 if command == 'check' else 0
        else:
            argv = [*owned['source_version'][:-1], command, '--profile', str(fixture / 'profile.json')]
            expected_status = 0
            if command == 'compare':
                snapshot = evidence.decode((fixture / 'snapshot.json').read_bytes())
                argv += ['--snapshot', str(fixture / 'snapshot.json'), '--revision', snapshot['observed_revision'], '--at', snapshot['observed_at']]
                expected_status = 2
        number = sum(row['name'].startswith('source-observe-') for row in records)
        body = run('source-observe-' + str(number) + '-' + command, argv, expected_status=expected_status)
        return evidence.decode(body), expected_status

    try:
        docker_version = run('docker-version', [executable, '--version']).decode().strip()
        buildx_version = run('buildx-version', [executable, 'buildx', 'version']).decode().strip()
        require(0 < len(docker_version) <= 512 and 0 < len(buildx_version) <= 512,
                'installed Docker/Buildx version identity is unavailable')
        source_version = evidence.decode(run('source-version', owned['source_version']))
        qualification.source_identity(source_version, request['repository'], request['version'])
        (output / 'source_version.json').write_bytes(evidence.canonical(source_version))
        factory = owned['context']
        context = output / 'context';context_archive = output / 'context.tar'
        context_argv = [*factory['command'], factory['revision_argument'], request['source_revision'], factory['output_argument'],
                        str(context if factory['kind'] == 'directory' else context_archive)]
        if owned['profile'] == 'standards':
            context_argv += ['--fetch-runtime', '--apk-cache', str(output / 'runtime/apks')]
        run('source-context', context_argv)
        if factory['kind'] == 'tar':
            layout.extract(context_archive, context, layout_only=False)
        else:
            layout.archive(context, context_archive)
        oci.ordinary(context / 'Dockerfile')
        metadata_path = output / 'build-metadata.json';image_archive = output / 'image.tar'
        with builder.Owned(executable, run, output) as owned_builder:
            build_arguments = [executable, 'buildx', 'build', '--builder', owned_builder.name,
                               '--platform', platform, '--provenance=false', '--sbom=false',
                               '--network=none', '--metadata-file', str(metadata_path),
                               '--output', 'type=oci,dest=' + str(image_archive), str(context)]
            require(admit_source(root, request) == before, 'accepted source changed before image construction')
            build_attempted = True
            (output / 'build-intent.json').write_bytes(evidence.canonical({'schema_version': 1, 'state': 'attempted',
                'source_revision': request['source_revision'], 'platform': platform, 'argv': build_arguments,
                'retry_allowed': False}))
            run('build-image', build_arguments, timeout=BUILD_TIMEOUT)
        metadata_body, _ = captured(metadata_path);metadata = evidence.decode(metadata_body)
        image_digest = metadata.get('containerimage.digest');contracts.digest(image_digest)
        image_layout = layout.extract(image_archive, output / 'layout')
        graph = oci.inspect_layout(image_layout, expected_repository=request['repository'], expected_source=request['source_revision'],
            expected_version=request['version'], expected_platforms=[platform], expected_index=image_digest)
        (output / 'graph.json').write_bytes(evidence.canonical(graph))
        # Independent Buildx metadata and complete graph admission precede any load/execution.
        execution_images = local_image.load(image_layout, graph, [platform], output / 'docker-image.tar',
                                             engine=executable, run=run)
        licences = {}
        for path in owned['license_paths']:
            body, _ = captured(root / Path(path).name)
            licences[path] = hashlib.sha256(body).hexdigest()
        operation = 'qualification'
        qualified = qualification.qualify_layout(image_layout, expected_repository=request['repository'],
            expected_source=request['source_revision'], expected_version=request['version'], expected_platforms=[platform],
            expected_index=image_digest, source_version=source_version, license_hashes=licences,
            output=output / 'qualification', engine=executable, run_owned=run_owned, source_observe=source_observe,
            execution_images=execution_images)
        require(qualified.get('status') == 'qualified' and qualified.get('source_plan_parity_verified') is True,
                'exact platform candidate did not qualify against independent source')
        operation = 'payload'
        observed = payload.observe(image_digest, platform, repository=request['repository'], source_revision=request['source_revision'],
                                   version=request['version'], engine=executable, run_owned=run_owned,
                                   execution_image=execution_images[platform])
        (output / 'payload.json').write_bytes(evidence.canonical(observed))
        (output / 'sbom.json').write_bytes(evidence.canonical(observed['sbom']))
        require(admit_source(root, request) == before, 'accepted source checkout changed during the build')
        paths = {'context': context_archive,
                 'graph': output / 'graph.json', 'qualification': output / 'qualification/qualification.json',
                 'source_version': output / 'source_version.json', 'payload': output / 'payload.json', 'sbom': output / 'sbom.json'}
        descriptors = {}
        for name, path in paths.items():
            info = oci.ordinary(path)
            with path.open('rb') as stream:
                digest = hashlib.file_digest(stream, 'sha256').hexdigest()
            descriptors[name] = {'path': path.relative_to(output).as_posix(), 'sha256': digest, 'size': info.st_size}
        result = {'schema_version': 1, 'status': 'qualified', 'repository': request['repository'],
                  'source_revision': request['source_revision'], 'version': request['version'], 'platform': platform,
                  'image_digest': image_digest, 'platform_manifest': graph['platforms'][platform]['manifest_digest'],
                  'context_sha256': descriptors['context']['sha256'], 'layout': 'layout', 'files': descriptors, 'commands': records,
                  'tools': {'docker': docker_version, 'buildx': buildx_version, 'builder': dict(owned_builder.record)}, 'source_identity': before,
                  'build_invocations': 1, 'executed_subject_digest': image_digest, 'native_execution_claim': False,
                  'execution_image_id': execution_images[platform],
                  'final_multi_platform_index_executed': False, 'registry_publication': False, 'retry_allowed': False}
        (output / 'result.json').write_bytes(evidence.canonical(result))
        return result
    except BaseException as error:
        (output / 'failure.json').write_bytes(evidence.canonical({'schema_version': 1, 'status': 'not-qualified',
            'operation': operation, 'error_kind': type(error).__name__, 'build_attempted': build_attempted,
            'commands': records, 'retry_allowed': False,
            'daemon_build_disposition': 'unconfirmed after command failure; preserve this output for independent diagnosis'}))
        raise
