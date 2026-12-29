"""Bind digest-only namespace completion without claiming release or visibility.

These pure validators do not authenticate provider data or release a package lease.
The caller independently verifies the claim, successful native job and retained
receipt, then observes the public digest and authenticated version slot again.
"""
from __future__ import annotations

import re

from . import contracts, evidence, promotion

RECEIPT_FIELDS = {'schema_version', 'kind', 'status', 'request', 'request_sha256',
                  'candidate_sha256', 'claim_sha256', 'publisher', 'image_digest',
                  'registry_after', 'version_tag_written', 'release_mapping_written',
                  'public_visibility_verified', 'settings_url'}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def normalized_request(request):
    return promotion.normalized_request(request, operations=('bootstrap',))


def settings_url(request):
    contracts.profile(request['repository'])
    return 'https://github.com/users/bijux/packages/container/' + request['repository'].split('/')[1] + '/settings'


def verify_receipt(value, *, request, expected_publisher, claim_sha256, registry):
    """Data binding only; native/provider authentication belongs to the caller."""
    normalized_request(request)
    require(isinstance(value, dict) and set(value) == RECEIPT_FIELDS
            and type(value['schema_version']) is int and value['schema_version'] == 1
            and value['kind'] == 'foundation-image-bootstrap'
            and value['status'] == 'awaiting-public-visibility',
            'bootstrap receipt has no confirmed digest-only completion')
    require(evidence.equal(value['request'], request)
            and value['request_sha256'] == contracts.request_sha256(request)
            and value['candidate_sha256'] == request['candidate_evidence_sha256']
            and value['image_digest'] == request['image_digest'],
            'bootstrap receipt differs from its exact admitted request')
    require(isinstance(claim_sha256, str) and re.fullmatch(r'[a-f0-9]{64}', claim_sha256)
            and value['claim_sha256'] == claim_sha256,
            'bootstrap receipt differs from its authenticated controller claim')
    require(isinstance(expected_publisher, dict)
            and evidence.equal(expected_publisher, promotion.publisher(
                request, expected_publisher.get('run_id'), expected_publisher.get('attempt')))
            and evidence.equal(value['publisher'], expected_publisher),
            'bootstrap receipt differs from its actual native publisher')
    fresh = promotion.registry_fact(registry, request)
    require(fresh['state'] == 'absent' and evidence.equal(value['registry_after'], fresh),
            'bootstrap completion requires fresh authenticated version-tag absence')
    require(value['version_tag_written'] is False and value['release_mapping_written'] is False
            and value['public_visibility_verified'] is False
            and value['settings_url'] == settings_url(request),
            'bootstrap must not claim version publication, mapping or public visibility')
    return promotion.clone(value)


def verify_public_digest(value, request):
    """Require a complete result from the source-owned credential-free reader."""
    promotion.normalized_request(request, operations=('bootstrap', 'promote'))
    require(isinstance(value, dict) and type(value.get('schema_version')) is int
            and value['schema_version'] == 1 and value.get('status') == 'verified'
            and value.get('authenticated') is False and value.get('complete') is True
            and value.get('image_digest') == request['image_digest']
            and value.get('producer_approval') is False and value.get('execution_performed') is False,
            'exact admitted digest is not completely readable without credentials')
    graph = value.get('graph')
    require(isinstance(graph, dict) and graph.get('status') == 'verified'
            and graph.get('repository') == request['repository']
            and graph.get('source_revision') == request['source_revision']
            and graph.get('version') == request['version']
            and graph.get('image_digest') == request['image_digest']
            and isinstance(graph.get('platforms'), dict)
            and set(graph['platforms']) == set(request['platform_manifests'])
            and all(isinstance(row, dict) for row in graph['platforms'].values())
            and evidence.equal({name: row.get('manifest_digest') for name, row in graph['platforms'].items()
                               }, request['platform_manifests']),
            'anonymous digest read differs from the complete tested executable graph')
    return promotion.clone(value)
