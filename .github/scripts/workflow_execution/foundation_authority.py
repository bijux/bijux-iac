"""Closed foundation authority candidates; declarations never activate provider writers."""
from __future__ import annotations

import copy
import hashlib
import json
import re
from pathlib import Path

FOUNDATIONS = {'bijux-std': (1212849789, 88948041, 88949531),
               'bijux-iac': (1223469411, 88949971, 88950131)}
PROFILES = ('gitlab-owned', 'github-qualification', 'frozen', 'github-owned')


def contract_schema(name: str) -> dict:
    """Versioned fixed identities and capabilities admitted by this contract."""
    if name not in FOUNDATIONS:
        raise ValueError('foundation authority is restricted to bijux-std and bijux-iac')
    github, gitlab, personal = FOUNDATIONS[name]
    native = ['policy / github', 'policy / pr approval', 'std / standard', 'std / report']
    if name == 'bijux-iac':
        native += ['iac / contracts', 'iac / plan', 'iac / governance']
    profiles = {}
    for profile in PROFILES:
        owner = 'none' if profile == 'frozen' else 'github' if profile == 'github-owned' else 'gitlab'
        profiles[profile] = {
            'development_owner': owner, 'integration_writer': owner, 'publication_writer': owner,
            'github_execution': 'prospective' if profile == 'github-owned' else
                                'projection-only' if profile == 'github-qualification' else 'disabled',
            'required_contexts': native if profile == 'github-owned' else
                                 ['gitlab / validation'] if owner == 'gitlab' else [],
            'candidate_contexts': native if profile == 'github-qualification' else [],
            'canonical_gitlab_execution': 'owner' if owner == 'gitlab' else 'prohibited',
            'personal_gitlab_execution': 'prohibited',
        }
    def workflow(owner, path, events, contexts):
        return {'owner': owner, 'path': path, 'events': events, 'app_id': 15368,
                'source_path': ('.github/standards/workflow-sources/bijux-std.yml' if path.endswith('/bijux-std.yml')
                                else 'shared/bijux-gh/workflows/' + path.rsplit('/', 1)[1]
                                if owner == 'bijux/bijux-std' else path),
                'source_ref': 'exact-accepted-std-sha' if owner == 'bijux/bijux-std' else 'qualified-accepted-repository-sha',
                'contexts': contexts, 'qualification': 'unverified'}
    workflows = {
        'policy': workflow('bijux/bijux-std', '.github/workflows/github-policy.yml',
                           ['pull_request', 'merge_group'], ['policy / github']),
        'approval': workflow('bijux/bijux-std', '.github/workflows/pr-approval-policy.yml',
                             ['pull_request_target', 'pull_request_review'], ['policy / pr approval']),
        'standard': workflow('bijux/bijux-std', '.github/workflows/bijux-std.yml',
                             ['workflow_dispatch', 'pull_request', 'merge_group'], ['std / standard', 'std / report']),
    }
    if name == 'bijux-iac':
        workflows['infrastructure'] = workflow('bijux/bijux-iac', '.github/workflows/github-governance-plan.yml',
                                               ['pull_request', 'workflow_dispatch'], native[4:])
    return {
        'schema': 1, 'default_profile': 'gitlab-owned',
        'identities': {
            'github': {'host': 'github.com', 'path': 'bijux/' + name, 'id': github,
                       'execution_provider': 'github-actions', 'role': 'publication-mirror-until-qualified-handover'},
            'gitlab': {'host': 'gitlab.com', 'path': 'bijux-oss/' + name, 'id': gitlab,
                       'execution_provider': 'gitlab-ci', 'role': 'development-owner-until-qualified-handover'},
            'personal_gitlab': {'host': 'gitlab.com', 'path': 'bijux/' + name, 'id': personal,
                                'execution_provider': 'none', 'role': 'nonexecuting-historical-mirror'},
        },
        'profiles': profiles, 'workflows': workflows,
        'current_publication_app': {'id': 5768636, 'context': 'gitlab / validation'},
        'source_requirements': {
            'repository': 'bijux/bijux-std', 'host': 'github.com', 'revision': 'full-lowercase-commit-sha',
            'acceptance': 'independently-fetched-clean-accepted-merge', 'contract_digest': 'sha256-canonical-json',
            'accepted_merge_evidence': ['accepted-main-head', 'normal-merge-parents', 'qualified-owner-review',
                                        'latest-required-checks-at-exact-head'],
            'transport_is_authority': False, 'published_snapshot_is_development_authority': False,
        },
        'handover_requirements': {
            'frozen_interval': 'zero-integration-and-publication-writers',
            'evidence': ['qualified-review', 'qualified-producers', 'provider-before-images', 'provider-readback',
                         'protected-cutover-and-rollback', 'controller-continuity'],
            'foundation_predecessor': 'bijux-std' if name == 'bijux-iac' else None,
            'gitlab_publisher_requires_actions_disabled': True,
            'rollback': 'fresh-qualified-evidence-through-frozen-interval',
            'historical_identities': 'retain-projects-refs-tags-protections-and-review-evidence',
        },
    }


def _exact(actual, expected, label):
    """Require complete objects and exact JSON types, including integer versus boolean."""
    if type(actual) is not type(expected):
        raise ValueError(f'{label} has an incompatible type')
    if isinstance(expected, dict):
        if set(actual) != set(expected):
            raise ValueError(f'{label} requires exactly its versioned fields')
        for key, value in expected.items():
            _exact(actual[key], value, f'{label}.{key}')
    elif isinstance(expected, list):
        if len(actual) != len(expected):
            raise ValueError(f'{label} has incompatible membership')
        for item, value in zip(actual, expected):
            _exact(item, value, label)
    elif actual != expected:
        raise ValueError(f'{label} differs from the admitted foundation contract')


def validate_authority(repository: dict) -> dict | None:
    if 'foundation_authority' not in repository:
        return None
    expected = contract_schema(repository.get('name'))
    _exact(repository['foundation_authority'], expected, 'foundation_authority')
    if repository['name'] == 'bijux-iac' and repository.get('standard_capabilities') != ['common', 'gitlab']:
        raise ValueError('bijux-iac must retain common and gitlab runtime capabilities')
    return copy.deepcopy(repository['foundation_authority'])


def canonical_json(value) -> bytes:
    return (json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + '\n').encode()


def candidate(repository: dict, profile: str, source_sha: str) -> dict:
    contract = validate_authority(repository)
    if contract is None or profile not in PROFILES:
        raise ValueError('candidate requires a declared foundation and a known profile')
    if not isinstance(source_sha, str) or not re.fullmatch('[0-9a-f]{40}', source_sha):
        raise ValueError('candidate source requires a full lowercase Git SHA')
    return {'schema': 1, 'claim': 'candidate-only', 'repository': repository['name'], 'profile': profile,
            'activated': False, 'provider_writes': 0, 'required_contexts_applied': [],
            'contract_source': {'host': 'github.com', 'repository': 'bijux/bijux-std', 'sha': source_sha,
                                'acceptance': 'unverified-candidate-requires-independent-accepted-source-admission',
                                'schema': contract['schema'],
                                'sha256': hashlib.sha256(canonical_json(contract)).hexdigest()},
            'identities': contract['identities'], 'prospective_profile': contract['profiles'][profile],
            'workflows': contract['workflows'], 'prerequisites': contract['handover_requirements']}


def preview_files(source_root: Path, manifest: dict, repository: str, profile: str, source_sha: str) -> dict[str, bytes]:
    """Capture the owning source and all default projections without touching consumers."""
    from .canonical_sources import owning_scripts, capture_sources, read_owned
    from .verification import expected_projection, expected_file_modes
    if manifest != json.loads(read_owned(source_root, '.github/standards/repo-config.manifest.json')):
        raise ValueError('candidate preview requires the complete owning source manifest')
    _, renderer = owning_scripts(source_root)
    entries = manifest['repositories']
    receipt = renderer.prepare_foundation_candidate(repository, manifest, profile, source_sha)
    files = {}
    members = [entry['name'] for entry in entries]
    if len(members) != len(set(members)):
        raise ValueError('candidate preview requires a distinct repository roster')
    receipt['unchanged_repositories'] = sorted(set(members) - {repository})
    receipt['default_projection'] = {}
    receipt['file_modes'] = {'candidate.json': False}
    for name in members:
        prepared, absent = expected_projection(source_root, source_root / 'artifacts/preview-targets' / name, name)
        modes = expected_file_modes(source_root, name, prepared)
        receipt.setdefault('absent_paths', {})[name] = sorted(absent)
        receipt['default_projection'][name] = {
            path: None if body is None else hashlib.sha256(body).hexdigest() for path, body in sorted(prepared.items())}
        for relative, body in prepared.items():
            if body is not None:
                destination = f'repositories/{name}/{relative}'
                files[destination] = body
                receipt['file_modes'][destination] = modes[relative]
    snapshots = capture_sources(source_root)
    source_manifest = json.loads(snapshots['.github/standards/workflow-sources/source-manifest.json'])
    # Capture the independent complete source population, not just matching generated outputs.
    for relative in source_manifest['inputs']:
        files['source/' + relative] = read_owned(source_root, relative)
        receipt['file_modes']['source/' + relative] = source_manifest['input_structure'][relative]['executable']
    files.update({'source/' + relative: body for relative, body in snapshots.items()})
    receipt['file_modes'].update({'source/' + relative: False for relative in snapshots})
    files['candidate.json'] = canonical_json(receipt)
    return files


def verify_preview(source_root: Path, target: Path, manifest: dict, repository: str, profile: str, source_sha: str) -> dict:
    from .canonical_sources import read_owned
    expected = preview_files(source_root, manifest, repository, profile, source_sha)
    actual = {path.relative_to(target).as_posix() for path in target.rglob('*') if path.is_file() or path.is_symlink()}
    if actual != set(expected):
        raise ValueError('candidate preview membership differs from the owning source')
    modes = json.loads(expected['candidate.json'])['file_modes']
    for relative, body in expected.items():
        if (read_owned(target, relative) != body
                or bool((target / relative).stat().st_mode & 0o111) != modes[relative]):
            raise ValueError(f'candidate preview differs from the owning source: {relative}')
    if preview_files(source_root, manifest, repository, profile, source_sha) != expected:
        raise ValueError('candidate source changed during verification')
    return {'claim': 'candidate-only', 'repository': repository, 'verified_files': len(expected), 'provider_writes': 0}
