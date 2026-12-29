"""Owned Std native roots; projection never enables execution or grants a writer."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re

STANDARD = '.github/workflows/bijux-std.yml'
REVIEW = '.github/workflows/review-decision.yml'
SIGNER = '.github/workflows/producer-signing.yml'
ACCEPTED_SIGNER = '.github/standards/workflow-sources/accepted-producer-signing.yml'
LEGACY_REVIEW = '.github/workflows/pr-approval-policy.yml'
LEGACY_POLICY = '.github/workflows/github-policy.yml'


def validate(repository: dict) -> dict | None:
    if 'native_workflows' not in repository:
        return None
    value = repository['native_workflows']
    if (repository.get('name') != 'bijux-std' or not isinstance(value, dict)
            or set(value) != {'schema', 'signer_revision', 'signer_sha256'}
            or type(value['schema']) is not int or value['schema'] != 1
            or not isinstance(value['signer_revision'], str) or not re.fullmatch('[0-9a-f]{40}', value['signer_revision'])
            or not isinstance(value['signer_sha256'], str) or not re.fullmatch('[0-9a-f]{64}', value['signer_sha256'])):
        raise ValueError('native_workflows requires the closed Std schema and an immutable signer revision/hash')
    owned = repository.get('repository_owned_workflows', [])
    if (not isinstance(owned, list) or not all(isinstance(path, str) for path in owned)
            or len(owned) != len(set(owned)) or not {SIGNER, REVIEW}.issubset(owned)):
        raise ValueError('Std native roots require their explicit owned signer and review sources')
    if {'pr-approval-policy','github-policy'} & set(repository.get('workflow_allowlist', [])):
        raise ValueError('Std native family replaces both standalone legacy policy runtimes')
    authority = repository.get('foundation_authority', {})
    if authority.get('schema') not in (2, 3):
        raise ValueError('Std native roots require the versioned native authority contract')
    return value


def prepare(source_root: Path, repository: dict, policy: dict) -> dict[str, bytes]:
    configuration = validate(repository)
    if configuration is None:
        return {}
    from .canonical_sources import read_owned
    from .source_loading import load_script
    from .yaml_io import parse_workflow
    from .events import project_automatic_events
    from .dependency_prs import project_dependency_pull_requests
    body = read_owned(source_root, ACCEPTED_SIGNER)
    if hashlib.sha256(body).hexdigest() != configuration['signer_sha256']:
        raise ValueError('Std signer bytes differ from the declared immutable callee')
    composer = load_script(source_root / 'shared/bijux-gh/ci/compose.py', 'bijux_owned_native_composer')
    review = load_script(source_root / 'shared/bijux-gh/policy/render_approval.py', 'bijux_owned_review_renderer')
    arguments = {'signer_repository': 'bijux/bijux-std', 'signer_revision': configuration['signer_revision']}
    documents = {STANDARD: composer.compose(**arguments,include_github_policy=True),
                 REVIEW: parse_workflow(review.render(**arguments).encode(), REVIEW)}
    result = {}
    for path, document in documents.items():
        identity = Path(path).stem
        document = project_automatic_events(identity, document, policy)
        document = project_dependency_pull_requests(identity, document, policy)
        result[path] = (json.dumps(document, indent=2, allow_nan=False) + '\n').encode()
    return result
