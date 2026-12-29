"""Qualify the exact retained promotion before a separate mapping-only repair."""
from __future__ import annotations

import copy
import hashlib

from scripts.publication import requests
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
ORIGINAL_RECEIPT = 'ba880a974faf18f1c4ba976f43bb1cfed05e57758e362e49fe159ac3e148e458'
SETTLED_CLAIMS = frozenset({
    'f783a4de42b68b9239225cfe96258eeebf0d0486502a7e857accf5911ae83a09',
    'f7f45f5b7192708508976c5e5761d14dfed13223fa31876ea846b11e881612b9'})


def report(value, subject, request_sha256):
    """Compare an owning live repair observation with its independently fixed scope."""
    expected = {'schema_version': 1, 'status': 'verified', 'request_sha256': request_sha256,
        'original_publisher': copy.deepcopy(ORIGINAL_PUBLISHER), 'original_claim_sha256': ORIGINAL_CLAIM,
        'original_promotion_receipt_sha256': ORIGINAL_PROMOTION_RECEIPT,
        'mapping_sha256': ORIGINAL_MAPPING, 'image_source_revision': ORIGINAL_IMAGE_SOURCE,
        'signer_source_revision': subject['signer_revision'], 'image_digest': ORIGINAL_IMAGE_DIGEST}
    require(subject.get('operation') == 'repair-mapping'
            and subject.get('source_revision') == ORIGINAL_IMAGE_SOURCE
            and subject.get('image_digest') == ORIGINAL_IMAGE_DIGEST
            and isinstance(value, dict) and canonical(value) == canonical(expected),
            'Live mapping repair proof differs from the recorded image, promotion or exact mapping')
    return expected


def custody(row, *, image, capability):
    """Pin the original completed controller receipt without discarding its ACK."""
    receipt = row['receipt']; subject = image.subject(contract=capability.contracts)
    known = capability.mapping_recovery.recorded(subject)
    claim = receipt.get('publication_claim')
    require(hashlib.sha256(canonical(receipt)).hexdigest() == ORIGINAL_RECEIPT
            and isinstance(claim, dict) and claims.digest(claim) == ORIGINAL_CLAIM
            and receipt.get('publication_claim_sha256') == ORIGINAL_CLAIM
            and canonical(claim.get('request', {}).get('subject')) == canonical(known['original_request'])
            and canonical(claim.get('publisher')) == canonical(ORIGINAL_PUBLISHER)
            and claim.get('controller', {}).get('source_revision') == ORIGINAL_CONTROLLER
            and claim['controller'].get('run_id') == 52501570109 and claim['controller'].get('attempt') == 1
            and receipt.get('status') == 'claim-issued' and receipt.get('operation') == 'dispatch'
            and receipt.get('remote_writes') is True and receipt.get('remote_write_attempted') is True
            and receipt.get('package_exclusion') == 'retained'
            and receipt.get('dispatch') == {'workflow_run_id': ORIGINAL_PUBLISHER['run_id']}
            and {value.get('claim_sha256') for value in receipt.get('settled_publishers', [])} == SETTLED_CLAIMS,
            'Mapping repair requires its exact original promoted-image controller custody')
    return copy.deepcopy(claim)


def available(image, census, *, capability, verify):
    """Keep a recorded publication's exclusion while dispatching only asset repair.

    The successful original controller already settled the two exact earlier
    publishers. Its fixed receipt and maintained claim proof preserve those
    decisions; this does not reinterpret a present version as an absent tag.
    Every later possible writer remains a hold unless it is this exact repair.
    """
    from scripts.publication.images.request import ImageRequest
    contract = capability.contracts; subject = image.subject(contract=contract)
    capability.mapping_recovery.recorded(subject)
    require(callable(verify), 'Mapping repair requires live original promotion verification')
    members = requests.refusal_members(census); originals = []; acknowledged = set(); seen = {}
    identity = image.identity(contract=contract); key = image.release_key(contract=contract)
    rows = []
    for row in census['executions']:
        require(isinstance(row, dict) and set(row) == {'execution', 'receipt'}
                and isinstance(row['execution'], str) and row['execution'] and row['execution'] not in members
                and isinstance(row['receipt'], dict), 'Mapping repair history requires distinct physical executions')
        members.add(row['execution']); receipt = row['receipt']; operation = receipt.get('operation_identity')
        requests.require_identity(operation)
        if operation['intent']['source_repository'] != image.repository:
            continue
        outcome = requests.reconcile(operation, {'complete': True, 'executions': [row]})
        require(outcome['status'] != 'readback-required', 'Unknown publisher cannot be cleared by asset repair')
        if outcome['status'] != 'already-dispatched':
            require(receipt.get('remote_write_attempted') is not True,
                    'Read-only publication cannot contain a possible protected write')
            continue
        require(operation['intent']['workflow'] == contract.WORKFLOW,
                'Another package publisher cannot be cleared by asset repair')
        previous = ImageRequest.from_identity(receipt.get('foundation_image_request'), contract=contract)
        require(previous.release_key(contract=contract) == key,
                'Another version publisher requires its own live completion proof')
        require(canonical(operation) == canonical(claims.intent(previous, contract)),
                'Mapping repair history borrows another source or dispatch intent')
        claim = receipt.get('publication_claim'); digest = receipt.get('publication_claim_sha256')
        require(isinstance(claim, dict) and claims.digest(claim) == digest
                and canonical(claim.get('request')) == canonical(previous.identity(contract=contract)['request'])
                and claim.get('intent_sha256') == operation['sha256']
                and claim.get('request_sha256') == previous.identity(contract=contract)['sha256']
                and isinstance(claim.get('publisher'), dict)
                and claim['publisher'].get('run_id') == outcome['workflow_run_id'],
                'Mapping repair history changed acknowledged claim custody')
        claims.publisher(claim['publisher'], previous.subject(contract=contract), contract)
        mark = previous.identity(contract=contract)['sha256']
        require(mark not in seen or seen[mark] == (outcome['workflow_run_id'], canonical(receipt)),
                'Duplicate mapping custody contradicts its original acknowledged run or receipt')
        if mark in seen: continue
        seen[mark] = outcome['workflow_run_id'], canonical(receipt)
        rows.append((row, previous, digest, outcome['workflow_run_id']))
        if digest == ORIGINAL_CLAIM:
            custody(row, image=image, capability=capability); originals.append(row)
        elif digest in SETTLED_CLAIMS:
            continue
        else:
            require(canonical(previous.identity(contract=contract)) == canonical(identity),
                    'A different publisher still owns this package; asset repair cannot clear it')
            acknowledged.add(outcome['workflow_run_id'])
    require(len(originals) == 1 and len(acknowledged) <= 1,
            'Mapping repair requires one original publication and at most one exact repair ACK')
    observed = verify(copy.deepcopy(originals[0]))
    require(isinstance(observed, dict) and set(observed) == {'repair', 'origin_subject_sha256'}
            and isinstance(observed['origin_subject_sha256'], str)
            and len(observed['origin_subject_sha256']) == 64
            and all(char in '0123456789abcdef' for char in observed['origin_subject_sha256']),
            'Mapping repair requires maintained original controller origin')
    report(observed['repair'], subject, identity['sha256'])
    # The exact fixed original receipt authenticates the earlier decisions. A
    # matching claim hash alone cannot introduce a different earlier request.
    settled = {value['claim_sha256']: value for value in originals[0]['receipt']['settled_publishers']}
    for row, previous, digest, run_id in rows:
        if digest not in SETTLED_CLAIMS: continue
        expected = settled[digest]
        require(expected['request_sha256'] == previous.identity(contract=contract)['sha256']
                and expected['workflow_run_id'] == run_id
                and canonical(expected['publisher']) == canonical(row['receipt']['publication_claim']['publisher']),
                'Earlier custody differs from the original completed controller settlement')
    return {'decision': {'status': 'already-dispatched' if acknowledged else 'unclaimed',
        'dispatch_allowed': not acknowledged, 'release_key': key, 'image_request_sha256': identity['sha256'],
        'acknowledged_run_ids': sorted(acknowledged)}, 'settled_publishers': [copy.deepcopy(observed)]}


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
