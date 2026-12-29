"""Run the authenticated image graph with no network or writable consumer inputs.

Source-version JSON and project licence hashes come from the caller's independently
verified source. This module proves runtime/version consistency, not registry origin,
operator admission, source acquisition, third-party compliance or source-plan parity.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import platform
import re
import stat
import time

from consumer import ConsumerError
from consumer.declaration import unique_object
from . import oci

MAX_RESULT = 8 * 1024 * 1024
HOST_COMMANDS = {'version', 'declare', 'discover', 'resolve', 'materialize', 'check', 'plan', 'update', 'recover'}
IMAGE_COMMANDS = {'bijux/bijux-std': {'version', 'discover', 'check', 'plan', 'update'},
                  'bijux/bijux-iac': {'version', 'validate', 'compare'}}


def require(condition, message):
    if not condition:
        raise ConsumerError(message)


def canonical(value):
    try:
        return (json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False) + '\n').encode()
    except (TypeError, ValueError, UnicodeError, RecursionError) as error:
        raise ConsumerError('qualification requires ordinary finite JSON evidence') from error


def decode(raw):
    require(isinstance(raw, bytes) and len(raw) <= MAX_RESULT, 'runtime result exceeds its bounded JSON interface')
    try:
        value = json.loads(raw.decode('utf-8'), object_pairs_hook=unique_object,
                           parse_constant=lambda _: (_ for _ in ()).throw(ValueError('nonfinite JSON')))
    except (ValueError, UnicodeError, RecursionError) as error:
        raise ConsumerError('runtime returned invalid qualification JSON') from error
    require(isinstance(value, dict), 'runtime qualification requires a JSON object')
    return value


def physical(path):
    path = Path(path).absolute()
    require(path == path.resolve(), 'qualification paths cannot contain symbolic or lexical aliases')
    for parent in (path, *path.parents):
        try:
            info = parent.lstat()
        except OSError as error:
            raise ConsumerError('qualification parent directory is unavailable') from error
        require(stat.S_ISDIR(info.st_mode), 'qualification parents must be physical directories')
    return path


def snapshot(root):
    result = {}
    for path in sorted(root.rglob('*')):
        info = path.lstat()
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, 'qualification fixture contains an unexpected member')
        result[path.relative_to(root).as_posix()] = {'sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
                                                   'mode': stat.S_IMODE(info.st_mode)}
    return result


def source_identity(value, repository, version):
    require(isinstance(value, dict) and value.get('version') == version,
            'independent source-version evidence is missing or has a different version')
    require(value.get('digest_kind') == ('consumer-implementation' if repository == 'bijux/bijux-std' else 'consumer-source')
            and isinstance(value.get('content_sha256'), str)
            and re.fullmatch(r'[a-f0-9]{64}', value['content_sha256']),
            'independent source implementation digest is unavailable')
    interface = value.get('interface')
    require(isinstance(interface, dict) and type(interface.get('schema_version')) is int
            and interface['schema_version'] == 1, 'independent source executable interface is unsupported')
    commands = interface.get('commands')
    require(isinstance(commands, list) and all(isinstance(command, str) for command in commands)
            and len(set(commands)) == len(commands), 'independent source commands are invalid or duplicate')
    supported = IMAGE_COMMANDS[repository]
    require(set(commands) == supported or (repository == 'bijux/bijux-std' and set(commands) == HOST_COMMANDS),
            'independent source command population differs from its owning interface')
    require(len(canonical(value)) <= MAX_RESULT, 'independent source-version evidence is oversized')
    return value


def version_matches(actual, expected, repository):
    source_identity(actual, repository, expected['version'])
    require(set(actual['interface']['commands']) == IMAGE_COMMANDS[repository],
            'image advertises host mutation or unsupported runtime commands')
    normalized = json.loads(canonical(actual))
    normalized['interface']['commands'] = expected['interface']['commands']
    require(canonical(normalized) == canonical(expected),
            'image implementation, version or interface differs from independently verified source')


# Fixed code, fixed accepted profile paths, no shell or candidate-supplied expressions.
LICENCE_READER = '''import hashlib,json,os,pathlib,stat,sys
result={}
for value in sys.argv[1:]:
 path=pathlib.Path(value)
 for parent in path.parents:
  if not stat.S_ISDIR(parent.lstat().st_mode):raise ValueError("aliased licence parent")
 fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
 with os.fdopen(fd,"rb") as stream:
  info=os.fstat(stream.fileno())
  if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or not 0<info.st_size<=1048576:raise ValueError("invalid root licence")
  body=stream.read(1048577)
  if len(body)!=info.st_size:raise ValueError("changed root licence")
 result[value]=hashlib.sha256(body).hexdigest()
print(json.dumps(result,sort_keys=True))
'''


def qualify_layout(layout, *, expected_repository, expected_source, expected_version, expected_platforms, expected_index,
                   source_version, license_hashes, output, engine='docker', run_owned=None, source_observe=None,
                   execution_platforms=None, execution_images=None):
    """Require graph admission before loading an engine capability or executing bytes."""
    require(isinstance(expected_repository, str) and expected_repository in IMAGE_COMMANDS, 'qualification is limited to the two owning repositories')
    require(isinstance(expected_platforms, (list, tuple)) and expected_platforms
            and all(isinstance(item, str) for item in expected_platforms)
            and len(set(expected_platforms)) == len(expected_platforms),
            'qualification requires distinct expected graph platforms')
    selected = list(expected_platforms) if execution_platforms is None else execution_platforms
    require(isinstance(selected, (list, tuple)) and selected and all(isinstance(item, str) for item in selected)
            and len(set(selected)) == len(selected) and set(selected).issubset(set(expected_platforms)),
            'execution platforms must be a nonempty distinct subset of the verified graph')
    selected = list(selected)
    source_identity(source_version, expected_repository, expected_version)
    expected_licences = oci.PROFILES[expected_repository]['licence_paths']
    require(isinstance(license_hashes, dict) and set(license_hashes) == set(expected_licences)
            and all(isinstance(value, str) and re.fullmatch(r'[a-f0-9]{64}', value)
                    for value in license_hashes.values()),
            'qualification requires complete independent project licence hashes')
    require(isinstance(engine, str) and engine and all(ord(char) >= 32 for char in engine),
            'qualification container engine is unavailable')
    layout = physical(layout)
    output = Path(output).absolute()
    require(not output.exists() and not output.is_symlink(), 'qualification output must be a fresh owned directory')
    physical(output.parent)
    require(output == output.resolve() and output != layout and layout not in output.parents
            and output not in layout.parents, 'qualification output cannot overlap or alias its readonly layout')
    graph = oci.inspect_layout(layout, expected_repository=expected_repository,
                               expected_source=expected_source, expected_version=expected_version,
                               expected_platforms=expected_platforms, expected_index=expected_index)
    images = {name: graph['image_digest'] for name in selected}
    if execution_images is not None:
        require(isinstance(execution_images, dict) and set(execution_images) == set(selected)
                and all(isinstance(execution_images[name], str) and execution_images[name] in {graph['platforms'][name]['configuration_digest'],
                                                   graph['platforms'][name]['manifest_digest']} for name in selected),
                'local execution identities must equal independently admitted platform manifest or configuration digests')
        images = dict(execution_images)
    if run_owned is None:
        try:
            from consumer.runtime.engine import execute_owned
        except ImportError as error:
            raise ConsumerError('owned-container execution capability is unavailable; qualification remains held') from error
        run_owned = execute_owned
    require(callable(run_owned), 'qualification requires the bounded owned-container execution capability')
    require(source_observe is None or callable(source_observe), 'independent source observation callback is invalid')
    output.mkdir()
    inputs = output / 'input'
    inputs.mkdir()
    if expected_repository == 'bijux/bijux-std':
        declaration = {'schema': 3, 'selection': {'schema': 2,
                       'source': {'url': 'https://github.com/' + expected_repository + '.git', 'revision': expected_source},
                       'components': [{'id': 'make-rust', 'version': 1}]},
                       'runtimes': {'standards': {'schema_version': 1, 'profile': 'standards',
                       'image': graph['package_repository'] + '@' + graph['image_digest'],
                       'platform': expected_platforms[0], 'source_revision': expected_source, 'interface': 1}}}
        (inputs / 'bijux-std.json').write_bytes(canonical(declaration))
        (inputs / 'research.txt').write_text('independently authored manifest-less consumer input\n')
    else:
        profile = {'schema_version': 1, 'name': 'github-main',
                   'repository': {'id': 1, 'full_name': 'qualification/example', 'default_branch': 'main'},
                   'max_age_seconds': 3600, 'settings': {'visibility': 'public'},
                   'required_status_checks': ['qualification/read-only'], 'required_approving_review_count': 1}
        profile_bytes = canonical(profile)
        (inputs / 'profile.json').write_bytes(profile_bytes)
        snapshot_value = {'schema_version': 1, 'repository': profile['repository'],
                          'profile_sha256': hashlib.sha256(profile_bytes).hexdigest(),
                          'observed_revision': 'b' * 40, 'observed_at': '2026-01-01T00:00:00Z',
                          'complete': True, 'settings': {'visibility': 'public'}, 'ruleset': None}
        (inputs / 'snapshot.json').write_bytes(canonical(snapshot_value))
    observations = []
    source_observations = []
    image = graph['image_digest']
    operation = 'before execution'

    def run(name, platform_name, argv, *, expected_status, licence_reader=False):
        nonlocal operation
        operation = name
        before = snapshot(inputs)
        create = ['create', '--pull=never', '--platform', platform_name, '--network=none', '--read-only',
                  '--cap-drop=ALL', '--security-opt=no-new-privileges', '--pids-limit=64', '--memory=512m',
                  '--cpus=2', '--user=65532:65532', '--tmpfs', '/tmp:rw,noexec,nosuid,nodev,size=16m',
                  '--mount', 'type=bind,src=' + str(inputs) + ',dst=/input,readonly']
        require(not any(char in str(inputs) for char in ',\n\r\0'), 'qualification input mount has an unsafe delimiter')
        if licence_reader:
            create += ['--entrypoint', 'python']
        create += [images[platform_name], *argv]
        started = time.monotonic()
        result = run_owned(engine, create)
        require(isinstance(result, tuple) and len(result) == 2, 'owned-container capability returned an invalid result')
        raw, status = result
        require(isinstance(raw, bytes) and len(raw) <= MAX_RESULT and type(status) is int,
                'owned-container result is oversized or has an invalid exit status')
        (output / (name + '.stdout.json')).write_bytes(raw)
        observations.append({'name': name, 'platform': platform_name, 'create_argv': create,
                             'execution_image': images[platform_name],
                             'exit_status': status, 'seconds': time.monotonic() - started,
                             'stdout_sha256': hashlib.sha256(raw).hexdigest(), 'input_hashes': before})
        (output / 'observations.json').write_bytes(canonical(observations))
        require(snapshot(inputs) == before, 'readonly qualification inputs changed during image execution')
        require(status == expected_status, 'image qualification command returned an unexpected exit status')
        return decode(raw)

    def independent(name, command, expected_status):
        nonlocal operation
        if source_observe is None:
            return None
        operation = name + '-source'
        before = snapshot(inputs)
        started = time.monotonic()
        result = source_observe(command, inputs)
        require(isinstance(result, tuple) and len(result) == 2, 'source observation returned an invalid result')
        value, status = result
        require(type(status) is int and status == expected_status and isinstance(value, dict),
                'independent source observation returned an unexpected result or exit status')
        require(snapshot(inputs) == before, 'independent source observation mutated qualification inputs')
        body = canonical(value)
        require(len(body) <= MAX_RESULT, 'independent source observation is oversized')
        (output / (name + '-source.json')).write_bytes(body)
        source_observations.append({'name': name, 'command': command, 'exit_status': status,
                                    'seconds': time.monotonic() - started,
                                    'stdout_sha256': hashlib.sha256(body).hexdigest(), 'input_hashes': before})
        (output / 'source-observations.json').write_bytes(canonical(source_observations))
        return value

    def parity(actual, expected):
        if expected is not None:
            require(canonical(actual) == canonical(expected),
                    'image result differs from independent accepted-source observation')

    try:
        for platform_name in selected:
            prefix = platform_name.replace('/', '-')
            version = run(prefix + '-version', platform_name, ['version'], expected_status=0)
            version_matches(version, source_version, expected_repository)
            licences = run(prefix + '-licences', platform_name,
                           ['-I', '-c', LICENCE_READER, *sorted(expected_licences)],
                           expected_status=0, licence_reader=True)
            require(canonical(licences) == canonical(license_hashes),
                    'physical root project licence bytes differ from independently verified source')
            if expected_repository == 'bijux/bijux-std':
                # Each platform's declaration explicitly selects the platform being exercised.
                declaration['runtimes']['standards']['platform'] = platform_name
                (inputs / 'bijux-std.json').write_bytes(canonical(declaration))
                expected_plan = independent(prefix + '-plan', 'plan', 0)
                expected_check = independent(prefix + '-check', 'check', 1)
                plan = run(prefix + '-plan', platform_name, ['--root', '/input', 'plan'], expected_status=0)
                require(plan.get('schema') == 3 and plan.get('source') == declaration['selection']['source']
                        and plan.get('status') == 'drift' and plan.get('conflicts') == []
                        and isinstance(plan.get('changes'), list) and bool(plan['changes']),
                        'image did not plan the explicit manifest-less source-bound consumer fixture')
                check = run(prefix + '-check', platform_name, ['--root', '/input', 'check'], expected_status=1)
                require(canonical(check) == canonical(plan), 'image plan/check disagree on the same readonly consumer')
                parity(plan, expected_plan)
                parity(check, expected_check)
            else:
                expected_validation = independent(prefix + '-validate', 'validate', 0)
                expected_comparison = independent(prefix + '-compare', 'compare', 2)
                validated = run(prefix + '-validate', platform_name, ['validate', '--profile', '/input/profile.json'], expected_status=0)
                require(validated.get('status') == 'valid', 'image did not validate the explicit readonly profile')
                compared = run(prefix + '-compare', platform_name,
                               ['compare', '--profile', '/input/profile.json', '--snapshot', '/input/snapshot.json',
                                '--revision', 'b' * 40, '--at', '2026-01-01T00:00:00Z'], expected_status=2)
                require(compared.get('status') == 'drifted' and compared.get('unavailable') == []
                        and isinstance(compared.get('differences'), list) and bool(compared['differences']),
                        'image did not preserve authoritative absent-policy drift in readonly comparison')
                parity(validated, expected_validation)
                parity(compared, expected_comparison)
        report = {'schema_version': 1, 'status': 'qualified' if source_observe is not None and set(selected) == set(expected_platforms) else 'partial', 'repository': expected_repository,
                  'source_revision': expected_source, 'version': expected_version,
                  'image_digest': image, 'platforms': list(expected_platforms),
                  'executed_platforms': selected, 'all_platforms_executed': set(selected) == set(expected_platforms),
                  'execution_images': images,
                  'oci_graph_sha256': hashlib.sha256(canonical(graph)).hexdigest(),
                  'source_version_sha256': hashlib.sha256(canonical(source_version)).hexdigest(),
                  'project_license_hashes': license_hashes, 'observations': observations,
                  'source_observations': source_observations,
                  'host_machine': platform.machine(), 'native_execution_claim': False,
                  'source_plan_parity_verified': source_observe is not None, 'registry_verified': False,
                  'operator_admission': False, 'third_party_licence_compliance_verified': False}
        (output / 'qualification.json').write_bytes(canonical(report))
        return report
    except BaseException as error:
        (output / 'failure.json').write_bytes(canonical({'schema_version': 1, 'status': 'not-qualified',
                      'operation': operation, 'error_kind': type(error).__name__,
                      'completed_observations': observations, 'source_observations': source_observations,
                      'unconfirmed_container_ids': re.findall(r'preserve this identity: ([a-f0-9]{64})', str(error)),
                      'unconfirmed_container_names': re.findall(r'preserve this name: ([a-z0-9-]{1,128})', str(error)),
                      'retry_authorized': False}))
        raise
