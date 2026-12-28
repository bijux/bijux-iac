#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import subprocess

from scripts.inventory.roles import require_github_development_repository
from scripts.inventory.repositories import validated_inventory, validate_owner


def apply_settings(owner: str, name: str, settings: dict[str, object]) -> None:
    """Retain the public boundary without exposing a standalone settings writer."""
    validate_owner(owner)
    require_github_development_repository(name)
    raise ValueError("standalone repository settings writes are unsupported; governed application also refuses settings drift")


def plan(owner: str = "bijux") -> dict:
    """Observe current development roles without reading or applying a receipt."""
    validate_owner(owner)
    from scripts.execution.application import settings_plan
    from scripts.github.audit import compare_settings

    inventory = validated_inventory()
    observed = settings_plan(inventory, require_complete=False)
    unavailable = False
    drift = False
    for name, row in observed.items():
        expected_visible = {key: value for key, value in row['after'].items() if key in row['before']}
        row['drift'] = compare_settings(name, expected_visible, row['before'])
        drift = drift or bool(row['drift'])
        unavailable = unavailable or bool(row.get('unavailable_to_reader'))
    return {'schema': 1, 'owner': owner, 'status': 'unavailable' if unavailable else 'drift' if drift else 'matched',
            'repositories': observed, 'family_repository_count': len(inventory['repositories']),
            'excluded_current_authority': sorted(row['name'] for row in inventory['repositories'] if row['name'] not in observed),
            'remote_writes': False, 'application_ready': False, 'settings_writes_supported': False}


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Read-only GitHub repository settings plan/check; settings application is unsupported",
    )
    parser.add_argument("operation", choices=("plan", "check"), nargs="?", default="plan")
    parser.add_argument("--owner", default="bijux", help="GitHub organization owner")
    args = parser.parse_args(arguments)

    validate_owner(args.owner)
    try:
        result = plan(args.owner)
        code = 2 if result['status'] == 'unavailable' else 1 if args.operation == 'check' and result['status'] == 'drift' else 0
    except (ValueError, OSError, subprocess.CalledProcessError, SystemExit) as error:
        result = {'schema': 1, 'status': 'blocked', 'error': str(error), 'remote_writes': False,
                  'application_ready': False, 'settings_writes_supported': False}
        code = 2
    print(json.dumps(result, indent=2, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
