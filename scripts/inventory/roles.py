"""Keep family membership separate from the authority allowed to write policy."""

from __future__ import annotations

from scripts.inventory.repositories import FAMILY_REPOSITORIES
from scripts.inventory.authority import GITLAB_PROJECTS

GITLAB_DEVELOPMENT_REPOSITORIES = frozenset(GITLAB_PROJECTS)


def github_development_inventory(inventory: dict, *, transition=None) -> dict:
    """Project legacy resources without mutating the complete capability family."""
    if transition is not None:
        from scripts.inventory.foundation_transition import require_view
        selected = require_view(transition).repositories(inventory)
    else:
        selected = set(FAMILY_REPOSITORIES) - GITLAB_DEVELOPMENT_REPOSITORIES
    return {
        **inventory,
        "repositories": [
            row
            for row in inventory["repositories"]
            if row["name"] in selected
        ],
    }


def require_github_development_repository(name: str, *, transition=None) -> None:
    if transition is not None:
        from scripts.inventory.foundation_transition import require_view
        require_view(transition)
        if name in GITLAB_DEVELOPMENT_REPOSITORIES:
            raise ValueError("prospective foundation authority cannot grant a governance writer; qualify activation first")
    if name in GITLAB_DEVELOPMENT_REPOSITORIES:
        raise ValueError(
            f"{name}: GitLab-owned mirror cannot use legacy GitHub governance"
        )
    if name not in FAMILY_REPOSITORIES:
        raise ValueError("repository is outside the governed family")
