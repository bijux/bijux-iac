"""Dispatch only the exact typed foundation publisher through the existing App."""
from __future__ import annotations

from scripts.inventory.authority import GITHUB_IDENTITIES
from scripts.publication.credentials import Client as ProductClient
from scripts.publication.credentials import positive, require, selected_installation_client
from scripts.publication.images.request import FOUNDATIONS, ImageRequest

WORKFLOW = 'release-foundation-image'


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
        require(subject['operation'] == 'promote', 'Protected image App cannot substitute a read-only candidate request')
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
