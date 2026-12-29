"""Keep package/version claims independent of retry and candidate identities."""
import copy
import hashlib

from scripts.publication import requests
from scripts.publication.credentials import require
from scripts.publication.images.request import ImageRequest, canonical


def _outcome(row, operation):
    result = requests.reconcile(operation, {'complete': True, 'executions': [row]})
    attempted = row['receipt'].get('remote_write_attempted') is True
    require(not (attempted or result['status'] == 'already-dispatched')
            or operation['intent']['operation'] == 'dispatch',
            'Read-only controller operation contradicts a dispatch outcome')
    return result


def reconcile(image_request, history, *, contract, verify_pre_copy=None, verify_bootstrap=None):
    """Reduce provider-authenticated receipts; this is not publication authority.

    The provider reader owns completeness and physical artifact provenance.
    Confirmed pre-request stops do not reserve a version. An uncertain request
    blocks the same package, including a new version, until independent readback.
    """
    require(isinstance(image_request, ImageRequest), 'Bound executable image request required')
    current = image_request.subject(contract=contract)
    require(current['operation'] in {'bootstrap', 'promote'}, 'Only promotion or digest bootstrap can claim an image package')
    identity = image_request.identity(contract=contract)
    key = image_request.release_key(contract=contract)
    members = requests.refusal_members(history)
    acknowledgements = set(); settled = []; bootstraps = []; settled_publishers = {}; acknowledged_runs = {}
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
        if not acknowledged or subject['operation'] not in {'bootstrap', 'promote'}:
            continue
        # The retained product intent predates typed image operations. Bootstrap
        # and promotion deliberately share it; only the full image identity
        # distinguishes their two independently acknowledged invocations.
        original = (operation['sha256'], previous.identity(contract=contract)['sha256'])
        target_run = result['workflow_run_id']
        require(original not in acknowledged_runs or acknowledged_runs[original] == target_run,
                'Multiple downstream runs contradict the original acknowledged publication operation')
        acknowledged_runs[original] = target_run
        # Each owning settlement retains the original acknowledged custody.
        # A bootstrap continuation proves public completion; replacement of a
        # failed promotion proves the narrower pre-copy impossibility case.
        different = previous.release_key(contract=contract) == key and previous.identity(contract=contract) != identity
        if different and (subject['operation'] == 'bootstrap' or callable(verify_pre_copy)):
            publisher_key = (previous.identity(contract=contract)['sha256'], result['workflow_run_id'])
            claim = receipt.get('publication_claim')
            require(isinstance(claim, dict) and hashlib.sha256(canonical(claim)).hexdigest()
                    == receipt.get('publication_claim_sha256'),
                    'Acknowledged publisher has conflicting original claim digest')
            custody = canonical({'request': previous.identity(contract=contract),
                'receipt': {name: copy.deepcopy(receipt.get(name)) for name in
                    ('publication_claim', 'publication_claim_sha256', 'remote_write_attempted',
                     'remote_writes', 'package_exclusion', 'dispatch')}})
            if publisher_key in settled_publishers:
                require(settled_publishers[publisher_key] == custody,
                        'Duplicate acknowledged publisher has conflicting original claim custody')
                continue
            if subject['operation'] == 'bootstrap':
                from scripts.publication.images.bootstrap import continuation
                continuation(previous, image_request, contract=contract)
                require(callable(verify_bootstrap),
                        'Bootstrap requires live terminal receipt and public digest before continuation')
                observed = verify_bootstrap(copy.deepcopy(row))
                require(isinstance(observed, dict) and set(observed) == {
                    'status', 'completion', 'operation_sha256', 'workflow_run_id', 'request_sha256',
                    'claim_sha256', 'publisher', 'origin_subject_sha256', 'bootstrap_receipt_sha256',
                    'public_graph_sha256'}
                    and observed['status'] == 'verified' and observed['completion'] == 'public-bootstrap'
                    and observed['operation_sha256'] == operation['sha256']
                    and type(observed['workflow_run_id']) is int
                    and observed['workflow_run_id'] == result['workflow_run_id']
                    and observed['request_sha256'] == previous.identity(contract=contract)['sha256']
                    and canonical(observed['publisher']) == canonical({
                        **{name: subject[name] for name in
                            ('repository', 'repository_id', 'owner_id', 'source_revision')},
                        'workflow': '.github/workflows/' + contract.WORKFLOW + '.yml',
                        'run_id': result['workflow_run_id'], 'attempt': 1})
                    and canonical(observed['publisher']) == canonical(claim.get('publisher'))
                    and observed['claim_sha256'] == receipt['publication_claim_sha256']
                    and all(isinstance(observed[name], str) and len(observed[name]) == 64
                        and all(char in '0123456789abcdef' for char in observed[name]) for name in
                        ('origin_subject_sha256', 'bootstrap_receipt_sha256', 'public_graph_sha256')),
                    'Live bootstrap continuation differs from its original acknowledged custody')
                bootstraps.append(observed)
                settled_publishers[publisher_key] = custody
                continue
            observed = verify_pre_copy(copy.deepcopy(row))
            require(isinstance(observed, dict) and set(observed) == {
                'status', 'completion', 'operation_sha256', 'workflow_run_id', 'request_sha256',
                'claim_sha256', 'publisher', 'origin_subject_sha256', 'technical_fact_sha256', 'technical_fact'}
                and observed['status'] == 'verified'
                and observed['completion'] == 'pre-copy-refusal'
                and observed['operation_sha256'] == operation['sha256']
                and type(observed['workflow_run_id']) is int
                and observed['workflow_run_id'] == result['workflow_run_id']
                and observed['request_sha256'] == previous.identity(contract=contract)['sha256']
                and isinstance(observed['technical_fact'], dict)
                and hashlib.sha256(canonical(observed['technical_fact'])).hexdigest()
                    == observed['technical_fact_sha256']
                and observed['publisher'] == {
                    **{name: subject[name] for name in
                       ('repository', 'repository_id', 'owner_id', 'source_revision')},
                    'workflow': '.github/workflows/' + contract.WORKFLOW + '.yml',
                    'run_id': result['workflow_run_id'], 'attempt': 1}
                and all(isinstance(observed[name], str) and len(observed[name]) == 64
                    and all(char in '0123456789abcdef' for char in observed[name])
                    for name in ('claim_sha256', 'origin_subject_sha256', 'technical_fact_sha256')),
                'Live pre-copy settlement differs from its original acknowledged publisher')
            settled.append(observed)
            settled_publishers[publisher_key] = custody
            continue
        if previous.release_key(contract=contract) == key:
            require(previous.identity(contract=contract) == identity,
                    'A different candidate, digest or evidence already claims this image version')
            acknowledgements.add(result['workflow_run_id'])
    require(len(acknowledgements) <= 1, 'Multiple downstream runs contradict image release deduplication')
    value = {'status': 'already-dispatched' if acknowledgements else 'unclaimed',
            'dispatch_allowed': not acknowledgements, 'release_key': key,
            'image_request_sha256': identity['sha256'],
            'acknowledged_run_ids': sorted(acknowledgements)}
    if settled:
        value['pre_copy_settlements'] = settled
    if bootstraps:
        value['bootstrap_settlements'] = bootstraps
    return value
