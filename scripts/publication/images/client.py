"""Dispatch only the exact typed foundation publisher through the existing App."""
from __future__ import annotations

import time

from scripts.inventory.authority import GITHUB_IDENTITIES
from scripts.publication.credentials import Client as ProductClient
from scripts.publication.credentials import positive, require, selected_installation_client
from scripts.publication.images.request import FOUNDATIONS, ImageRequest
from scripts.publication.images import diagnostics
from scripts.publication.images.request import canonical

WORKFLOW = 'release-foundation-image'


def bounded_factory(budget, *, factory, account_http, observe=None):
    """Keep existing App mint/read/dispatch transport inside its owning deadline."""
    require(callable(factory) and callable(account_http), 'Source-owned App transport and accounting required')
    def create(token):
        delegate = factory(token)
        class Bounded:
            _token = token
            def request(self, method, path, payload=None, *, deadline=None, expected=None):
                seconds = budget.seconds - (budget.clock() - budget.started)
                require(seconds > 0, 'Shared App controller deadline exhausted')
                account_http()
                options = {'deadline': time.monotonic() + seconds}
                if deadline is not None: options['deadline'] = min(options['deadline'], deadline)
                if expected is not None: options['expected'] = expected
                if observe is not None: observe(diagnostics.request(method, path, 'started'))
                try:
                    value, headers = delegate.request(method, path, payload, **options)
                except BaseException as error:
                    if observe is not None:
                        observe(diagnostics.request(method, path, 'failed', getattr(error, 'code', None)))
                    raise
                if observe is not None:
                    observe(diagnostics.request(method, path, 'response-verified',
                        expected if expected is not None else 201 if method == 'POST' else 200))
                budget.bytes += len(canonical(value))
                require(budget.bytes <= budget.maximum_bytes
                        and budget.clock() - budget.started < budget.seconds,
                        'Shared App controller response byte or deadline budget exhausted')
                return value, headers
        return Bounded()
    return create


class Client(ProductClient):
    def __init__(self, repository, api):
        require(repository in FOUNDATIONS, 'Image credential can select only the two foundation repositories')
        super().__init__(repository, api)

    def dispatch(self, *args, **kwargs):
        raise ValueError('Image credential does not support product publisher dispatch')

    def dispatch_image(self, image, *, contract, deadline=None):
        require(isinstance(image, ImageRequest) and image.repository == self.repository
                and contract.WORKFLOW == WORKFLOW, 'Exact bound owning image destination required')
        image.identity(contract=contract)
        subject = image.subject(contract=contract)
        require(subject['operation'] in {'bootstrap', 'promote', 'repair-mapping'}, 'Protected image App cannot substitute a read-only candidate request')
        body = {'ref': 'main', 'inputs': image.inputs()}
        arguments = {'expected': 200}
        if deadline is not None: arguments['deadline'] = deadline
        value, _ = self._api.request('POST', '/' + self._prefix + '/actions/workflows/' + WORKFLOW + '.yml/dispatches',
                                     body, **arguments)
        require(isinstance(value, dict) and positive(value.get('workflow_run_id')),
                'Image dispatch acknowledgment is unavailable; automatic replay is refused')
        return {'workflow_run_id': value['workflow_run_id']}


def installation_client(repository, key_path, *, installation_id, api_factory=None):
    require(repository in FOUNDATIONS, 'Image dispatch installation cannot select product or qualification repositories')
    return selected_installation_client(repository, GITHUB_IDENTITIES[repository], key_path,
        installation_id=installation_id, api_factory=api_factory, client_type=Client)
