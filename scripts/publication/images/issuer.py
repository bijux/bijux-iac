"""Retain only public claim subjects and their independently captured source inputs."""
from __future__ import annotations

import os
from pathlib import Path
import re
import stat

from scripts.execution.receipts import sync_directory
from scripts.publication.credentials import require
from scripts.publication.github.claim_reads import accepted_inputs, fresh_directory
from scripts.publication.images import claims
from scripts.publication.images.request import canonical


def outputs(environment, values):
    temporary = Path(environment.get('RUNNER_TEMP', '')).absolute()
    destination = Path(environment.get('GITHUB_OUTPUT', '')).absolute()
    require(bool(environment.get('RUNNER_TEMP')) and bool(environment.get('GITHUB_OUTPUT'))
            and temporary.resolve() == temporary and destination.resolve() == destination
            and destination.parent == temporary / '_runner_file_commands'
            and re.fullmatch(r'set_output_[a-fA-F0-9-]{36}', destination.name)
            and destination.is_file() and destination.stat().st_nlink == 1,
            'Claim outputs require the actual ordinary owning GitHub step command file')
    require(all(re.fullmatch(r'[a-z_]+', key) and isinstance(value, str) and value
                and not any(char in value for char in '\n\r\0') for key, value in values.items()),
            'Claim step outputs must be fixed names and unambiguous single-line identities')
    descriptor = os.open(destination, os.O_WRONLY | os.O_APPEND | os.O_NOFOLLOW)
    with os.fdopen(descriptor, 'w') as stream:
        opened = os.fstat(stream.fileno()); current = destination.stat()
        require(stat.S_ISREG(opened.st_mode) and opened.st_nlink == 1 and opened.st_uid == os.getuid()
                and (opened.st_dev, opened.st_ino) == (current.st_dev, current.st_ino),
                'Claim step command file changed during its ordinary open')
        for key, value in values.items(): stream.write(key + '=' + value + '\n')
        stream.flush(); os.fsync(stream.fileno())


def emit(root, image, claim, *, contract, environment):
    """Run only after durable reservation, actual dispatch and retained acknowledgment.

    This writes no attestation, provider artifact or approval. The accepted native
    workflow separately signs these exact subject bytes, uploads the three public
    members and must complete successfully before a publisher can use the claim.
    """
    root = Path(root).absolute()
    require(isinstance(claim, dict) and set(claim) == claims.FIELDS,
            'Complete source-owned claim subject required')
    native = claims.controller(claim['controller'])
    require(environment.get('GITHUB_SHA') == native['source_revision']
            and environment.get('GITHUB_RUN_ID') == str(native['run_id'])
            and environment.get('GITHUB_RUN_ATTEMPT') == str(native['attempt'])
            and environment.get('GITHUB_JOB') == 'execution',
            'Claim emission differs from the actual source-owned controller step')
    expected = claims.create(image, contract=contract, controller_identity=native,
        publisher_identity=claim['publisher'], issued_at=claim['issued_at'], expires_at=claim['expires_at'])
    require(canonical(claim) == canonical(expected), 'Claim subject differs from its closed owning data contract')
    require(claim['request'] == image.identity(contract=contract)['request']
            and claim['request_sha256'] == image.identity(contract=contract)['sha256']
            and claim['intent_sha256'] == claims.intent(image, contract)['sha256'],
            'Claim emission cannot change its durably admitted image request or intent')
    files = accepted_inputs(root, native['source_revision'])
    folder = fresh_directory(root / 'artifacts/publication/claims' / claim['request_sha256'])
    values = {'claim.json': claim, 'source-inputs.json': {'schema_version': 1,
        'source_revision': native['source_revision'], 'files': files}}
    for name, value in values.items():
        descriptor = os.open(folder / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(descriptor, 'wb') as stream:
            stream.write(canonical(value) + b'\n'); stream.flush(); os.fsync(stream.fileno())
    sync_directory(folder); sync_directory(folder.parent)
    outputs(environment, {'claim_directory': str(folder),
        'claim_artifact': claims.artifact_name(image, contract=contract),
        'claim_sha': claims.digest(claim)})
    return {'artifact_name': claims.artifact_name(image, contract=contract), 'directory': str(folder),
            'claim_sha256': claims.digest(claim), 'signature': 'not-created', 'provider_upload': 'not-performed'}
