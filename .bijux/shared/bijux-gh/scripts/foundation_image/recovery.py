"""Classify the exact unaddressable OCI transport without granting recovery authority.

The IaC caller authenticates the prior native execution, signed claim, candidate
and Git source independently. This pure observation cannot release its package
lease, authorize another dispatch or reinterpret an arbitrary provider failure.
"""
from __future__ import annotations

from pathlib import Path

from . import contracts, evidence, oci
from .layout import extract as extract_layout

SOURCE_REVISION = '4a5a3f1c644ca0618b9922e37c2636d769e1749f'
SOURCE_FILES = {
    'shared/bijux-gh/scripts/foundation_image/registry.py': 'fc715d5e592d17975dc678bdfff6e2cb108cfa679f605b24c485c87ba42d1422',
    'shared/bijux-gh/scripts/foundation_image/release.py': '2c9885db7acc52db412cea2c19b029f21abfa8c34204a5662b5f32921ab0d35b',
    'shared/bijux-gh/scripts/archive_release/oras.lock.json': 'e18d195f9d305fb0338bab0eb604853b30a58a88b7373777328917e95d154fe9',
    'shared/bijux-gh/scripts/archive_release/tool.py': '6f78fc8d87bdd0905a6ba4b7f94ea7363f8a09063869589bb686e0c0cc132a7a',
    '.github/workflows/release-foundation-image.yml': '7e86c5957177e17ba68c54175da3d30db1129b5b26d3111026a6520ad9425e03',
}
NATIVE_FIELDS = {'repository', 'repository_id', 'owner_id', 'workflow', 'source_revision',
                 'run_id', 'attempt', 'status', 'conclusion', 'promote_job_id', 'promote_check_id'}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def pre_copy_refusal(request, *, claim, native, layout_root, source_files):
    """Report only the known exact-source source-resolution impossibility."""
    identity = contracts.request_identity(request); request_sha = contracts.request_sha256(request)
    owned = contracts.profile(request['repository'])
    require(request['repository'] == 'bijux/bijux-std' and request['operation'] == 'promote'
            and request['source_revision'] == SOURCE_REVISION,
            'pre-copy classification is limited to its exact affected accepted source')
    require(isinstance(source_files, dict) and set(source_files) == set(SOURCE_FILES)
            and all(isinstance(body, bytes) and 0 < len(body) <= contracts.MAX_EVIDENCE_BYTES
                    and evidence.sha256(body) == SOURCE_FILES[name] for name, body in source_files.items()),
            'pre-copy classification requires every exact independently captured source and tool contract')
    require(isinstance(native, dict) and set(native) == NATIVE_FIELDS
            and native['repository'] == request['repository'] and native['repository_id'] == request['repository_id']
            and type(native['repository_id']) is int and native['owner_id'] == request['owner_id']
            and type(native['owner_id']) is int and native['workflow'] == owned['workflow']
            and native['source_revision'] == SOURCE_REVISION
            and all(type(native[key]) is int and native[key] > 0
                    for key in ('run_id', 'attempt', 'promote_job_id', 'promote_check_id'))
            and native['status'] == 'completed' and native['conclusion'] == 'failure',
            'exact prior failed native publisher observation is required')
    require(isinstance(claim, dict) and claim.get('kind') == 'foundation-image-publication-claim'
            and type(claim.get('schema_version')) is int and claim['schema_version'] == 1
            and evidence.equal(claim.get('request'), identity) and claim.get('request_sha256') == request_sha,
            'pre-copy classification requires the exact independently authenticated claim request')
    publisher = claim.get('publisher')
    publisher_fields = {'repository', 'repository_id', 'owner_id', 'workflow', 'source_revision', 'run_id', 'attempt'}
    require(isinstance(publisher, dict) and set(publisher) == publisher_fields
            and evidence.equal(publisher, {key: native[key] for key in publisher_fields}),
            'prior failed publisher differs from the authenticated claim target')
    graph = oci.inspect_layout(layout_root, expected_repository=request['repository'],
        expected_source=SOURCE_REVISION, expected_version=request['version'],
        expected_platforms=owned['platforms'], expected_index=request['image_digest'])
    require(graph['layout_index_digest'] == request['image_digest'] and isinstance(graph['index_json'], str)
            and 'blobs/sha256/' + request['image_digest'].split(':')[1] not in graph['members']
            and not (Path(layout_root) / 'blobs/sha256' / request['image_digest'].split(':')[1]).exists()
            and evidence.equal({name: row['manifest_digest'] for name, row in graph['platforms'].items()},
                               request['platform_manifests']),
            'prior source must have the exact canonical parent that the fixed ORAS resolver cannot address')
    return {'schema_version': 1, 'status': 'pre-copy-refusal', 'reason': 'unaddressable-parent-index',
        'request_sha256': request_sha, 'claim_sha256': evidence.sha256(evidence.canonical(claim).rstrip(b'\n')),
        'publisher': dict(publisher), 'source_revision': SOURCE_REVISION, 'source_files': dict(SOURCE_FILES),
        'image_digest': request['image_digest'], 'graph_sha256': evidence.sha256(evidence.canonical(graph)),
        'protected_copy_reachable': False, 'provider_authenticated': False,
        'lease_release_authorized': False, 'retry_authorized': False}
