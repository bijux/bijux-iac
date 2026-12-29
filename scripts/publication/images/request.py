"""Bind the owning image input contract to one source-owned publisher request."""
from __future__ import annotations

from dataclasses import dataclass
import json
import re

from scripts.inventory.authority import GITHUB_IDENTITIES
from scripts.io.json import strict_json
from scripts.publication.credentials import require

FOUNDATIONS = frozenset({'bijux-std', 'bijux-iac'})


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def _subject(repository, inputs, contract, signer_revision=None):
    require(isinstance(repository, str) and repository in FOUNDATIONS,
            'Executable image requests belong only to the two foundation publishers')
    require(isinstance(inputs, dict), 'Explicit owning image dispatch inputs are required')
    repair = inputs.get('operation') == 'repair-mapping'
    require((isinstance(signer_revision, str) and re.fullmatch('[a-f0-9]{40}', signer_revision))
            if repair else signer_revision is None,
            'Mapping repair requires its independently selected signer source; normal requests omit it')
    owned = contract.profile('bijux/' + repository, GITHUB_IDENTITIES[repository], 222414480)
    options = {'repository_id': GITHUB_IDENTITIES[repository]}
    if repair:
        options['signer_revision'] = signer_revision
    checked = contract.inputs(inputs, 'bijux/' + repository, **options)
    require(checked.get('repository') == 'bijux/' + repository
            and checked.get('repository_id') == GITHUB_IDENTITIES[repository]
            and checked.get('owner_id') == 222414480
            and checked.get('profile') == owned['profile']
            and checked.get('destination') == owned['destination'],
            'Owning executable image contract returned a foreign publisher identity')
    require(checked.get('signer_revision') == signer_revision if repair else 'signer_revision' not in checked,
            'Owning image contract changed the independently selected signer source')
    return checked


@dataclass(frozen=True)
class ImageRequest:
    repository: str
    payload: bytes
    signer_revision: str | None = None

    @classmethod
    def bind(cls, repository, inputs, *, contract, signer_revision=None):
        # The source-owned module interprets its exact strings, package scope,
        # platform population and candidate/promotion distinction. The request
        # cannot supply that module or choose another destination.
        checked = _subject(repository, inputs, contract, signer_revision)
        normalized = dict(inputs)
        if 'platform_manifests' in checked:
            normalized['platform_manifests_json'] = canonical(checked['platform_manifests']).decode()
        return cls(repository, canonical(normalized), signer_revision)

    def inputs(self):
        return strict_json(self.payload)

    @classmethod
    def from_identity(cls, value, *, contract):
        require(isinstance(value, dict) and set(value) == {'schema_version', 'request', 'sha256'}
                and type(value['schema_version']) is int and value['schema_version'] == 1,
                'Retained executable image request identity is unavailable')
        request = value['request']
        require(isinstance(request, dict)
                and set(request) == {'schema_version', 'repository', 'workflow', 'inputs', 'subject'}
                and type(request['schema_version']) is int and request['schema_version'] == 1,
                'Retained executable image request fields are malformed')
        require(isinstance(request.get('subject'), dict), 'Retained image subject is unavailable')
        bound = cls.bind(request['repository'], request['inputs'], contract=contract,
                         signer_revision=request['subject'].get('signer_revision'))
        require(canonical(bound.identity(contract=contract)) == canonical(value),
                'Retained executable image request differs from its owning contract or digest')
        return bound

    def subject(self, *, contract):
        # Revalidation protects the immutable request bytes across callbacks;
        # it does not assert current source, approval or execution admission.
        return _subject(self.repository, self.inputs(), contract, self.signer_revision)

    def identity(self, *, contract):
        subject = self.subject(contract=contract)
        value = contract.request_identity(subject)
        require(value['repository'] == self.repository and value['workflow'] == contract.WORKFLOW
                and canonical(value['inputs']) == self.payload,
                'Owning image identity differs from the bound dispatch bytes')
        return {'schema_version': 1, 'request': value,
                'sha256': contract.request_sha256(subject)}

    def release_key(self, *, contract):
        subject = self.subject(contract=contract)
        return {'repository_id': subject['repository_id'], 'destination': subject['destination'],
                'release_tag': subject['release_tag']}
