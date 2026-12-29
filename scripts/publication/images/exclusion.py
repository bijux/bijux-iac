"""Keep a package's publisher occupied until its native effect is verified."""
from __future__ import annotations

import copy

from scripts.publication import requests
from scripts.publication.credentials import require
from scripts.publication.images import history


def available(image, census, *, contract, verify_completed=None, verify_pre_copy=None, verify_bootstrap=None):
    """Require complete provider history and live settlement of earlier publishers.

    verify_completed is an owning provider capability, not a saved verdict. It
    authenticates the exact successful publisher and registry readback. This
    reducer cannot settle an unknown dispatch, replace missing artifacts or use
    a claim deadline to release another invocation's package custody.
    """
    decision = history.reconcile(image, census, contract=contract, verify_pre_copy=verify_pre_copy,
                                 verify_bootstrap=verify_bootstrap)
    subject = image.subject(contract=contract)
    settled = []; seen = set()
    for row in census['executions']:
        receipt = row['receipt']; identity = receipt['operation_identity']
        intent = identity['intent']
        if intent['source_repository'] != image.repository or intent['workflow'] not in {
                contract.WORKFLOW, 'release-ghcr'}:
            continue
        if intent['workflow'] == contract.WORKFLOW:
            from scripts.publication.images.request import ImageRequest
            previous = ImageRequest.from_identity(receipt['foundation_image_request'], contract=contract)
            if previous.subject(contract=contract)['operation'] not in {'bootstrap', 'promote'}:
                continue
        result = requests.reconcile(identity, {'complete': True, 'executions': [row]})
        require(result['status'] != 'readback-required',
                'Unknown package publisher cannot be cleared by a claim or expiry')
        if result['status'] != 'already-dispatched':
            continue
        run_id = result['workflow_run_id']; key = (identity['sha256'], run_id)
        if key in seen:
            continue
        seen.add(key)
        no_copy = [value for value in (decision.get('pre_copy_settlements', [])
                                       + decision.get('bootstrap_settlements', []))
                   if (value['operation_sha256'], value['workflow_run_id']) == key]
        if no_copy:
            settled.append(copy.deepcopy(no_copy[0]))
            continue
        # The same acknowledged request deduplicates, retaining its exclusion;
        # it cannot authorize a second dispatch or another claim publication.
        if intent['workflow'] == contract.WORKFLOW and intent['release_tag'] == subject['release_tag']:
            continue
        require(callable(verify_completed),
                'Prior package publisher requires live verified completion before another dispatch')
        observed = verify_completed(copy.deepcopy(row))
        require(isinstance(observed, dict) and set(observed) == {
            'status', 'operation_sha256', 'workflow_run_id', 'repository', 'workflow',
            'source_revision', 'completion', 'origin_subject_sha256'}
            and observed['status'] == 'verified' and observed['completion'] == 'published'
            and observed['operation_sha256'] == identity['sha256']
            and type(observed['workflow_run_id']) is int and observed['workflow_run_id'] == run_id
            and observed['repository'] == 'bijux/' + image.repository
            and observed['workflow'] == intent['workflow']
            and observed['source_revision'] == intent['source_commit']
            and isinstance(observed['origin_subject_sha256'], str)
            and len(observed['origin_subject_sha256']) == 64
            and all(char in '0123456789abcdef' for char in observed['origin_subject_sha256']),
            'Prior package publisher completion differs from its independent native intent')
        settled.append(copy.deepcopy(observed))
    return {'decision': decision, 'settled_publishers': settled}
