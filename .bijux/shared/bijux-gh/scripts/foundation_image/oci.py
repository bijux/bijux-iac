"""Verify a bounded executable OCI layout against independently supplied source intent.

The publisher loads the adjacent reviewed bijux-checks package before this module.
Layer bytes are authenticated without extracting or executing their contents. Licence
labels and expected paths are reported separately from physical payload qualification.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import stat

from consumer import ConsumerError
from consumer.declaration import unique_object
from consumer.runtime import contracts

MAX_BLOBS = 4096
MAX_BLOB = 256 * 1024 * 1024
MAX_TOTAL = 512 * 1024 * 1024
MAX_JSON = 1024 * 1024
INDEX_TYPES = {'application/vnd.oci.image.index.v1+json',
               'application/vnd.docker.distribution.manifest.list.v2+json'}
MANIFEST_TYPES = {'application/vnd.oci.image.manifest.v1+json',
                  'application/vnd.docker.distribution.manifest.v2+json'}
CONFIG_TYPES = {'application/vnd.oci.image.config.v1+json',
                'application/vnd.docker.container.image.v1+json'}
PROFILES = {
    'bijux/bijux-std': {
        'profile': 'standards',
        'entrypoint': ['python', '-I', '/opt/bijux-std/entrypoint.py'],
        'licence_paths': ['/usr/share/licenses/bijux-std/LICENSE', '/usr/share/licenses/bijux-std/NOTICE'],
    },
    'bijux/bijux-iac': {
        'profile': 'governance-read-only',
        'entrypoint': ['python', '-I', '-m', 'scripts.consumer'],
        'licence_paths': ['/usr/share/licenses/bijux-iac/LICENSE'],
    },
}
PUBLIC_ENVIRONMENT = {'PATH', 'LANG', 'LC_ALL', 'GPG_KEY', 'PYTHON_VERSION', 'PYTHON_SHA256',
                      'PYTHONDONTWRITEBYTECODE', 'PYTHONUNBUFFERED', 'HOME'}


def require(condition, message):
    if not condition:
        raise ConsumerError(message)


def ordinary(path: Path, *, directory=False):
    try:
        info = path.lstat()
    except OSError as error:
        raise ConsumerError('OCI layout path is unavailable') from error
    wanted = stat.S_ISDIR if directory else stat.S_ISREG
    require(wanted(info.st_mode) and (directory or info.st_nlink == 1),
            'OCI layout requires physical directories and single-link regular files')
    return info


def document(raw: bytes):
    require(len(raw) <= MAX_JSON, 'OCI JSON exceeds the bounded document size')
    try:
        value = json.loads(raw.decode('utf-8'), object_pairs_hook=unique_object,
                           parse_constant=lambda _: (_ for _ in ()).throw(ValueError('nonfinite JSON')))
    except (ValueError, UnicodeError, RecursionError) as error:
        raise ConsumerError('OCI layout contains invalid JSON') from error
    require(isinstance(value, dict), 'OCI layout JSON requires an object')
    return value


def oci_document(raw, digest):
    try:
        text = raw.decode('utf-8')
    except UnicodeError as error:
        raise ConsumerError('OCI graph document is not UTF-8') from error
    return contracts.oci_json(text, digest)


def identity(raw):
    return 'sha256:' + hashlib.sha256(raw).hexdigest()


def descriptor(value, *, media_types):
    require(isinstance(value, dict) and value.get('mediaType') in media_types,
            'OCI descriptor is not a supported executable-image object')
    contracts.digest(value.get('digest'))
    require(type(value.get('size')) is int and 0 < value['size'] <= MAX_BLOB,
            'OCI descriptor has an invalid bounded byte size')
    require(not any(key in value for key in ('urls', 'data', 'artifactType')),
            'OCI descriptors cannot redirect, embed alternate bytes or declare archive artifacts')
    return value


def configuration(value, *, repository, source, version, platform, profile, layer_count):
    require(value.get('os') == 'linux' and value.get('architecture') == platform.split('/')[1],
            'OCI configuration substitutes the requested platform')
    rootfs = value.get('rootfs')
    require(isinstance(rootfs, dict) and rootfs.get('type') == 'layers'
            and isinstance(rootfs.get('diff_ids'), list) and len(rootfs['diff_ids']) == layer_count,
            'OCI configuration has an incomplete filesystem layer binding')
    for digest in rootfs['diff_ids']:
        contracts.digest(digest)
    config = value.get('config')
    require(isinstance(config, dict), 'OCI executable configuration is unavailable')
    require(config.get('Entrypoint') == profile['entrypoint'] and config.get('Cmd') == ['version']
            and config.get('User') in ('65532', '65532:65532') and config.get('WorkingDir') == '/work',
            'OCI executable entrypoint, default command, working directory or non-root identity differs')
    require(not config.get('Volumes') and not config.get('ExposedPorts') and not config.get('OnBuild'),
            'foundation images cannot declare implicit volumes, ports or build hooks')
    labels = config.get('Labels')
    expected = {'org.opencontainers.image.source': 'https://github.com/' + repository,
                'org.opencontainers.image.revision': source,
                'org.opencontainers.image.version': version,
                'org.opencontainers.image.licenses': 'MIT', 'io.bijux.interface': '1'}
    require(isinstance(labels, dict) and all(labels.get(key) == body for key, body in expected.items()),
            'OCI source, revision, version, licence or interface labels differ from reviewed intent')
    environment = config.get('Env')
    require(isinstance(environment, list) and len(environment) <= 32,
            'OCI environment census is unavailable or oversized')
    seen = {}
    for item in environment:
        require(isinstance(item, str) and len(item) <= 8192 and '=' in item
                and all(ord(char) >= 32 and ord(char) != 127 for char in item),
                'OCI environment requires bounded ordinary name/value entries')
        name, body = item.split('=', 1)
        require(name in PUBLIC_ENVIRONMENT and name not in seen,
                'OCI environment has duplicate, credential-bearing or unsupported entries')
        seen[name] = body
    require(seen.get('PYTHONDONTWRITEBYTECODE') == '1' and seen.get('PYTHONUNBUFFERED') == '1',
            'foundation images require deterministic Python output and no bytecode writes')
    paths = seen.get('PATH', '').split(':')
    require(paths and all(path in {'/usr/local/bin', '/usr/local/sbin', '/usr/sbin', '/usr/bin', '/sbin', '/bin'}
                         for path in paths),
            'OCI executable search path contains relative or writable working paths')
    if 'GPG_KEY' in seen:
        require(re.fullmatch(r'(?:[A-Fa-f0-9]{40}|[A-Fa-f0-9]{64})', seen['GPG_KEY']) is not None,
                'public Python signing-key identifier is malformed')
    if 'PYTHON_SHA256' in seen:
        require(re.fullmatch(r'[a-f0-9]{64}', seen['PYTHON_SHA256']) is not None,
                'public Python source identity is malformed')
    return {'entrypoint': config['Entrypoint'], 'default_argv': ['version'],
            'version_argv': [*config['Entrypoint'], 'version'], 'user': config['User'],
            'working_directory': config['WorkingDir'], 'environment': seen,
            'source_labels': expected}


def inspect_layout(root, *, expected_repository, expected_source, expected_version,
                   expected_platforms, expected_index=None):
    """Admit only the two closed profiles; expectations never come from the layout."""
    require(isinstance(expected_repository, str) and expected_repository in PROFILES,
            'executable image capability is limited to its two owning repositories')
    contracts.revision(expected_source)
    require(isinstance(expected_version, str)
            and re.fullmatch(r'(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)', expected_version),
            'image version requires an exact stable semantic version')
    require(isinstance(expected_platforms, (tuple, list)) and 0 < len(expected_platforms) <= 2
            and all(isinstance(item, str) and item in contracts.PLATFORMS for item in expected_platforms)
            and len(set(expected_platforms)) == len(expected_platforms),
            'image intent requires an exact unique supported platform population')
    if expected_index is not None:
        contracts.digest(expected_index)
    profile = PROFILES[expected_repository]
    root = Path(root).absolute()
    for parent in reversed((root, *root.parents)):
        ordinary(parent, directory=True)
    files = {}
    directories = set()
    states = {}
    total = 0
    for path in root.rglob('*'):
        relative = path.relative_to(root).as_posix()
        if path.is_dir() and not path.is_symlink():
            require(relative in ('blobs', 'blobs/sha256'), 'OCI layout has an unexpected directory')
            ordinary(path, directory=True)
            directories.add(relative)
            continue
        info = ordinary(path)
        require(relative in ('oci-layout', 'index.json') or re.fullmatch(r'blobs/sha256/[a-f0-9]{64}', relative),
                'OCI layout has an unexpected or unsafe member path')
        require(info.st_size <= (MAX_JSON if relative in ('oci-layout', 'index.json') else MAX_BLOB),
                'OCI layout member exceeds its byte bound')
        total += info.st_size
        require(total <= MAX_TOTAL and len(files) < MAX_BLOBS + 2,
                'OCI layout exceeds its complete byte or member census')
        hasher = hashlib.sha256()
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), 'rb') as stream:
            opened = os.fstat(stream.fileno())
            require((opened.st_dev, opened.st_ino, opened.st_size) == (info.st_dev, info.st_ino, info.st_size),
                    'OCI layout path changed before its captured read')
            while chunk := stream.read(1024 * 1024):
                hasher.update(chunk)
            closed = os.fstat(stream.fileno())
            require((opened.st_size, opened.st_mtime_ns, opened.st_ctime_ns)
                    == (closed.st_size, closed.st_mtime_ns, closed.st_ctime_ns),
                    'OCI layout file changed during its captured read')
        after = ordinary(path)
        require((info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
                == (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns),
                'OCI layout member changed during byte verification')
        digest = 'sha256:' + hasher.hexdigest()
        if relative.startswith('blobs/'):
            require(relative.rsplit('/', 1)[1] == hasher.hexdigest(), 'OCI blob filename differs from captured bytes')
        files[relative] = {'sha256': digest, 'size': info.st_size}
        states[relative] = (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns)
    require('oci-layout' in files and 'index.json' in files, 'OCI layout marker or root index is missing')
    def captured(relative):
        ordinary(root / relative)
        with os.fdopen(os.open(root / relative, os.O_RDONLY | os.O_NOFOLLOW), 'rb') as stream:
            raw = stream.read(MAX_JSON + 1)
        require(len(raw) <= MAX_JSON and identity(raw) == files[relative]['sha256'],
                'OCI JSON changed after its captured byte census')
        return raw

    require(document(captured('oci-layout')) == {'imageLayoutVersion': '1.0.0'},
            'unsupported OCI layout marker')
    consumed = set()

    def blob(row, types, *, json_body=False):
        row = descriptor(row, media_types=types)
        relative = 'blobs/sha256/' + row['digest'].split(':')[1]
        require(relative in files and files[relative]['size'] == row['size'],
                'OCI graph references missing or size-mismatched bytes')
        consumed.add(relative)
        if not json_body:
            return None
        require(row['size'] <= MAX_JSON, 'OCI graph JSON exceeds its document bound')
        raw = captured(relative)
        require(identity(raw) == row['digest'], 'OCI graph JSON changed after its complete byte census')
        return raw

    top = captured('index.json')
    top_digest = identity(top)
    index = oci_document(top, top_digest)
    require(index.get('mediaType') in INDEX_TYPES and not index.get('artifactType') and not index.get('subject'),
            'OCI root is not an executable image index')
    members = index.get('manifests')
    require(isinstance(members, list) and 0 < len(members) <= 2
            and all(isinstance(member, dict) for member in members), 'OCI root platform population is invalid')
    parent_raw = top
    image_digest = top_digest
    if len(members) == 1 and isinstance(members[0], dict) and members[0].get('mediaType') in INDEX_TYPES:
        parent_raw = blob(members[0], INDEX_TYPES, json_body=True)
        image_digest = members[0]['digest']
        index = oci_document(parent_raw, image_digest)
        require(not index.get('artifactType') and not index.get('subject'), 'OCI executable index contains archive-artifact metadata')
        members = index.get('manifests')
        require(isinstance(members, list) and 0 < len(members) <= 2, 'OCI image index platform population is invalid')
    elif len(members) == 1 and members[0].get('mediaType') in MANIFEST_TYPES:
        # A single-platform layout may wrap a direct manifest, without a published parent index.
        if expected_index != top_digest:
            parent_raw = None
            image_digest = members[0].get('digest')
    require(expected_index is None or image_digest == expected_index,
            'OCI selected index or direct manifest differs from independently expected digest')
    require(len(members) == len(expected_platforms), 'OCI image has omitted or additional platforms')
    platforms = {}
    for member in members:
        descriptor(member, media_types=MANIFEST_TYPES)
        raw = blob(member, MANIFEST_TYPES, json_body=True)
        manifest = oci_document(raw, member['digest'])
        require(manifest.get('mediaType') == member['mediaType'] and not manifest.get('artifactType')
                and not manifest.get('subject'), 'OCI member is an archive or mismatched executable manifest')
        raw_config = blob(manifest.get('config'), CONFIG_TYPES, json_body=True)
        config = document(raw_config)
        claimed = member.get('platform')
        if claimed is None and parent_raw is None:
            claimed = {'os': config.get('os'), 'architecture': config.get('architecture')}
        require(isinstance(claimed, dict) and set(claimed) <= {'os', 'architecture', 'variant'},
                'OCI platform descriptor is missing or unsupported')
        platform = str(claimed.get('os')) + '/' + str(claimed.get('architecture'))
        require(platform in expected_platforms and platform not in platforms
                and claimed.get('variant') in (None, 'v8')
                and (claimed.get('variant') != 'v8' or platform == 'linux/arm64'),
                'OCI image has duplicate, substituted or unsupported platforms')
        binding = {'reference': {'image': 'ghcr.io/' + expected_repository + '@' + image_digest, 'platform': platform},
                   'manifest_digest': member['digest'], 'configuration_digest': manifest['config']['digest'],
                   'oci_manifest': raw.decode(), 'oci_index': parent_raw.decode() if parent_raw is not None else None}
        contracts.oci_binding(binding)
        for layer in manifest['layers']:
            blob(layer, {layer['mediaType']})
        executable = configuration(config, repository=expected_repository, source=expected_source,
                                   version=expected_version, platform=platform, profile=profile,
                                   layer_count=len(manifest['layers']))
        platforms[platform] = {'manifest_digest': member['digest'], 'manifest_size': len(raw),
                               'manifest_json': raw.decode(), 'configuration_digest': manifest['config']['digest'],
                               'configuration_size': len(raw_config), 'configuration_json': raw_config.decode(),
                               'layers': manifest['layers'], **executable}
    require(consumed == {name for name in files if name.startswith('blobs/')},
            'OCI layout contains unreferenced blobs outside the complete executable graph')
    require(set(states) | directories == {str(path.relative_to(root)) for path in root.rglob('*')},
            'OCI layout membership changed during graph verification')
    for relative in directories:
        ordinary(root / relative, directory=True)
    for relative, before in states.items():
        after = ordinary(root / relative)
        require(before == (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns),
                'OCI layout member changed before verification completed')
    return {'schema_version': 1, 'status': 'verified', 'repository': expected_repository,
            'package_repository': 'ghcr.io/' + expected_repository, 'source_revision': expected_source,
            'version': expected_version, 'image_digest': image_digest,
            'index_json': parent_raw.decode() if parent_raw is not None else None,
            'index_size': len(parent_raw) if parent_raw is not None else None,
            'layout_index_digest': top_digest, 'platforms': platforms,
            'blob_count': len(consumed), 'total_layout_bytes': total, 'members': files,
            'licence': {'label': 'MIT', 'expected_paths': profile['licence_paths'],
                        'physical_payload_verified': False},
            'layer_verification': 'stored bytes authenticated; no filesystem extraction or diff-id expansion',
            'execution_performed': False, 'registry_verified': False}
