"""Retain one admitted image dispatch and its unresolved publisher custody."""
from __future__ import annotations

import copy
from pathlib import Path
import time

from scripts.execution.receipts import persist_receipt, require_sequence_capacity
from scripts.publication import requests
from scripts.publication.controller import Request
from scripts.publication.credentials import require
from scripts.publication.images import claims, diagnostics, exclusion
from scripts.publication.images.request import ImageRequest


class Failure(ValueError):
    def __init__(self, receipt):
        self.receipt = copy.deepcopy(receipt)
        self.diagnostic_guard = receipt.get('failed_guard')
        super().__init__('Foundation image control failed; retained outcome requires inspection')


class Journal:
    """Fsync complete append-only states before a provider request can start."""
    def __init__(self, path):
        self.path = Path(path).absolute()
        require_sequence_capacity(self.path, 10)

    def __call__(self, value):
        persist_receipt(self.path, copy.deepcopy(value))
        return True


def observed_controller(value):
    require(isinstance(value, dict) and value.get('status') == 'admitted'
            and value.get('provider') == 'github' and value.get('scope') == 'controller',
            'Actual admitted GitHub controller required')
    return claims.controller({**claims.CONTROLLER, 'source_revision': value.get('commit_sha'),
        'run_id': value.get('run_id'), 'attempt': value.get('attempt'), 'job_id': value.get('job_id')})


def execute(image, *, contract, operation, read_controller, admit_source, admit_publisher,
            read_history, dispatch, observe_publisher, retain, publish_claim,
            verify_completed=None, verify_pre_copy=None, verify_bootstrap=None,
            verify_mapping_history=None, final_admission=None, clock=time.time):
    """Capabilities must come from the source-owned admitted native adapters.

    The controller finishes after claim publication, without waiting for the
    target publisher. Its durable request remains claimed until a later live
    signed release receipt settles it; dispatch acknowledgment is not release.
    """
    require(isinstance(image, ImageRequest) and operation in {'preflight', 'dispatch'},
            'Bound image and explicit controller operation required')
    subject = image.subject(contract=contract)
    require(subject['operation'] in {'bootstrap', 'promote', 'repair-mapping'}, 'Publication claims require explicit digest bootstrap, promotion or mapping repair')
    repair = subject['operation'] == 'repair-mapping'; code = claims.publisher_revision(subject)
    require(not repair or callable(verify_mapping_history), 'Mapping repair requires its owning live history verifier')
    def available():
        census = read_history()
        if repair:
            return verify_mapping_history(census)
        return exclusion.available(image, census, contract=contract,
            verify_completed=verify_completed, verify_pre_copy=verify_pre_copy, verify_bootstrap=verify_bootstrap)
    require(all(callable(callback) for callback in (read_controller, admit_source, admit_publisher,
        read_history, dispatch, observe_publisher, retain, publish_claim, clock)),
        'Source-owned image lifecycle capabilities are unavailable')
    receipt = {'version': 1, 'authority': 'manual-publication-request', 'status': 'blocked',
        'remote_writes': False, 'remote_write_attempted': False,
        'foundation_image_request': image.identity(contract=contract),
        'operation_identity': claims.intent(image, contract), 'operation': operation}
    if operation == 'preflight':
        request = Request(operation, image.repository, contract.WORKFLOW, code,
                          subject['release_tag'], str(subject['candidate_run']))
        receipt['operation_identity'] = requests.operation_identity(request,
            {'repository': image.repository, 'commit': code, 'path': None})
    attempted = False; phase = 'controller-admission'
    def keep():
        require(retain(copy.deepcopy(receipt)) is True, 'Durable image receipt retention is unconfirmed')
    try:
        controller = read_controller(); native = observed_controller(controller)
        receipt['controller'] = copy.deepcopy(controller)
        phase = 'source-admission'; source = admit_source(copy.deepcopy(subject))
        require(isinstance(source, dict) and source.get('status') == 'admitted'
                and source.get('repository') == subject['repository']
                and source.get('commit') == code,
                'Actual current native foundation source proof required')
        receipt['requested_source'] = copy.deepcopy(source)
        phase = 'publisher-admission'; publisher = admit_publisher(copy.deepcopy(subject))
        require(isinstance(publisher, dict) and publisher.get('status') == 'admitted'
                and publisher.get('repository') == subject['repository']
                and publisher.get('commit') == code,
                'Exact current source-owned image publisher admission required')
        receipt['destination_admission'] = copy.deepcopy(publisher)
        phase = 'package-exclusion'
        lease = available()
        receipt['reconciliation'] = lease['decision']
        receipt['settled_publishers'] = lease['settled_publishers']
        receipt['status'] = 'admitted'; keep()
        if operation == 'preflight':
            return copy.deepcopy(receipt)
        if not lease['decision']['dispatch_allowed']:
            receipt['status'] = 'already-dispatched'; keep()
            return copy.deepcopy(receipt)
        phase = 'write-boundary-refresh'
        fresh = available()
        require(fresh == lease, 'Complete package history changed before image dispatch')
        if final_admission is None:
            admitted = {'controller': read_controller(), 'source': admit_source(copy.deepcopy(subject)),
                        'publisher': admit_publisher(copy.deepcopy(subject))}
        else:
            require(callable(final_admission), 'Combined final admission must be a source-owned reader')
            admitted = final_admission(copy.deepcopy(subject))
        require(admitted == {'controller': controller, 'source': source, 'publisher': publisher},
                'Source, native controller or publisher changed before image dispatch')
        # A crash after this fsynced state is unknown even if POST never starts.
        # A subsequent invocation cannot erase it using an old no-write result.
        receipt.update(status='dispatching', remote_write_attempted=True, remote_writes=None)
        phase = 'intent-retention'; keep()
        phase = 'dispatch'; attempted = True
        ack = dispatch(image.inputs())
        require(isinstance(ack, dict) and set(ack) == {'workflow_run_id'}
                and claims.positive(ack['workflow_run_id']), 'Exact native dispatch acknowledgment unavailable')
        receipt.update(status='dispatched', remote_writes=True, dispatch=copy.deepcopy(ack))
        phase = 'acknowledgment-retention'; keep()
        phase = 'target-observation'
        target = claims.publisher(observe_publisher(ack['workflow_run_id']), subject, contract)
        require(target['run_id'] == ack['workflow_run_id'] and target['attempt'] == 1,
                'Fresh claim cannot borrow another target invocation or rerun')
        phase = 'claim-retention'; issued = int(clock())
        claim = claims.create(image, contract=contract, controller_identity=native,
            publisher_identity=target, issued_at=issued,
            expires_at=issued + (claims.MAPPING_REPAIR_LIFETIME if repair else claims.MAX_LIFETIME))
        receipt.update(status='claim-issued', publication_claim=claim,
                       publication_claim_sha256=claims.digest(claim), package_exclusion='retained')
        keep()
        phase = 'claim-publication'
        require(publish_claim(copy.deepcopy(claim), claims.artifact_name(image, contract=contract)) is True,
                'Claim publication is unconfirmed; package remains excluded')
        # The workflow must sign/upload these exact bytes and complete normally.
        # No target completion wait or automatic lease expiry is performed here.
        return copy.deepcopy(receipt)
    except BaseException as error:
        acknowledged = isinstance(receipt.get('dispatch'), dict)
        receipt.update(status='dispatch-receipt-failed' if acknowledged else 'dispatch-failed' if attempted else 'blocked',
            failed_stage=phase, error_type=type(error).__name__,
            failed_guard=diagnostics.guard(error),
            remote_writes=True if acknowledged else None if attempted else False,
            package_exclusion='retained' if acknowledged or attempted else 'not-acquired')
        # Once intent retention was entered, uncertainty in storage itself must
        # not be rewritten to a confirmed no-write outcome.
        if phase == 'intent-retention':
            receipt.update(remote_writes=None, package_exclusion='retained')
        try:
            keep()
        except BaseException:
            receipt['receipt_retention_failed'] = True
        if isinstance(error, (KeyboardInterrupt, SystemExit)):
            raise
        raise Failure(receipt) from None
