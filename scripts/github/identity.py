"""Bind provider responses to the declared immutable repository identities."""
from __future__ import annotations

from scripts.inventory.authority import GITHUB_IDENTITIES


def require_repository_identity(name: str, observed: object) -> dict:
    if not isinstance(name, str) or name not in GITHUB_IDENTITIES:
        raise ValueError('repository is outside the declared identity roster')
    expected = {'id': GITHUB_IDENTITIES[name], 'full_name': 'bijux/' + name, 'default_branch': 'main'}
    if not isinstance(observed, dict) or any(type(observed.get(key)) is not type(value)
                                            or observed.get(key) != value for key, value in expected.items()):
        raise ValueError(name + ': repository identity/default branch could not be verified')
    return expected
