"""Closed image identities and source-owned producer bindings, before execution."""
from __future__ import annotations

import re
import hashlib
import json

from .. import ConsumerError

PLATFORMS = ('linux/amd64', 'linux/arm64')
PROFILES = {
    'standards': {'image': 'ghcr.io/bijux/bijux-std', 'repository': 'bijux/bijux-std',
                  'repository_id': 1212849789,
                  'commands': ('version', 'discover', 'check', 'plan', 'update')},
    'governance-read-only': {'image': 'ghcr.io/bijux/bijux-iac', 'repository': 'bijux/bijux-iac',
                             'repository_id': 1223469411,
                             'commands': ('version', 'validate', 'compare')},
}
PRODUCER = '.github/workflows/release-foundation-image.yml'
OWNER_ID = 222414480


def require(condition, message):
    if not condition:
        raise ConsumerError(message)


def digest(value):
    require(isinstance(value, str) and re.fullmatch(r'sha256:[a-f0-9]{64}', value),
            'image and evidence digests require full lowercase sha256 identity')
    return value


def revision(value):
    require(isinstance(value, str) and re.fullmatch(r'[a-f0-9]{40}', value),
            'runtime source and producer revisions require full lowercase commit SHAs')
    return value


def oci_json(body, expected):
    from ..declaration import unique_object
    require(isinstance(body, str), 'OCI identity requires retained raw JSON bytes')
    try:
        raw = body.encode()
    except UnicodeError as error:
        raise ConsumerError('OCI JSON identity is not UTF-8') from error
    require(len(raw) <= 1024 * 1024, 'OCI identity requires bounded retained raw JSON bytes')
    require('sha256:' + hashlib.sha256(raw).hexdigest() == expected,
            'OCI retained bytes differ from their immutable digest')
    try:
        value = json.loads(body, object_pairs_hook=unique_object,
                           parse_constant=lambda _: (_ for _ in ()).throw(ValueError('nonfinite JSON')))
    except (ValueError, UnicodeError, RecursionError) as error:
        raise ConsumerError('invalid retained OCI JSON identity') from error
    require(isinstance(value, dict) and type(value.get('schemaVersion')) is int and value['schemaVersion'] == 2,
            'unsupported OCI document schema')
    return value


def oci_binding(value):
    """Bind the exact index/platform/manifest/config graph before engine execution."""
    manifest = oci_json(value['oci_manifest'], value['manifest_digest'])
    require(manifest.get('mediaType') in ('application/vnd.oci.image.manifest.v1+json',
                                         'application/vnd.docker.distribution.manifest.v2+json'),
            'runtime leaf is not an executable image manifest')
    config = manifest.get('config')
    require(isinstance(config, dict) and config.get('digest') == value['configuration_digest']
            and config.get('mediaType') in ('application/vnd.oci.image.config.v1+json',
                                            'application/vnd.docker.container.image.v1+json')
            and type(config.get('size')) is int and config['size'] > 0,
            'OCI platform manifest does not bind the declared configuration')
    layers = manifest.get('layers')
    require(isinstance(layers, list) and 0 < len(layers) <= 64, 'OCI image has an unsupported layer population')
    for layer in layers:
        require(isinstance(layer, dict) and type(layer.get('size')) is int and layer['size'] > 0,
                'OCI image has an invalid layer descriptor')
        digest(layer.get('digest'))
        require(layer.get('mediaType') in ('application/vnd.oci.image.layer.v1.tar',
                                           'application/vnd.oci.image.layer.v1.tar+gzip',
                                           'application/vnd.oci.image.layer.v1.tar+zstd',
                                           'application/vnd.docker.image.rootfs.diff.tar.gzip'),
                'OCI image requires ordinary distributable filesystem layers')
    image_digest = value['reference']['image'].split('@', 1)[1]
    if value['oci_index'] is None:
        require(image_digest == value['manifest_digest'], 'direct image digest does not bind the declared platform leaf')
        return
    index = oci_json(value['oci_index'], image_digest)
    require(index.get('mediaType') in ('application/vnd.oci.image.index.v1+json',
                                      'application/vnd.docker.distribution.manifest.list.v2+json'),
            'runtime index media type is unsupported')
    members = index.get('manifests')
    require(isinstance(members, list) and 0 < len(members) <= 32, 'OCI index has an unsupported platform population')
    os_name, architecture = value['reference']['platform'].split('/')
    selected = [row for row in members if isinstance(row, dict) and isinstance(row.get('platform'), dict)
                and row['platform'].get('os') == os_name and row['platform'].get('architecture') == architecture]
    require(len(selected) == 1 and selected[0].get('digest') == value['manifest_digest']
            and selected[0].get('size') == len(value['oci_manifest'].encode())
            and selected[0].get('mediaType') == manifest['mediaType'],
            'OCI index has omitted, duplicate or mismatched platform/leaf identity')


def reference(value) -> dict:
    require(isinstance(value, dict) and set(value) == {
        'schema_version', 'profile', 'image', 'platform', 'source_revision', 'interface'},
        'runtime reference requires exactly schema_version, profile, image, platform, source_revision and interface')
    require(type(value['schema_version']) is int and value['schema_version'] == 1
            and type(value['interface']) is int and value['interface'] == 1,
            'unsupported runtime reference or executable interface schema')
    profile = value['profile']
    require(isinstance(profile, str) and profile in PROFILES, 'unsupported runtime profile')
    require(isinstance(value['platform'], str) and value['platform'] in PLATFORMS,
            'unsupported runtime platform; select an explicitly qualified Linux platform')
    prefix = PROFILES[profile]['image'] + '@'
    require(isinstance(value['image'], str) and value['image'].startswith(prefix),
            'runtime image repository differs from its fixed profile')
    digest(value['image'][len(prefix):])
    revision(value['source_revision'])
    return value


def release(value) -> dict:
    require(isinstance(value, dict) and set(value) == {
        'reference', 'version', 'state', 'source_repository', 'source_repository_id', 'producer',
        'manifest_digest', 'configuration_digest', 'oci_index', 'oci_manifest', 'evidence'},
        'runtime release metadata has omitted or unexpected fields')
    ref = reference(value['reference'])
    require(isinstance(value['version'], str)
            and re.fullmatch(r'(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)', value['version']),
            'runtime version requires an exact stable semantic version')
    require(value['state'] in ('released', 'local-candidate'), 'runtime release state is unsupported')
    expected = PROFILES[ref['profile']]
    require(value['source_repository'] == expected['repository'], 'runtime provenance source repository differs')
    require(type(value['source_repository_id']) is int
            and value['source_repository_id'] == expected['repository_id'], 'runtime numeric source repository differs')
    producer = value['producer']
    common = {'kind', 'repository', 'repository_id', 'owner_id', 'source_revision'}
    fields = ({'workflow', 'revision', 'run_id', 'attempt', 'app_id'} if value['state'] == 'released'
              else {'context_sha256', 'builder'})
    require(isinstance(producer, dict) and set(producer) == common | fields,
        'runtime producer metadata has omitted or unexpected fields')
    require(producer['repository'] == expected['repository']
            and type(producer['repository_id']) is int and producer['repository_id'] == expected['repository_id']
            and type(producer['owner_id']) is int and producer['owner_id'] == OWNER_ID,
            'runtime producer immutable repository or owner differs from its owning profile')
    require(producer['source_revision'] == ref['source_revision'], 'runtime attested source revision differs')
    if value['state'] == 'released':
        require(producer['kind'] == 'github-actions' and producer['workflow'] == PRODUCER
                and type(producer['app_id']) is int and producer['app_id'] == 15368,
                'runtime release producer workflow or App differs')
        revision(producer['revision'])
        require(all(type(producer[key]) is int and producer[key] > 0 for key in ('run_id', 'attempt')),
                'runtime producer needs actual positive run and attempt identities')
    else:
        require(producer['kind'] == 'local-source-build', 'local source qualification is not a hosted producer')
        digest(producer['context_sha256'])
        require(isinstance(producer['builder'], str) and 0 < len(producer['builder']) <= 200
                and all(32 <= ord(char) < 127 for char in producer['builder']), 'local image builder identity is unavailable')
    digest(value['manifest_digest']); digest(value['configuration_digest'])
    oci_binding(value)
    evidence = value['evidence']
    require(isinstance(evidence, dict) and set(evidence) == {'provenance', 'sbom', 'qualification'},
            'runtime release requires complete provenance, SBOM and qualification bindings')
    for body in evidence.values():
        digest(body)
    return value


def catalogue(value) -> dict:
    require(isinstance(value, dict) and set(value) == {'schema_version', 'releases'}
            and type(value['schema_version']) is int and value['schema_version'] == 1,
            'unsupported runtime release catalogue')
    rows = value['releases']
    require(isinstance(rows, list) and len(rows) <= 256, 'runtime release catalogue is oversized or invalid')
    keys = set()
    for row in rows:
        ref = release(row)['reference']
        key = (ref['profile'], ref['image'], ref['platform'])
        require(key not in keys, 'duplicate runtime image and platform release binding')
        keys.add(key)
    return value
