"""Qualify the exact retained promotion before a separate mapping-only repair."""
from __future__ import annotations

from scripts.publication.credentials import require
from scripts.publication.images import claims, publisher
from scripts.publication.images.request import canonical

ORIGINAL_CONTROLLER = '7c8463d4e47eb9a1b8b1691ae53841fcf9b3264a'
ORIGINAL_CLAIM = '8633ed24ade747dc7194c9d5cd1ea9c6db61d2c2876882d1213caf4d42419986'
ORIGINAL_MAPPING = 'dab3bda24eac86f6aeda9e56cfe3b056fb00ae15da6b8dfc0a4195cdaf93262d'
ORIGINAL_PROMOTION_RECEIPT = '1323ced45a8a601d15058126f7648ece96d10ae98fb028bcce1122d0f570c448'
ORIGINAL_IMAGE_SOURCE = '18213ee31fded2d67b63036736b4fd30694bf708'
ORIGINAL_IMAGE_DIGEST = 'sha256:01bb0ddba92e996b6a1c8bf384ba1c6d3f77ce6f78bfceb45e969c911f2a2245'
ORIGINAL_PUBLISHER = {'repository': 'bijux/bijux-std', 'repository_id': 1212849789,
    'owner_id': 222414480, 'workflow': '.github/workflows/release-foundation-image.yml',
    'source_revision': ORIGINAL_IMAGE_SOURCE, 'run_id': 52502302334, 'attempt': 1}


def report(value, subject, request_sha256):
    """Compare an owning live repair observation with its independently fixed scope."""
    expected = {'schema_version': 1, 'status': 'verified', 'request_sha256': request_sha256,
        'original_publisher': ORIGINAL_PUBLISHER, 'original_claim_sha256': ORIGINAL_CLAIM,
        'original_promotion_receipt_sha256': ORIGINAL_PROMOTION_RECEIPT,
        'mapping_sha256': ORIGINAL_MAPPING, 'image_source_revision': ORIGINAL_IMAGE_SOURCE,
        'signer_source_revision': subject['signer_revision'], 'image_digest': ORIGINAL_IMAGE_DIGEST}
    require(subject.get('operation') == 'repair-mapping'
            and subject.get('source_revision') == ORIGINAL_IMAGE_SOURCE
            and subject.get('image_digest') == ORIGINAL_IMAGE_DIGEST
            and isinstance(value, dict) and canonical(value) == canonical(expected),
            'Live mapping repair proof differs from the recorded image, promotion or exact mapping')
    return expected


def prior_publisher(frame, *, claim, subject, contract):
    """Native facts supplement maintained claim proof; they grant no writer."""
    require(isinstance(claim, dict) and claims.digest(claim) == ORIGINAL_CLAIM
            and claim.get('controller', {}).get('source_revision') == ORIGINAL_CONTROLLER
            and canonical(claim.get('request', {}).get('subject')) == canonical(subject),
            'Mapping repair requires the independently recorded original promotion claim')
    expected = claim['publisher']
    native = publisher.terminal(frame, subject, contract=contract, expected=expected,
                                conclusion='failure', mapping_failure=True)
    origin = next(row for row in frame['jobs']['jobs'] if row['name'] == publisher.JOBS[-1])
    promoted = next(row for row in frame['jobs']['jobs'] if row['name'] == publisher.JOBS[-2])
    require(publisher.timestamp(promoted.get('completed_at')) <= publisher.timestamp(origin.get('started_at')),
            'Mapping origin cannot precede the original successful promotion')
    steps = origin.get('steps')
    require(isinstance(steps, list) and 0 < len(steps) <= 100
            and all(isinstance(row, dict) and isinstance(row.get('name'), str) for row in steps)
            and len({row['name'] for row in steps}) == len(steps),
            'Complete distinct original release-origin step census required')
    named = {row['name']: row for row in steps}
    outcomes = {
        'Authorize current admitted image promotion': 'success',
        'Independently pull the public digest and compare with source': 'success',
        'Attest immutable release mapping': 'success',
        'Retain maintained release signature': 'success',
        'Publish immutable version mapping without replacement': 'failure',
    }
    require(all(name in named and named[name].get('status') == 'completed'
                and named[name].get('conclusion') == outcome for name, outcome in outcomes.items()),
            'Original promotion did not reach its exact qualified mapping-publication failure')
    return {'status': 'observed', 'kind': 'retained-mapping-publication-failure',
        'publisher': expected.copy(), 'promotion_job_id': native['promote_job_id'],
        'promotion_check_id': native['promote_check_id'], 'mapping_job_id': origin['id'],
        'mapping_check_id': int(origin['check_run_url'].rsplit('/', 1)[-1]),
        'claim_sha256': ORIGINAL_CLAIM, 'request_sha256': claim['request_sha256'],
        'mapping_sha256': ORIGINAL_MAPPING, 'original_signer_conclusion': 'failure',
        'writer_grants': False, 'registry_copy_authorized': False, 'asset_write_authorized': False}
