"""Keep the typed image contract separate from retained product publisher inputs."""
from __future__ import annotations

from dataclasses import dataclass
import re

from scripts.io.json import strict_json
from scripts.publication.credentials import require
from scripts.publication.images.claims import publisher_revision
from scripts.publication.images.request import ImageRequest

FIELD = 'PUBLICATION_FOUNDATION_IMAGE_REQUEST'


def native_number(value):
    require(isinstance(value, str) and re.fullmatch(r'[1-9][0-9]{0,19}', value),
            'Image source proof requires an explicit canonical GitHub run and attempt')
    return int(value)


@dataclass(frozen=True)
class ControlRequest:
    operation: str
    image: ImageRequest
    source_run_id: int
    source_run_attempt: int

    @classmethod
    def from_environment(cls, environment, *, contract, signer_revision=None):
        operation = environment.get('PUBLICATION_OPERATION', 'preflight')
        require(operation in {'verify-credential', 'preflight', 'dispatch'},
                'Explicit image controller operation is unsupported')
        require(environment.get('PUBLICATION_TARGET_WORKFLOW') == contract.WORKFLOW,
                'Image control requires its distinct source-owned publisher workflow')
        raw = environment.get(FIELD, '')
        require(isinstance(raw, str) and 0 < len(raw.encode()) <= 16384,
                'Complete bounded owning image input JSON required')
        repository = environment.get('PUBLICATION_TARGET_REPOSITORY', '')
        inputs = strict_json(raw, max_bytes=16384)
        require(isinstance(inputs, dict), 'Explicit owning image dispatch inputs are required')
        image = ImageRequest.bind(repository, inputs, contract=contract,
            signer_revision=signer_revision if inputs.get('operation') == 'repair-mapping' else None)
        subject = image.subject(contract=contract)
        require(subject['operation'] in {'bootstrap', 'promote', 'repair-mapping'},
                'Image candidates use the separate read-only producer; protected control admits only digest bootstrap, promotion or mapping repair')
        require(environment.get('PUBLICATION_TARGET_COMMIT') == publisher_revision(subject)
                and environment.get('PUBLICATION_TARGET_TAG') == subject['release_tag']
                and not environment.get('PUBLICATION_TARGET_CANDIDATE_RUN')
                and not environment.get('PUBLICATION_TARGET_PIPELINE_ID'),
                'Image inputs cannot contradict target source/version or borrow a product/GitLab evidence field')
        return cls(operation, image,
            native_number(environment.get('PUBLICATION_TARGET_RUN_ID', '')),
            native_number(environment.get('PUBLICATION_TARGET_RUN_ATTEMPT', '')))
