"""Candidate evidence binds retained bytes to independently admitted producer facts.

These validators neither authenticate a provider response nor authorize publication.
The caller supplies its verified producer, request and exact retained artifact bytes.
"""
from __future__ import annotations

import hashlib
import json
import re

from consumer.declaration import unique_object
from consumer.runtime.contracts import digest, revision
from . import contracts

KIND = 'foundation-executable-image'
PREDICATE = 'https://bijux.github.io/attestations/foundation-image/v1'
ARTIFACTS = {'context': 'application/x-tar', 'graph': 'application/json',
             'qualification': 'application/json', 'source_version': 'application/json',
             'sbom': 'application/json', 'provenance': 'application/json'}
SUBJECT_FIELDS = ('profile', 'repository', 'repository_id', 'owner_id', 'source_revision',
                  'version', 'release_tag', 'destination')
PRODUCER_FIELDS = {'kind', 'repository', 'repository_id', 'owner_id', 'source_revision',
                   'workflow', 'revision', 'run_id', 'attempt', 'app_id', 'event', 'ref'}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def canonical(value):
    try:
        return (json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False) + '\n').encode()
    except (TypeError, ValueError, UnicodeError, RecursionError) as error:
        raise ValueError('image evidence requires finite ordinary JSON values') from error


def equal(left, right):
    return canonical(left) == canonical(right)


def decode(body):
    require(isinstance(body, bytes) and 0 < len(body) <= contracts.MAX_EVIDENCE_BYTES,
            'image evidence requires bounded retained JSON bytes')
    try:
        value = json.loads(body.decode('utf-8'), object_pairs_hook=unique_object,
                           parse_constant=lambda _: (_ for _ in ()).throw(ValueError('nonfinite JSON')))
    except (ValueError, UnicodeError, RecursionError) as error:
        raise ValueError('invalid retained image evidence JSON') from error
    require(isinstance(value, dict), 'image evidence requires an object')
    return value


def sha256(body):
    require(isinstance(body, bytes), 'image evidence hashes require exact retained bytes')
    return hashlib.sha256(body).hexdigest()


def producer(value, request):
    require(isinstance(value, dict) and set(value) == PRODUCER_FIELDS,
            'candidate producer has omitted or unexpected identity fields')
    owned = contracts.profile(request['repository'], request['repository_id'], request['owner_id'])
    revision(request['source_revision'])
    require(contracts.semantic_version(request['release_tag']) == request['version'], 'candidate version/tag differ')
    expected = {'kind': 'github-actions', 'repository': owned['repository'],
                'repository_id': owned['repository_id'], 'owner_id': owned['owner_id'],
                'source_revision': request['source_revision'], 'revision': request['source_revision'],
                'workflow': owned['workflow'], 'app_id': 15368,
                'event': 'workflow_dispatch', 'ref': 'refs/heads/main'}
    require(all(equal(value[key], body) for key, body in expected.items()),
            'candidate producer differs from its independently selected owning source/workflow')
    require(all(type(value[key]) is int and value[key] > 0 for key in ('run_id', 'attempt')),
            'candidate producer requires real positive native run and attempt identities')
    if request['operation'] in {'bootstrap', 'promote'}:
        require(value['run_id'] == request['candidate_run'] and value['attempt'] == request['candidate_attempt'],
                'candidate producer differs from the exact requested native attempt')
    return value


def descriptor(path, body, media_type):
    contracts.relative_file(path)
    require(isinstance(body, bytes) and 0 < len(body) <= contracts.MAX_LAYOUT_BYTES,
            'candidate artifact bytes are unavailable or oversized')
    return {'path': path, 'sha256': sha256(body), 'size': len(body), 'media_type': media_type}


def candidate(value, *, request, expected_producer, files):
    """Validate against authenticated facts, never against a candidate's own claims."""
    require(isinstance(value, dict) and set(value) == {
        'schema_version', 'kind', 'subject', 'producer', 'image_digest', 'platform_manifests', 'artifacts'},
        'candidate evidence has omitted or unexpected fields')
    require(type(value['schema_version']) is int and value['schema_version'] == 1 and value['kind'] == KIND,
            'unsupported candidate evidence schema or artifact domain')
    require(equal(value['subject'], {key: request[key] for key in SUBJECT_FIELDS}),
            'candidate subject differs from the admitted executable-image request')
    producer(expected_producer, request)
    require(equal(value['producer'], expected_producer), 'candidate producer differs from independently verified provider evidence')
    image = digest(value['image_digest'])
    platforms = value['platform_manifests']
    owned = contracts.profile(request['repository'])
    require(isinstance(platforms, dict) and set(platforms) == set(owned['platforms']),
            'candidate requires the whole supported platform population')
    for body in platforms.values():
        digest(body)
    require(len(set(platforms.values())) == len(platforms), 'candidate platforms cannot borrow one platform manifest')
    if request['operation'] in {'bootstrap', 'promote'}:
        require(image == request['image_digest'] and equal(platforms, request['platform_manifests']),
                'candidate image/platform graph differs from the requested tested bytes')
        require(sha256(canonical(value)) == request['candidate_evidence_sha256'],
                'candidate semantic JSON identity differs from the admitted request')
    require(isinstance(files, dict) and set(files) == set(ARTIFACTS)
            and isinstance(value['artifacts'], dict) and set(value['artifacts']) == set(ARTIFACTS),
            'candidate artifact population is incomplete or unexpected')
    paths = set()
    decoded = {}
    for name, media in ARTIFACTS.items():
        row = value['artifacts'][name]
        require(isinstance(row, dict) and set(row) == {'path', 'sha256', 'size', 'media_type'},
                'candidate artifact descriptor is incomplete')
        expected = descriptor(row['path'], files[name], media)
        require(equal(row, expected) and row['path'] not in paths,
                'candidate artifact bytes/type/path differ or are reused')
        paths.add(row['path'])
        if name != 'context':
            decoded[name] = decode(files[name])
    graph = decoded['graph']
    require(graph.get('status') == 'verified' and graph.get('repository') == request['repository']
            and graph.get('source_revision') == request['source_revision'] and graph.get('version') == request['version']
            and graph.get('image_digest') == image and isinstance(graph.get('platforms'), dict)
            and all(isinstance(row, dict) for row in graph['platforms'].values()),
            'candidate OCI graph does not bind its executable source/version')
    require(equal({key: row.get('manifest_digest') for key, row in graph['platforms'].items()}, platforms),
            'candidate platform manifests differ from the complete verified graph')
    qualification = decoded['qualification']
    require(qualification.get('status') == 'qualified' and qualification.get('source_plan_parity_verified') is True
            and qualification.get('image_digest') == image and qualification.get('repository') == request['repository']
            and qualification.get('source_revision') == request['source_revision']
            and qualification.get('version') == request['version']
            and isinstance(qualification.get('platforms'), list)
            and all(isinstance(key, str) for key in qualification['platforms'])
            and len(qualification['platforms']) == len(platforms)
            and set(qualification['platforms']) == set(platforms)
            and qualification.get('oci_graph_sha256') == sha256(canonical(graph)),
            'candidate lacks whole-platform exact-digest executable/source-parity qualification')
    source = decoded['source_version']
    require(source.get('version') == request['version']
            and qualification.get('source_version_sha256') == sha256(canonical(source)),
            'candidate tool version differs from independently qualified source bytes')
    sbom = decoded['sbom']
    require((sbom.get('bomFormat') == 'CycloneDX' and isinstance(sbom.get('components'), list))
            or (sbom.get('spdxVersion') == 'SPDX-2.3' and isinstance(sbom.get('packages'), list)),
            'candidate lacks a retained supported SBOM document')
    provenance = decoded['provenance']
    require(provenance.get('_type') == 'https://in-toto.io/Statement/v1'
            and provenance.get('predicateType') == PREDICATE
            and equal(provenance.get('subject'), [{'name': request['destination'], 'digest': {'sha256': image.split(':')[1]}}])
            and equal(provenance.get('predicate'), {'subject': value['subject'], 'producer': expected_producer,
                                                   'context_sha256': value['artifacts']['context']['sha256']}),
            'candidate provenance differs from the exact builder/source/context/image subject')
    return value


def create(*, request, expected_producer, graph, qualification, source_version, context, sbom):
    """Assemble a candidate; authenticated signing and promotion remain separate."""
    producer(expected_producer, request)
    subject = {key: request[key] for key in SUBJECT_FIELDS}
    image = graph['image_digest']
    provenance = {'_type': 'https://in-toto.io/Statement/v1', 'predicateType': PREDICATE,
                  'subject': [{'name': request['destination'], 'digest': {'sha256': image.split(':')[1]}}],
                  'predicate': {'subject': subject, 'producer': expected_producer, 'context_sha256': sha256(context)}}
    files = {'context': context, 'graph': canonical(graph), 'qualification': canonical(qualification),
             'source_version': canonical(source_version), 'sbom': canonical(sbom), 'provenance': canonical(provenance)}
    value = {'schema_version': 1, 'kind': KIND, 'subject': subject, 'producer': expected_producer,
             'image_digest': image,
             'platform_manifests': {key: row['manifest_digest'] for key, row in graph['platforms'].items()},
             'artifacts': {key: descriptor(key + ('.tar' if key == 'context' else '.json'), body, ARTIFACTS[key])
                           for key, body in files.items()}}
    return candidate(value, request=request, expected_producer=expected_producer, files=files), files
