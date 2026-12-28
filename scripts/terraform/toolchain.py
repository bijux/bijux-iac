"""Reconcile owned Terraform pins with the initialized CLI's selected provider."""
from __future__ import annotations

import json
from pathlib import Path
import re

from scripts.io.source import source_bytes
from scripts.standards.source import require
from scripts.terraform import installer

ADDRESS = 'registry.terraform.io/integrations/github'
VERSION = r'[0-9]+\.[0-9]+\.[0-9]+'


def text(path: Path) -> str:
    # These two repository-owned HCL files have a closed pin-only grammar.
    # Unsupported structure refuses rather than being partially interpreted.
    return re.sub(r'(?m)^\s*#.*$', '', source_bytes(path).decode('utf-8'))


def declared(root: Path) -> dict[str, str]:
    body = source_bytes(root / 'scripts/terraform/cli-release.json')
    require(len(body) <= 16 * 1024, 'Terraform release metadata is unbounded')
    release = installer.validate_release(json.loads(body, object_pairs_hook=installer.unique))
    module = root / 'infra/github/repository-rulesets'
    pins = re.fullmatch(
        r'\s*terraform\s*\{\s*required_version\s*=\s*"=\s*(' + VERSION + r')"\s*'
        r'required_providers\s*\{\s*github\s*=\s*\{\s*source\s*=\s*"integrations/github"\s*'
        r'version\s*=\s*"=\s*(' + VERSION + r')"\s*\}\s*\}\s*\}\s*', text(module / 'versions.tf'))
    require(pins is not None, 'Owned Terraform version and provider pins are unavailable or unsupported')
    lock = re.fullmatch(
        r'\s*provider\s*"' + re.escape(ADDRESS) + r'"\s*\{\s*version\s*=\s*"(' + VERSION + r')"\s*'
        r'constraints\s*=\s*"(?:=\s*)?(' + VERSION + r')"\s*hashes\s*=\s*\[(.*?)\]\s*\}\s*',
        text(module / '.terraform.lock.hcl'), re.DOTALL)
    require(lock is not None, 'Owned GitHub provider lock is unavailable or unsupported')
    try:
        hashes = json.loads('[' + lock[3].strip().removesuffix(',') + ']')
    except ValueError:
        raise ValueError('Owned GitHub provider lock hashes are malformed') from None
    require(isinstance(hashes, list) and hashes and all(isinstance(value, str) for value in hashes)
            and len(set(hashes)) == len(hashes), 'Complete distinct provider lock hashes are required')
    require(pins[1] == release['version'] and pins[2] == lock[1] == lock[2],
            'Terraform installer, HCL and provider lock versions disagree')
    return {'terraform': release['version'], 'github_provider': lock[1]}


def require_cli(value: dict, expected: dict[str, str]) -> None:
    require(isinstance(value, dict) and value.get('terraform_version') == expected['terraform'],
            'Actual Terraform CLI version differs from its reviewed installer and HCL pins')


def observed(value: dict, expected: dict[str, str]) -> dict[str, str]:
    require_cli(value, expected)
    providers = value.get('provider_selections')
    require(providers == {ADDRESS: expected['github_provider']},
            'Actual initialized GitHub provider differs from its HCL and lock pins')
    return {'terraform': value['terraform_version'], 'github_provider': providers[ADDRESS]}
