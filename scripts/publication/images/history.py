"""Keep package/version claims independent of retry and candidate identities."""
from scripts.publication import requests
from scripts.publication.credentials import require
from scripts.publication.images.request import ImageRequest


def _outcome(row, operation):
    result = requests.reconcile(operation, {'complete': True, 'executions': [row]})
    attempted = row['receipt'].get('remote_write_attempted') is True
    require(not (attempted or result['status'] == 'already-dispatched')
            or operation['intent']['operation'] == 'dispatch',
            'Read-only controller operation contradicts a dispatch outcome')
    return result


def reconcile(image_request, history, *, contract):
    """Reduce provider-authenticated receipts; this is not publication authority.

    The provider reader owns completeness and physical artifact provenance.
    Confirmed pre-request stops do not reserve a version. An uncertain request
    blocks the same package, including a new version, until independent readback.
    """
    require(isinstance(image_request, ImageRequest), 'Bound executable image request required')
    current = image_request.subject(contract=contract)
    require(current['operation'] == 'promote', 'Only promotion can claim a stable image release')
    identity = image_request.identity(contract=contract)
    key = image_request.release_key(contract=contract)
    members = requests.refusal_members(history)
    acknowledgements = set()
    for row in history['executions']:
        require(isinstance(row, dict) and set(row) == {'execution', 'receipt'}
                and isinstance(row['execution'], str) and row['execution']
                and row['execution'] not in members and isinstance(row['receipt'], dict),
                'Image history has missing or duplicate physical executions')
        members.add(row['execution'])
        receipt = row['receipt']; operation = receipt.get('operation_identity')
        requests.require_identity(operation)
        intent = operation['intent']; recorded = receipt.get('foundation_image_request')
        if intent['workflow'] != contract.WORKFLOW:
            require(recorded is None, 'Image request cannot borrow an unrelated publisher receipt')
            # The retained ORAS publisher defaults to the same GHCR repository.
            # Its old receipt cannot prove an executable subject, and changing
            # workflow identity must not clear a possibly overlapping write.
            if intent['workflow'] == 'release-ghcr' and intent['source_repository'] == image_request.repository:
                result = _outcome(row, operation)
                require(result['status'] != 'readback-required',
                        'Uncertain retained GHCR publisher outcome requires independent readback')
                require(result['status'] != 'already-dispatched' or intent['release_tag'] != key['release_tag'],
                        'A retained GHCR publication already claims this package version')
            continue
        previous = ImageRequest.from_identity(recorded, contract=contract)
        subject = previous.subject(contract=contract)
        destination = intent['destination']
        require(intent['source_repository'] == previous.repository
                and intent['source_commit'] == subject['source_revision']
                and intent['release_tag'] == subject['release_tag']
                and intent['candidate_run'] == str(subject.get('candidate_run', ''))
                and destination == {'repository': previous.repository,
                                    'commit': subject['source_revision'], 'path': None},
                'Image request borrows a different source, version, candidate or destination')
        result = _outcome(row, operation)
        acknowledged = result['status'] == 'already-dispatched'
        if previous.repository != image_request.repository:
            continue
        require(result['status'] != 'readback-required',
                'Uncertain image publisher outcome requires independent readback before another promotion')
        if not acknowledged or subject['operation'] != 'promote':
            continue
        if previous.release_key(contract=contract) == key:
            require(previous.identity(contract=contract) == identity,
                    'A different candidate, digest or evidence already claims this image version')
            acknowledgements.add(result['workflow_run_id'])
    require(len(acknowledgements) <= 1, 'Multiple downstream runs contradict image release deduplication')
    return {'status': 'already-dispatched' if acknowledgements else 'unclaimed',
            'dispatch_allowed': not acknowledgements, 'release_key': key,
            'image_request_sha256': identity['sha256'],
            'acknowledged_run_ids': sorted(acknowledgements)}
