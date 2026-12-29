"""Keep one promoted image independent of its replacement mapping signer.

These exact recorded identities are source policy, not proof or permission.
The live IaC reader still authenticates the original claim/native execution and
current registry. A new successful native signer authenticates the same mapping.
"""
from __future__ import annotations

import copy

from . import contracts, evidence

IMAGE_SOURCE = '18213ee31fded2d67b63036736b4fd30694bf708'
IMAGE_DIGEST = 'sha256:01bb0ddba92e996b6a1c8bf384ba1c6d3f77ce6f78bfceb45e969c911f2a2245'
CANDIDATE_SHA256 = '6e073f8df4027b6655930fc31f0677d37930da15f101200ad5606d3ad3b21cc1'
MAPPING_SHA256 = 'dab3bda24eac86f6aeda9e56cfe3b056fb00ae15da6b8dfc0a4195cdaf93262d'
CLAIM_SHA256 = '8633ed24ade747dc7194c9d5cd1ea9c6db61d2c2876882d1213caf4d42419986'
PROMOTION_SHA256 = '1323ced45a8a601d15058126f7648ece96d10ae98fb028bcce1122d0f570c448'
RELEASE_ID = 502236232
PLATFORM_MANIFESTS = {
    'linux/amd64': 'sha256:2ea846425116ef654426ae57f125887fb84c320a4af1553b794d116fad5f42f1',
    'linux/arm64': 'sha256:000bdb94131d913024526a0c4dffa5b41d82e939bfaabab02587411365966a53',
}


def recorded(request):
    """Return only the independently recorded repair subject; authenticate nothing."""
    expected = {'operation': 'repair-mapping', 'repository': 'bijux/bijux-std',
        'repository_id': 1212849789, 'owner_id': 222414480, 'profile': 'standards',
        'source_revision': IMAGE_SOURCE, 'release_tag': 'v0.1.0', 'version': '0.1.0',
        'destination': 'ghcr.io/bijux/bijux-std', 'candidate_run': 52480822619,
        'candidate_attempt': 1, 'image_digest': IMAGE_DIGEST,
        'candidate_evidence_sha256': CANDIDATE_SHA256, 'platform_manifests': PLATFORM_MANIFESTS}
    contracts.require(isinstance(request, dict) and all(evidence.equal(request.get(key), value)
                      for key, value in expected.items()),
                      'mapping repair is limited to its exact independently recorded promoted image')
    contracts.revision(request.get('signer_revision'))
    original = {**copy.deepcopy(request), 'operation': 'promote'}
    original.pop('signer_revision')
    publisher = {'repository': 'bijux/bijux-std', 'repository_id': 1212849789,
        'owner_id': 222414480, 'workflow': '.github/workflows/release-foundation-image.yml',
        'source_revision': IMAGE_SOURCE, 'run_id': 52502302334, 'attempt': 1}
    return {'original_request': original, 'original_publisher': publisher,
        'original_claim_sha256': CLAIM_SHA256, 'original_promotion_receipt_sha256': PROMOTION_SHA256,
        'mapping_sha256': MAPPING_SHA256, 'release_id': RELEASE_ID,
        'image_source_revision': IMAGE_SOURCE, 'signer_source_revision': request['signer_revision'],
        'image_digest': IMAGE_DIGEST, 'provider_authenticated': False, 'writer_grants': False}


def signer_source(request):
    return request['signer_revision'] if request.get('operation') == 'repair-mapping' else request['source_revision']


def code_request(request):
    value = copy.deepcopy(request)
    value['source_revision'] = signer_source(request)
    value.pop('signer_revision', None)
    return value


def signer(request, run, attempt):
    recorded(request)
    value = {**evidence.producer({
        'kind': 'github-actions', 'repository': request['repository'],
        'repository_id': request['repository_id'], 'owner_id': request['owner_id'],
        'workflow': contracts.profile(request['repository'])['workflow'],
        'source_revision': request['signer_revision'], 'revision': request['signer_revision'],
        'run_id': run, 'attempt': attempt, 'app_id': 15368,
        'event': 'workflow_dispatch', 'ref': 'refs/heads/main'},
        {**code_request(request), 'operation': 'candidate'})}
    return value


def verify_report(value, request):
    """Check a live reader's request-bound data, never authorize from saved JSON."""
    known = recorded(request)
    expected = {name: known[name] for name in ('original_publisher', 'original_claim_sha256',
        'original_promotion_receipt_sha256', 'mapping_sha256', 'image_source_revision',
        'signer_source_revision', 'image_digest')}
    expected.update(schema_version=1, status='verified', request_sha256=contracts.request_sha256(request))
    contracts.require(evidence.equal(value, expected), 'live mapping repair proof differs from its exact request and original promotion')
    return copy.deepcopy(expected)
