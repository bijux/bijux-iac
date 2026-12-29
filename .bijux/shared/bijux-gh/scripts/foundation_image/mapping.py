"""Immutable version mappings, verified before any consumer image can execute."""
from __future__ import annotations

import os
from pathlib import Path
import stat

from consumer.runtime import contracts as runtime
from . import contracts, evidence, mapping_recovery

KIND = 'foundation-executable-release'
PUBLISHER_FIELDS = evidence.PRODUCER_FIELDS - {'run_id', 'attempt'}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def ordinary(path):
    path = Path(path).absolute()
    require(all(not member.is_symlink() for member in (path, *path.parents)), 'release mapping cannot use path aliases')
    row = path.stat()
    require(stat.S_ISREG(row.st_mode) and row.st_nlink == 1 and 0 < row.st_size <= contracts.MAX_EVIDENCE_BYTES,
            'release mapping requires bounded ordinary retained bytes')
    return path


def read(path):
    path = ordinary(path)
    before = path.stat()
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), 'rb') as stream:
        opened = os.fstat(stream.fileno());body = stream.read(contracts.MAX_EVIDENCE_BYTES + 1);closed = os.fstat(stream.fileno())
    after = path.stat()
    def state(row):
        return row.st_dev, row.st_ino, row.st_size, row.st_mtime_ns, row.st_ctime_ns, row.st_nlink
    require(len(body) == before.st_size and state(before) == state(opened) == state(closed) == state(after),
            'release mapping changed during its bounded ordinary read')
    return body


def publisher(value, subject):
    request = {'operation': 'candidate', **subject}
    return evidence.producer(value, request)


def release_tag(version):
    contracts.semantic_version('v' + version)
    return 'foundation-image-v' + version


def asset_names(version, *, run, attempt):
    contracts.semantic_version('v' + version)
    require(type(run) is int and run>0 and type(attempt) is int and attempt>0, 'mapping signature assets require an actual native attempt')
    return {'mapping': 'foundation-image-' + version + '.json',
            'bundle': 'foundation-image-' + version + '.' + str(run) + '-' + str(attempt) + '.sigstore.json'}


def create(candidate, graph, *, publisher_identity, registry):
    """Called after authenticated exact-digest copy/readback, never by a candidate."""
    subject = candidate['subject']
    owned = contracts.profile(subject['repository'], subject['repository_id'], subject['owner_id'])
    publisher(publisher_identity, subject)
    require(isinstance(registry, dict) and registry.get('state') == 'present' and registry.get('authenticated') is True and registry.get('complete') is True
            and registry.get('digest') == candidate['image_digest']
            and registry.get('target') == subject['destination'] + ':' + subject['release_tag']
            and registry.get('media_type') in {'application/vnd.oci.image.index.v1+json',
                                             'application/vnd.oci.image.manifest.v1+json'},
            'release mapping requires fresh authenticated executable registry readback')
    require(graph.get('image_digest') == candidate['image_digest']
            and graph.get('repository') == subject['repository']
            and graph.get('source_revision') == subject['source_revision']
            and graph.get('version') == subject['version'], 'release graph differs from its qualified candidate')
    producer = {key: value for key, value in candidate['producer'].items() if key not in {'event', 'ref'}}
    releases = []
    for platform_name in owned['platforms']:
        row = graph['platforms'][platform_name]
        require(candidate['platform_manifests'].get(platform_name) == row['manifest_digest'],
                'release platform differs from the qualified candidate')
        releases.append({'reference': {'schema_version': 1, 'profile': owned['profile'],
                'image': owned['destination'] + '@' + candidate['image_digest'], 'platform': platform_name,
                'source_revision': subject['source_revision'], 'interface': owned['interface']},
            'version': subject['version'], 'state': 'released', 'source_repository': owned['repository'],
            'source_repository_id': owned['repository_id'], 'producer': producer,
            'manifest_digest': row['manifest_digest'], 'configuration_digest': row['configuration_digest'],
            'oci_index': graph['index_json'], 'oci_manifest': row['manifest_json'],
            'evidence': {name: 'sha256:' + candidate['artifacts'][name]['sha256']
                         for name in ('provenance', 'sbom', 'qualification')}})
    catalogue = runtime.catalogue({'schema_version': 1, 'releases': releases})
    return {'schema_version': 1, 'kind': KIND, 'subject': subject,
            'image_digest': candidate['image_digest'], 'candidate_evidence_sha256': evidence.sha256(evidence.canonical(candidate)),
            'candidate_producer': candidate['producer'],
            'publisher': {key:publisher_identity[key] for key in PUBLISHER_FIELDS},
            'catalogue': catalogue}


def verify(subject_path, bundle_path, *, expected_reference, expected_version,
           expected_publisher, verify_origin, expected_repair_signer=None):
    """Return a catalogue only after the caller's maintained live origin verifier.

    verify_origin(subject_path, bundle_path, expected) is a trusted source-owned
    adapter to bijux_ci.provenance.attestation.verify with independent native and
    source closure readers. Saved JSON or a candidate-provided callback is not a
    verification capability. The caller owns bounded parser, CLI and trust roots.
    """
    reference = runtime.reference(expected_reference)
    owned = contracts.profile(runtime.PROFILES[reference['profile']]['repository'])
    contracts.semantic_version('v' + expected_version)
    path = ordinary(subject_path);bundle = ordinary(bundle_path)
    raw = read(path);read(bundle)
    require(len(raw) <= contracts.MAX_EVIDENCE_BYTES, 'release mapping changed beyond its read bound')
    value = evidence.decode(raw)
    require(isinstance(value, dict) and set(value) == {'schema_version', 'kind', 'subject', 'image_digest',
            'candidate_evidence_sha256', 'candidate_producer', 'publisher', 'catalogue'}
            and type(value['schema_version']) is int and value['schema_version'] == 1 and value['kind'] == KIND,
            'release mapping is not a supported executable version mapping')
    expected_subject = {'profile': reference['profile'], 'repository': owned['repository'],
            'repository_id': owned['repository_id'], 'owner_id': owned['owner_id'],
            'source_revision': reference['source_revision'], 'version': expected_version,
            'release_tag': 'v' + expected_version, 'destination': owned['destination']}
    require(evidence.equal(value['subject'], expected_subject)
            and value['image_digest'] == reference['image'].split('@')[1],
            'release mapping differs from the independently selected source/version/platform/digest')
    publisher(expected_publisher, expected_subject)
    require(evidence.equal(value['publisher'], {key:expected_publisher[key] for key in PUBLISHER_FIELDS}),
            'release publisher differs from its independently selected owning source/workflow')
    publisher(value['candidate_producer'], expected_subject)
    require(isinstance(value['candidate_evidence_sha256'], str) and len(value['candidate_evidence_sha256']) == 64
            and all(c in '0123456789abcdef' for c in value['candidate_evidence_sha256']),
            'release candidate evidence identity is missing')
    catalogue = runtime.catalogue(value['catalogue'])
    require(len(catalogue['releases']) == len(owned['platforms']), 'release mapping omits supported platforms')
    seen = set()
    for row in catalogue['releases']:
        ref = row['reference'];seen.add(ref['platform'])
        require(row['state'] == 'released' and row['version'] == expected_version
                and ref['profile'] == reference['profile'] and ref['image'] == reference['image']
                and ref['source_revision'] == reference['source_revision']
                and evidence.equal(row['producer'], {k: v for k, v in value['candidate_producer'].items() if k not in {'event', 'ref'}}),
                'release catalogue contains a conflicting source, producer or version')
    require(seen == set(owned['platforms']), 'release mapping has duplicate or omitted platform identities')
    require(callable(verify_origin), 'release requires the maintained independently supplied origin verifier')
    origin_publisher = expected_publisher
    origin_revision = reference['source_revision']
    if expected_repair_signer is not None:
        require(reference['source_revision'] == mapping_recovery.IMAGE_SOURCE
                and evidence.sha256(raw) == mapping_recovery.MAPPING_SHA256
                and expected_publisher['run_id'] == 52502302334 and expected_publisher['attempt'] == 1,
                'repair signature is limited to the exact recorded immutable mapping and original promoter')
        require(isinstance(expected_repair_signer, dict)
                and expected_repair_signer.get('source_revision') != reference['source_revision'],
                'mapping repair requires its independently expected current code signer')
        origin_revision = expected_repair_signer.get('source_revision')
        contracts.revision(origin_revision)
        publisher(expected_repair_signer, {**expected_subject, 'source_revision': origin_revision})
        origin_publisher = expected_repair_signer
    expected = {'repository': owned['repository'], 'repository_id': owned['repository_id'], 'owner_id': owned['owner_id'],
                'source_revision': origin_revision, 'producer': origin_publisher,
                'subject_sha256': evidence.sha256(raw)}
    origin = verify_origin(path, bundle, expected)
    require(isinstance(origin, dict) and origin.get('status') == 'verified'
            and type(origin.get('repository_id')) is int and origin['repository_id'] == owned['repository_id']
            and type(origin.get('owner_id')) is int and origin['owner_id'] == owned['owner_id']
            and origin.get('subject_sha256') == expected['subject_sha256']
            and origin.get('context_source', {}).get('revision') == origin_revision
            and origin.get('root_source', {}).get('revision') == origin_revision
            and origin.get('root_source', {}).get('path') == owned['workflow']
            and origin.get('signer', {}).get('repository') == owned['repository']
            and origin.get('signer', {}).get('revision') == origin_revision
            and origin.get('signer', {}).get('path') == owned['workflow']
            and origin.get('execution', {}).get('run_id') == origin_publisher['run_id']
            and origin.get('execution', {}).get('attempt') == origin_publisher['attempt']
            and origin.get('execution', {}).get('event') == 'workflow_dispatch'
            and isinstance(origin.get('closure'), dict) and origin['closure'].get('status') == 'verified',
            'maintained release origin does not bind the complete expected publisher/source closure')
    require(read(path) == raw, 'release mapping changed during maintained verification')
    return {'schema_version': 1, 'status': 'verified', 'catalogue': catalogue, 'origin': origin,
            'mapping_sha256': expected['subject_sha256'], 'execution_authorized': False}
