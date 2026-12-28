"""Retain inert-controller history without admitting retired destinations."""
from __future__ import annotations
import argparse
import base64
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import uuid
from scripts.inventory.authority import GITHUB_IDENTITIES
from scripts.inventory.repositories import ROOT
from scripts.io.json import strict_json
from scripts.publication import credentials, native
from scripts.publication.controller import PublicationFailure
from scripts.publication.history import controller_history
from scripts.publication.requests import operation_identity, reconcile

WORKFLOW = 'publication-inert.yml'
AUTHORITY = 'isolated-inert-qualification'


class RetiredQualification(ValueError):
    """The retained descriptor no longer admits a controller execution."""


def policy(root):
    value = strict_json(native.ordinary(Path(root) / 'inventory/publication-qualification.json').read_bytes())
    native.require(isinstance(value, dict) and set(value) == {'schema', 'admission', 'repository', 'repository_id', 'owner_id', 'commit', 'workflow_sha256'}
        and type(value['schema']) is int and value['schema'] == 1 and isinstance(value['admission'], str)
        and value['admission'] in {AUTHORITY, 'retired'}
        and value['repository'] == 'bijux/bijux-std-qualification' and type(value['repository_id']) is int
        and value['repository_id'] == 1513781568 and type(value['owner_id']) is int and value['owner_id'] == 222414480,
        'Reviewed isolated qualification policy is unavailable')
    native.commit_id(value['commit'])
    body = native.ordinary(Path(root) / 'configs/publication/inert-receiver.yml').read_bytes()
    native.require(value['workflow_sha256'] == hashlib.sha256(body).hexdigest(), 'Qualification receiver source differs')
    if value['admission'] == 'retired':
        raise RetiredQualification('Isolated publication qualification is retired')
    return value


class Client(credentials.Client):
    def __init__(self, repository, api, repository_id):
        self.repository, self._api = repository, api
        self._prefix = 'repos/bijux/' + repository;self._alias = 'repositories/' + str(repository_id)

    def dispatch(self, inputs):
        native.require(set(inputs) == {'accepted_commit', 'expected_repository_id', 'expected_owner_id'}
            and inputs['expected_repository_id'] == self._alias.split('/')[1]
            and inputs['expected_owner_id'] == '222414480', 'Inert receiver inputs differ')
        native.commit_id(inputs['accepted_commit'])
        result, _ = self._api.request('POST', '/' + self._prefix + '/actions/workflows/' + WORKFLOW + '/dispatches',
            {'ref': 'main', 'inputs': inputs}, expected=200)
        native.require(isinstance(result, dict) and native.positive(result.get('workflow_run_id')), 'Inert dispatch acknowledgement is unavailable')
        return {'workflow_run_id': result['workflow_run_id']}


def installation_client(selected, key, *, installation_id):
    name = selected['repository'].split('/')[1]
    native.require(selected.get('admission') == AUTHORITY and name not in GITHUB_IDENTITIES and selected['repository_id'] == 1513781568
        and name == 'bijux-std-qualification' and selected['owner_id'] == 222414480,
        'Inert qualification cannot select a production destination')
    return credentials.selected_installation_client(name, selected['repository_id'], key,
        installation_id=installation_id, client_type=lambda repository, api: Client(repository, api, selected['repository_id']))


def target(root, selected, client):
    prefix = 'repos/' + selected['repository'];row = client.read(prefix)
    native.require(type(row.get('id')) is int and row['id'] == selected['repository_id']
        and row.get('full_name') == selected['repository'] and row.get('owner', {}).get('id') == selected['owner_id']
        and row.get('owner', {}).get('login') == 'bijux' and row.get('default_branch') == 'main' and row.get('private') is False
        and row.get('archived') is False and row.get('disabled') is False,
        'Public isolated qualification repository identity differs')
    native.require(client.read(prefix + '/commits/main').get('sha') == selected['commit'], 'Inert receiver current main changed')
    actor = client.read('users/' + credentials.ACTOR)
    native.require(actor.get('id') == credentials.ACTOR_ID and actor.get('login') == credentials.ACTOR and actor.get('type') == 'Bot', 'Existing inert dispatch actor differs')
    tree = client.read(prefix + '/git/trees/' + selected['commit'] + '?recursive=1')
    native.require(isinstance(tree, dict) and tree.get('truncated') is False and isinstance(tree.get('tree'), list)
        and len(tree['tree']) <= 100000 and all(isinstance(row, dict) and isinstance(row.get('path'), str) for row in tree['tree'])
        and len({row['path'] for row in tree['tree']}) == len(tree['tree']), 'Complete inert receiver tree is unavailable')
    entries = [row for row in tree['tree'] if row['path'] in {'.github/workflows/publication-inert.yml', '.github/workflows/publication-inert.yaml'}]
    native.require(len(entries) == 1 and entries[0]['path'].endswith('.yml') and entries[0].get('type') == 'blob'
        and entries[0].get('mode') == '100644', 'Exact ordinary inert receiver is unavailable')
    entry = entries[0];content = client.read(prefix + '/contents/' + entry['path'] + '?ref=' + selected['commit'])
    native.require(content.get('type') == 'file' and content.get('encoding') == 'base64' and content.get('path') == entry['path']
        and content.get('sha') == entry.get('sha') and isinstance(content.get('content'), str) and len(content['content']) <= 1024 * 1024,
        'Inert receiver content identity differs')
    body = base64.b64decode(content['content'].replace('\n', ''), validate=True)
    native.require(hashlib.sha1(b'blob ' + str(len(body)).encode() + b'\0' + body).hexdigest() == entry['sha']
        and hashlib.sha256(body).hexdigest() == selected['workflow_sha256']
        and body == native.ordinary(Path(root) / 'configs/publication/inert-receiver.yml').read_bytes(), 'Inert receiver bytes differ')
    workflow = client.read(prefix + '/actions/workflows/' + WORKFLOW)
    native.require(native.positive(workflow.get('id')) and workflow.get('state') == 'active' and workflow.get('path') == entry['path'], 'Inert receiver is unavailable')
    return workflow['id']


@dataclass(frozen=True)
class Intent:
    operation: str
    repository: str
    commit: str
    workflow: str = 'publication-inert'
    tag: str = ''
    candidate_run: str = ''


def retain(root, receipt):
    owner = receipt['controller'];folder = Path(root) / 'artifacts/publication/control'
    native.require(not any(path.is_symlink() for path in (folder, *folder.parents)), 'Inert receipt storage is unsafe')
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / (str(owner['pipeline_id']) + '-' + str(owner['job_id']) + '.json')
    native.require(not path.exists() or path.is_file() and path.stat().st_nlink == 1, 'Inert receipt storage is aliased')
    staged = folder / ('.receipt-' + uuid.uuid4().hex)
    with staged.open('x') as stream:json.dump(receipt, stream, indent=2);stream.write('\n')
    os.replace(staged, path)


def execute(root, operation, environment, *, admit=native.admit_controller, factory=installation_client,
            history=controller_history, target_reader=target, selected=None, retain_receipt=None):
    native.require(operation in {'verify-credential', 'preflight', 'dispatch'}, 'Unknown inert operation')
    installed = policy(root)
    selected = installed if selected is None else selected
    native.require(json.dumps(selected, sort_keys=True, allow_nan=False) == json.dumps(installed, sort_keys=True, allow_nan=False),
                   'Selected qualification differs from its installed source contract')
    destination = {'repository': selected['repository'], 'commit': selected['commit'], 'path': None}
    identity = operation_identity(Intent(operation, 'isolated-qualification:' + selected['repository'], selected['commit']), destination)
    receipt = {'version': 1, 'authority': AUTHORITY, 'operation': operation, 'operation_identity': identity,
        'status': 'operation-not-completed', 'remote_writes': False, 'remote_write_attempted': False}
    save = retain_receipt or (lambda receipt: retain(root, receipt))
    attempted = False;stage = 'controller-admission'
    try:
        native.require(environment.get('CI_DEBUG_TRACE', 'false').lower() in {'false', '0', 'f', ''},
                       'Inert qualification refuses debug tracing')
        owner = admit(root, environment, role='inert')
        native.require(isinstance(owner, dict) and owner.get('status') == 'admitted', 'Native inert controller admission is required')
        receipt['controller'] = owner;save(receipt)
        stage = 'credential'
        native.require(environment.get('BIJUX_PUBLICATION_APP_ID') == str(credentials.APP_ID)
            and environment.get('BIJUX_PUBLICATION_ACTOR_ID') == str(credentials.ACTOR_ID), 'Existing App binding differs')
        installation = environment.get('BIJUX_PUBLICATION_INSTALLATION_ID', '')
        native.require(re.fullmatch(r'[1-9][0-9]*', installation), 'Exact existing installation is required')
        client = factory(selected, environment.get('BIJUX_PUBLICATION_APP_PRIVATE_KEY', ''), installation_id=int(installation))
        stage = 'receiver-admission';workflow_id = target_reader(root, selected, client)
        if operation == 'verify-credential':
            receipt.update(status='credential-verified', required_reads_verified=True, dispatch_write_permission_tested=False)
        else:
            stage = 'request-reconciliation'
            dispatch_identity = operation_identity(Intent('dispatch', 'isolated-qualification:' + selected['repository'], selected['commit']), destination)
            decision = reconcile(dispatch_identity, history(root, owner));receipt['reconciliation'] = decision
            native.require(decision['status'] != 'readback-required', 'Uncertain inert dispatch requires readback')
            stage = 'write-boundary-refresh'
            native.require(admit(root, environment, role='inert') == owner and target_reader(root, selected, client) == workflow_id,
                           'Inert controller or target ownership changed')
            if operation == 'preflight':receipt['status'] = 'admitted'
            elif decision['status'] == 'already-dispatched':receipt['status'] = 'already-dispatched'
            else:
                receipt.update(status='dispatching', remote_write_attempted=True, remote_writes=None);save(receipt)
                stage = 'dispatch';attempted = True
                receipt['dispatch'] = client.dispatch({'accepted_commit': selected['commit'],
                    'expected_repository_id': str(selected['repository_id']), 'expected_owner_id': str(selected['owner_id'])})
                receipt.update(status='dispatched', remote_writes=True);save(receipt)
                stage = 'dispatch-readback'
                run = client.read('repos/' + selected['repository'] + '/actions/runs/' + str(receipt['dispatch']['workflow_run_id']))
                native.require(run.get('id') == receipt['dispatch']['workflow_run_id'] and run.get('head_sha') == selected['commit']
                    and run.get('run_attempt') == 1 and run.get('head_branch') == 'main'
                    and run.get('event') == 'workflow_dispatch' and run.get('workflow_id') == workflow_id
                    and run.get('repository', {}).get('id') == selected['repository_id'] and run.get('actor', {}).get('id') == credentials.ACTOR_ID,
                    'Actual inert run differs from admitted target or actor')
                target_reader(root, selected, client)
                receipt['dispatch_readback'] = {'run_id': run['id'], 'head_sha': run['head_sha'], 'workflow_id': workflow_id}
        save(receipt)
        return receipt
    except Exception as error:
        acknowledged = attempted and isinstance(receipt.get('dispatch'), dict) and native.positive(receipt['dispatch'].get('workflow_run_id'))
        receipt.update(status='dispatch-receipt-failed' if acknowledged else 'dispatch-failed' if attempted else 'blocked',
            failed_stage=stage, error_type=type(error).__name__, remote_writes=True if acknowledged else None if attempted else False)
        if 'controller' in receipt:
            try:save(receipt)
            except Exception:receipt['receipt_retention_failed'] = True
        raise PublicationFailure(receipt) from None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--operation', choices=['verify-credential', 'preflight', 'dispatch'], default='preflight')
    arguments = parser.parse_args()
    try:receipt = execute(ROOT, arguments.operation, dict(os.environ))
    except RetiredQualification:
        print(json.dumps({'authority': AUTHORITY, 'status': 'retired', 'remote_writes': False}));return 1
    except PublicationFailure as error:
        print(json.dumps({key: error.receipt[key] for key in ('authority', 'status', 'failed_stage', 'error_type', 'remote_writes')}));return 1
    except Exception:
        print(json.dumps({'authority': AUTHORITY, 'status': 'blocked', 'remote_writes': False}));return 1
    print(json.dumps({key: receipt[key] for key in ('authority', 'status', 'operation', 'remote_writes')}));return 0


if __name__ == '__main__':raise SystemExit(main())
