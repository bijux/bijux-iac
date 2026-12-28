"""Bind prospective foundation authority to its exact source-owned contract."""
from __future__ import annotations

import argparse
import copy
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re

from scripts.inventory.authority import GITLAB_PROJECTS, PERSONAL_MIRRORS, require_keys
from scripts.inventory.repositories import ROOT, FAMILY_REPOSITORIES, unique_keys
from scripts.io.json import MAX_JSON_BYTES, strict_json

PATH = ROOT / 'inventory/foundation-transition.json'
FOUNDATIONS = tuple(GITLAB_PROJECTS)


def canonical(value) -> bytes:
    return (json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + '\n').encode()


def load_transition(path: Path = PATH) -> dict:
    if path.is_symlink() or not path.is_file():
        raise ValueError('foundation transition requires an ordinary owned inventory')
    with path.open('rb') as stream:
        return strict_json(stream.read(MAX_JSON_BYTES + 1))


def contracts() -> tuple[str, dict]:
    from scripts.inventory.publication import workflow_policy
    owner = workflow_policy().foundation_authority
    pin = (ROOT / '.github/standards/bijux-std.sha').read_text().strip()
    if not re.fullmatch('[0-9a-f]{40}', pin):
        raise ValueError('foundation transition requires an exact standard revision')
    manifest = json.loads((ROOT / '.github/standards/repo-config.manifest.json').read_bytes(), object_pairs_hook=unique_keys)
    entries = manifest.get('repositories')
    if (not isinstance(entries, list) or not all(isinstance(row, dict) for row in entries) or len(entries) != len(FAMILY_REPOSITORIES)
            or {row.get('name') for row in entries} != set(FAMILY_REPOSITORIES)):
        raise ValueError('foundation transition requires the complete accepted standard roster')
    result = {}
    for name in FOUNDATIONS:
        result[name] = owner.validate_authority(next(row for row in entries if row['name'] == name))
        if result[name] is None:
            raise ValueError('foundation transition requires the source-owned authority contract')
    return pin, result


@dataclass(frozen=True)
class FoundationTransition:
    """An immutable declaration for read-only projection, never an application grant."""
    document: bytes

    def data(self) -> dict:
        return json.loads(self.document, object_pairs_hook=unique_keys)

    def row(self, name: str) -> dict:
        return next(row for row in self.data()['repositories'] if row['name'] == name)

    def profile(self, name: str) -> dict:
        _, owned = contracts()
        return copy.deepcopy(owned[name]['profiles'][self.row(name)['desired']])

    def repositories(self, inventory: dict) -> set[str]:
        names = [row['name'] for row in inventory['repositories']]
        if len(names) != len(FAMILY_REPOSITORIES) or set(names) != set(FAMILY_REPOSITORIES):
            raise ValueError('staged projection requires the complete independent family roster')
        selected = set(names) - set(FOUNDATIONS)
        for name in FOUNDATIONS:
            row = self.row(name)
            # Freezing an existing GitHub owner must retain its resource custody.
            if row['desired'] == 'github-owned' or (row['desired'] in {'frozen', 'github-validation'} and row['activated']['profile'] == 'github-owned'):
                selected.add(name)
        return selected

    def receipt(self) -> dict:
        data = self.data()
        return {**data, 'claim': 'prospective-authority', 'application_ready': False,
                'provider_writes': 0, 'sha256': hashlib.sha256(self.document).hexdigest()}


def transition_view(document: dict | None = None, *, expected_generation: int | None = None) -> FoundationTransition:
    document = load_transition() if document is None else document
    require_keys('foundation transition', document, {'schema', 'generation', 'standard', 'repositories'})
    if type(document['schema']) is not int or document['schema'] != 1:
        raise ValueError('foundation transition schema must be 1')
    generation = document['generation']
    if type(generation) is not int or generation < 1 or generation > 2**53 - 1:
        raise ValueError('foundation transition generation must be a positive bounded integer')
    if expected_generation is not None and (type(expected_generation) is not int or generation != expected_generation):
        raise ValueError('foundation transition generation changed; repeat planning')
    pin, owned = contracts()
    if document['standard'] != {'repository': 'bijux/bijux-std', 'sha': pin}:
        raise ValueError('foundation transition standard differs from the exact selected source')
    rows = document['repositories']
    if not isinstance(rows, list) or len(rows) != 2:
        raise ValueError('foundation transition requires exactly both foundations')
    if [row.get('name') if isinstance(row, dict) else None for row in rows] != list(FOUNDATIONS):
        raise ValueError('foundation transition membership/order differs')
    for row in rows:
        require_keys('foundation transition repository', row,
                     {'name', 'contract_sha256', 'desired', 'observed', 'activated', 'retained_project_ids'})
        name = row['name']; contract = owned[name]
        if row['contract_sha256'] != hashlib.sha256(canonical(contract)).hexdigest():
            raise ValueError('foundation transition contract digest differs from its owner')
        if (row['retained_project_ids'] != [GITLAB_PROJECTS[name], PERSONAL_MIRRORS[name]]
                or any(type(value) is not int for value in row['retained_project_ids'])):
            raise ValueError('foundation transition must retain exact canonical and personal project identities')
        if not isinstance(row['desired'], str) or row['desired'] not in contract['profiles']:
            raise ValueError('foundation transition desired profile is unknown')
        activated = row['activated']
        require_keys('declared activation', activated, {'profile', 'generation'})
        if (not isinstance(activated['profile'], str) or activated['profile'] not in contract['profiles'] or type(activated['generation']) is not int
                or not 0 <= activated['generation'] <= generation
                or activated['generation'] == 0 and activated['profile'] != 'gitlab-owned'):
            raise ValueError('foundation transition activation generation/profile is invalid')
        observation = row['observed']
        require_keys('declared observation', observation, {'status', 'profile', 'generation'})
        if observation['status'] == 'unavailable':
            if observation['profile'] is not None or observation['generation'] is not None:
                raise ValueError('unavailable authority observation cannot assert a match')
        elif isinstance(observation['status'], str) and observation['status'] in {'matched', 'drift'}:
            if (not isinstance(observation['profile'], str) or observation['profile'] not in contract['profiles'] or type(observation['generation']) is not int
                    or not 0 <= observation['generation'] <= generation):
                raise ValueError('declared authority observation generation/profile is invalid')
        else:
            raise ValueError('declared authority observation status is unknown')
    if rows[1]['desired'] == 'github-owned' and rows[0]['desired'] != 'github-owned':
        raise ValueError('IaC GitHub authority requires its Std predecessor')
    if rows[1]['activated']['profile'] == 'github-owned' and rows[0]['activated']['profile'] != 'github-owned':
        raise ValueError('IaC activated authority requires its Std predecessor')
    return FoundationTransition(canonical(document))


def require_view(view: FoundationTransition) -> FoundationTransition:
    if type(view) is not FoundationTransition:
        raise ValueError('staged authority requires a validated immutable declaration')
    verified = transition_view(view.data(), expected_generation=load_transition()['generation'])
    if verified.document != view.document:
        raise ValueError('staged authority declaration changed')
    return verified


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    choices = ['gitlab-owned', 'github-qualification', 'github-validation', 'frozen', 'github-owned']
    parser.add_argument('--std-profile', choices=choices)
    parser.add_argument('--iac-profile', choices=choices)
    parser.add_argument('--output', type=Path, help='write a new prospective declaration under repository artifacts')
    parser.add_argument('--refresh-source', action='store_true', help='refresh exact source bindings without changing profile declarations')
    arguments = parser.parse_args()
    document = load_transition()
    if arguments.refresh_source:
        if arguments.std_profile or arguments.iac_profile:
            parser.error('source refresh cannot change profile selection')
        pin, owned = contracts()
        document['standard'] = {'repository': 'bijux/bijux-std', 'sha': pin}
        for row in document['repositories']:
            row['contract_sha256'] = hashlib.sha256(canonical(owned[row['name']])).hexdigest()
        view = transition_view(document)
        PATH.write_bytes(view.document)
    else:
        for name, profile in [('bijux-std', arguments.std_profile), ('bijux-iac', arguments.iac_profile)]:
            if profile:
                next(row for row in document['repositories'] if row['name'] == name)['desired'] = profile
        view = transition_view(document)
    if arguments.output:
        output = arguments.output.absolute()
        if (output.resolve() != output or not output.is_relative_to(ROOT / 'artifacts')
                or arguments.refresh_source):
            parser.error('prospective output must be a new ordinary artifact, separate from source refresh')
        output.parent.mkdir(parents=True, exist_ok=True)
        with output.open('xb') as stream: stream.write(view.document)
    print(canonical(view.receipt()).decode(), end='')


if __name__ == '__main__': main()
