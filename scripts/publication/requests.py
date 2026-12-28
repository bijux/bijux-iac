"""Bind publication intent independently of controller retries and shared hubs."""
from __future__ import annotations

import hashlib
import json
import re

from scripts.publication.credentials import require


def require_intent(intent):
    fields = {'operation', 'source_repository', 'source_commit', 'workflow',
              'release_tag', 'candidate_run', 'destination'}
    require(isinstance(intent, dict) and set(intent) == fields
            and all(isinstance(value, str) for key, value in intent.items() if key != 'destination')
            and intent['operation'] in {'verify-credential', 'preflight', 'dispatch'}
            and re.fullmatch(r'[a-f0-9]{40}', intent['source_commit']),
            'Publication operation intent is malformed')
    destination = intent['destination']
    require(isinstance(destination, dict) and set(destination) == {'repository', 'commit', 'path'}
            and isinstance(destination['repository'], str) and isinstance(destination['commit'], str)
            and re.fullmatch(r'[a-f0-9]{40}', destination['commit'])
            and (destination['path'] is None or isinstance(destination['path'], str)),
            'Publication destination must retain its independent immutable identity')


def operation_identity(request, destination):
    """Evidence retries do not create a different accepted publication intent."""
    identity = {'operation': request.operation, 'source_repository': request.repository,
                'source_commit': request.commit, 'workflow': request.workflow,
                'release_tag': request.tag, 'candidate_run': request.candidate_run,
                'destination': destination}
    require_intent(identity)
    encoded = json.dumps(identity, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()
    return {'schema_version': 1, 'sha256': hashlib.sha256(encoded).hexdigest(), 'intent': identity}


def require_identity(identity):
    require(isinstance(identity, dict) and set(identity) == {'schema_version', 'sha256', 'intent'}
            and type(identity['schema_version']) is int and identity['schema_version'] == 1
            and isinstance(identity['intent'], dict), 'Bound publication intent is required')
    require_intent(identity['intent'])
    encoded = json.dumps(identity['intent'], sort_keys=True, separators=(',', ':'), allow_nan=False).encode()
    require(identity['sha256'] == hashlib.sha256(encoded).hexdigest(), 'Publication intent bytes differ from their digest')


def refusal_members(history):
    require(isinstance(history, dict) and set(history) in ({'complete', 'executions'}, {'complete', 'executions', 'refusals'})
            and history['complete'] is True and isinstance(history['executions'], list)
            and isinstance(history.get('refusals', []), list)
            and len(history['executions']) + len(history.get('refusals', [])) <= 1000,
            'Complete bounded controller history is unavailable')
    members = set()
    for row in history.get('refusals', []):
        require(isinstance(row, dict) and set(row) == {'execution', 'receipt', 'source_contract'}
                and isinstance(row['execution'], str) and row['execution'] and row['execution'] not in members,
                'Historical pre-request refusal ownership is malformed or duplicated')
        receipt = row['receipt'];contract = row['source_contract']
        require(isinstance(receipt, dict) and receipt.get('status') == 'blocked'
                and receipt.get('failed_stage') == 'controller-admission' and receipt.get('remote_writes') is False
                and 'operation_identity' not in receipt and 'remote_write_attempted' not in receipt
                and isinstance(contract, dict) and len(contract) == 3
                and all(isinstance(value, str) and re.fullmatch(r'[a-f0-9]{64}', value) for value in contract.values()),
                'Historical refusal lacks its admitted no-request source contract')
        members.add(row['execution'])
    return members


def _history_index(history):
    """Validate the complete physical census once before reducing intent groups."""
    members = refusal_members(history)
    groups = {}
    for row in history['executions']:
        require(isinstance(row, dict) and set(row) == {'execution', 'receipt'}
                and isinstance(row['execution'], str) and row['execution']
                and row['execution'] not in members and isinstance(row['receipt'], dict),
                'Controller history has missing or duplicate physical executions')
        members.add(row['execution'])
        identity = row['receipt'].get('operation_identity')
        require_identity(identity)
        key = identity['sha256']
        if key not in groups:
            groups[key] = {'identity': identity, 'executions': []}
        require(groups[key]['identity'] == identity, 'Historical operation digest has contradictory intent')
        groups[key]['executions'].append(row)
    return groups


def _reconcile_rows(matches):
    acknowledgements, uncertain = [], []
    for row in matches:
        receipt = row['receipt']; attempted = receipt.get('remote_write_attempted')
        writes = receipt.get('remote_writes'); ack = receipt.get('dispatch')
        if writes is True:
            require(attempted is True and isinstance(ack, dict)
                    and type(ack.get('workflow_run_id')) is int and ack['workflow_run_id'] > 0,
                    'Acknowledged publication lacks its actual downstream run')
            acknowledgements.append(ack['workflow_run_id'])
        elif attempted is True or writes is None:
            uncertain.append(row['execution'])
        else:
            require(writes is False and (attempted is None or attempted is False) and ack is None
                    and receipt.get('status') in {'blocked', 'admitted', 'credential-verified',
                                                 'already-dispatched', 'operation-not-completed'}
                    and receipt.get('failed_stage') not in {'dispatch', 'receipt'},
                    'Historical publication outcome contradicts a confirmed no-write stop')
    require(len(set(acknowledgements)) <= 1,
            'Multiple downstream runs contradict publication deduplication')
    if uncertain:
        return {'status': 'readback-required', 'dispatch_allowed': False,
                'uncertain_executions': uncertain, 'acknowledged_run_ids': sorted(set(acknowledgements))}
    if acknowledgements:
        return {'status': 'already-dispatched', 'dispatch_allowed': False,
                'workflow_run_id': acknowledgements[0]}
    return {'status': 'not-dispatched', 'dispatch_allowed': True}


def reconcile(identity, history):
    """Reduce complete provider-authenticated history; uncertainty never permits retry.

    Provider adapters own census completeness, artifact binding and exclusivity.
    Missing receipt bytes cannot be represented as empty history by an adapter.
    """
    require_identity(identity)
    groups = _history_index(history)
    group = groups.get(identity['sha256'])
    require(group is None or group['identity'] == identity,
            'Historical operation digest has contradictory intent')
    return _reconcile_rows([] if group is None else group['executions'])


def require_drained(history):
    """A transfer cannot discard pending or ambiguous requests from the old owner."""
    for group in _history_index(history).values():
        result = _reconcile_rows(group['executions'])
        require(result['status'] != 'readback-required'
                and all(row['receipt'].get('status') not in {'operation-not-completed', 'dispatching'}
                        for row in group['executions']),
                'Pending or uncertain old-controller request prevents transfer')
