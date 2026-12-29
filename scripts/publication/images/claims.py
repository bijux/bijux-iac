"""Bind an attested controller claim to one exact native image publisher."""
from __future__ import annotations

import copy
import hashlib

from scripts.publication import requests
from scripts.publication.controller import Request
from scripts.publication.credentials import require
from scripts.publication.images.request import ImageRequest, canonical

KIND = 'foundation-image-publication-claim'
MAX_LIFETIME = 300
MAPPING_REPAIR_LIFETIME = 600
CONTROLLER = {'repository': 'bijux/bijux-iac', 'repository_id': 1223469411,
              'owner_id': 222414480, 'workflow': '.github/workflows/publication-control.yml'}
NATIVE_FIELDS = {'repository', 'repository_id', 'owner_id', 'workflow', 'source_revision',
                 'run_id', 'attempt', 'job_id'}
PUBLISHER_FIELDS = NATIVE_FIELDS - {'job_id'}
FIELDS = {'schema_version', 'kind', 'request', 'request_sha256', 'release_key', 'controller',
          'publisher', 'intent_sha256', 'issued_at', 'expires_at'}


def positive(value):
    return type(value) is int and value > 0


def revision(value):
    require(isinstance(value, str) and len(value) == 40 and all(char in '0123456789abcdef' for char in value),
            'Claim source requires its full immutable revision')


def controller(value):
    require(isinstance(value, dict) and set(value) == NATIVE_FIELDS
            and all(value.get(key) == body for key, body in CONTROLLER.items())
            and all(positive(value.get(key)) for key in ('repository_id', 'owner_id', 'run_id', 'attempt', 'job_id')),
            'Claim controller requires its exact independently observed native identity')
    revision(value['source_revision'])
    return copy.deepcopy(value)


def publisher(value, subject, contract):
    owned = contract.profile(subject['repository'], subject['repository_id'], subject['owner_id'])
    code = publisher_revision(subject)
    require(isinstance(value, dict) and set(value) == PUBLISHER_FIELDS
            and all(value.get(key) == subject[key] for key in ('repository', 'repository_id', 'owner_id'))
            and value.get('source_revision') == code
            and value.get('workflow') == owned['workflow']
            and all(positive(value.get(key)) for key in ('repository_id', 'owner_id', 'run_id', 'attempt')),
            'Claim publisher differs from the exact independently acknowledged target')
    revision(value['source_revision'])
    return copy.deepcopy(value)


def publisher_revision(subject):
    code = subject.get('signer_revision') if subject.get('operation') == 'repair-mapping' else subject.get('source_revision')
    revision(code)
    return code


def intent(image, contract):
    subject = image.subject(contract=contract)
    code = publisher_revision(subject)
    value = Request('dispatch', image.repository, contract.WORKFLOW, code,
                    subject['release_tag'], str(subject.get('candidate_run', '')))
    return requests.operation_identity(value, {'repository': image.repository,
        'commit': code, 'path': None})


def create(image, *, contract, controller_identity, publisher_identity, issued_at, expires_at):
    """Create data only after the caller has durably reserved and dispatched.

    This function neither authenticates native facts nor signs or grants a lease.
    The native controller owns those operations and the retained intent first.
    """
    require(isinstance(image, ImageRequest), 'Bound image request required for claim creation')
    subject = image.subject(contract=contract)
    require(subject['operation'] in {'bootstrap', 'promote', 'repair-mapping'}, 'Read-only candidates do not acquire publication claims')
    maximum = MAPPING_REPAIR_LIFETIME if subject['operation'] == 'repair-mapping' else MAX_LIFETIME
    require(positive(issued_at) and positive(expires_at) and 0 < expires_at - issued_at <= maximum,
            'Claim admission lifetime exceeds its operation-specific source-owned bound')
    identity = image.identity(contract=contract)
    return {'schema_version': 1, 'kind': KIND, 'request': identity['request'],
        'request_sha256': identity['sha256'], 'release_key': image.release_key(contract=contract),
        'controller': controller(controller_identity),
        'publisher': publisher(publisher_identity, subject, contract),
        'intent_sha256': intent(image, contract)['sha256'], 'issued_at': issued_at, 'expires_at': expires_at}


def validate(value, *, image, contract, expected_controller, expected_publisher, now,
             purpose='copy', verify_promotion=None, verify_pre_copy=None, verify_bootstrap=None,
             verify_mapping_repair=None):
    """Interpret authenticated claim bytes; this alone verifies no signature.

    Expiry ends copy admission. It never releases the package's durable exclusion
    or establishes that an earlier publisher performed no write.
    """
    require(isinstance(value, dict) and set(value) == FIELDS and type(value['schema_version']) is int
            and value['schema_version'] == 1 and value['kind'] == KIND,
            'Unsupported or incomplete image publication claim')
    expected = create(image, contract=contract, controller_identity=expected_controller,
        publisher_identity=expected_publisher, issued_at=value['issued_at'], expires_at=value['expires_at'])
    require(canonical(value) == canonical(expected),
            'Claim request, source, target, native invocation or intent differs from independent observations')
    subject = image.subject(contract=contract)
    require(purpose in {'copy', 'release-receipt', 'pre-copy-refusal', 'bootstrap-receipt', 'mapping-repair'}
            and positive(now) and value['issued_at'] <= now,
            'Image publication claim purpose or time is invalid; exclusion remains unresolved')
    require((purpose == 'mapping-repair') == (subject['operation'] == 'repair-mapping'),
            'Mapping-only repair cannot grant copy or ordinary publication authority')
    if purpose == 'mapping-repair':
        from scripts.publication.images import mapping_recovery
        require(now < value['expires_at'] and callable(verify_mapping_repair),
                'Mapping repair requires its unexpired claim and live original promotion proof')
        mapping_recovery.report(verify_mapping_repair(copy.deepcopy(expected)), subject, expected['request_sha256'])
        return copy.deepcopy(expected)
    if purpose == 'copy':
        require(now < value['expires_at'],
                'Image publication claim is expired; exclusion remains unresolved')
    elif purpose == 'release-receipt':
        # This capability belongs to the live provider adapter. A retained JSON
        # verdict cannot establish the current promotion effect or registry slot.
        require(callable(verify_promotion), 'Release receipt requires live verified promotion readback')
        observed = verify_promotion(copy.deepcopy(expected))
        require(isinstance(observed, dict) and set(observed) == {
            'status', 'request_sha256', 'claim_sha256', 'publisher', 'image_digest',
            'promotion_job_id', 'promotion_check_id', 'promotion_receipt_sha256'}
            and observed['status'] == 'verified'
            and observed['request_sha256'] == expected['request_sha256']
            and observed['claim_sha256'] == digest(expected)
            and canonical(observed['publisher']) == canonical(expected['publisher'])
            and observed['image_digest'] == image.subject(contract=contract)['image_digest']
            and positive(observed['promotion_job_id']) and positive(observed['promotion_check_id'])
            and isinstance(observed['promotion_receipt_sha256'], str)
            and len(observed['promotion_receipt_sha256']) == 64
            and all(char in '0123456789abcdef' for char in observed['promotion_receipt_sha256']),
            'Live promotion readback differs from the exact claim, native publisher or registry digest')
    elif purpose == 'bootstrap-receipt':
        require(image.subject(contract=contract)['operation'] == 'bootstrap'
                and callable(verify_bootstrap),
                'Bootstrap receipt requires live terminal and public digest verification')
        observed = verify_bootstrap(copy.deepcopy(expected))
        require(isinstance(observed, dict) and set(observed) == {
            'status', 'request_sha256', 'claim_sha256', 'publisher', 'image_digest',
            'bootstrap_job_id', 'bootstrap_check_id', 'bootstrap_receipt_sha256', 'public_graph_sha256'}
            and observed['status'] == 'verified'
            and observed['request_sha256'] == expected['request_sha256']
            and observed['claim_sha256'] == digest(expected)
            and canonical(observed['publisher']) == canonical(expected['publisher'])
            and observed['image_digest'] == image.subject(contract=contract)['image_digest']
            and positive(observed['bootstrap_job_id']) and positive(observed['bootstrap_check_id'])
            and all(isinstance(observed[key], str) and len(observed[key]) == 64
                    and all(char in '0123456789abcdef' for char in observed[key])
                    for key in ('bootstrap_receipt_sha256', 'public_graph_sha256')),
                'Live bootstrap completion differs from its claim, terminal native owner or public graph')
    else:
        # Historical origin verification does not renew the expired copy window.
        # Only the owning live recovery adapter can supply this narrow proof.
        require(callable(verify_pre_copy), 'Historical settlement requires live pre-copy refusal proof')
        observed = verify_pre_copy(copy.deepcopy(expected))
        require(isinstance(observed, dict) and observed.get('status') == 'pre-copy-refusal'
                and observed.get('request_sha256') == expected['request_sha256']
                and observed.get('claim_sha256') == digest(expected)
                and observed.get('publisher') == expected['publisher']
                and observed.get('protected_copy_reachable') is False
                and observed.get('provider_authenticated') is False
                and observed.get('lease_release_authorized') is False,
                'Historical technical proof differs from the original claim or asserts writer authority')
    return copy.deepcopy(expected)


def artifact_name(image, *, contract):
    return 'foundation-image-claim-' + image.identity(contract=contract)['sha256']


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()
