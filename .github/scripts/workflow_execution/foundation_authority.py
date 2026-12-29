"""Closed foundation authority candidates; declarations never activate provider writers."""
from __future__ import annotations

import copy
import hashlib
import json
import re
from pathlib import Path

FOUNDATIONS = {'bijux-std': (1212849789, 88948041, 88949531),
               'bijux-iac': (1223469411, 88949971, 88950131)}
LEGACY_PROFILES = ('gitlab-owned', 'github-qualification', 'frozen', 'github-owned')
PROFILES = (*LEGACY_PROFILES, 'github-validation')


def legacy_contract_schema(name: str) -> dict:
    """Preserve the exact schema-1 projection for retained inputs and proof replay."""
    if name not in FOUNDATIONS:
        raise ValueError('foundation authority is restricted to bijux-std and bijux-iac')
    github, gitlab, personal = FOUNDATIONS[name]
    native = ['policy / github', 'policy / pr approval', 'std / standard', 'std / report']
    if name == 'bijux-iac':
        native += ['iac / contracts', 'iac / plan', 'iac / governance']
    profiles = {}
    for profile in LEGACY_PROFILES:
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


def contract_schema(name: str, schema: int = 3) -> dict:
    """Prospective native producers remain distinct from writer activation."""
    contract = legacy_contract_schema(name)
    if type(schema) is not int or schema not in (1, 2, 3):
        raise ValueError('foundation authority supports schema 1, 2 or 3')
    if schema == 1:
        return contract
    contract['schema'] = 2
    native = ['policy / github', 'policy / pr approval', 'std / standard', 'std / report']
    if name == 'bijux-std':
        native += ['std / origin / execution origin', 'policy / origin / execution origin']
        declarations = {
            'standard': ('bijux/bijux-std', '.github/workflows/bijux-std.yml',
                         ['workflow_dispatch', 'pull_request', 'merge_group'],
                         ['policy / github', 'std / standard', 'std / report', 'std / origin / execution origin'],
                         'shared/bijux-gh/ci/compose.py', 'exact-accepted-std-sha'),
            'approval': ('bijux/bijux-std', '.github/workflows/review-decision.yml',
                         ['pull_request_target', 'pull_request_review'],
                         ['policy / pr approval', 'policy / origin / execution origin'],
                         'shared/bijux-gh/policy/render_approval.py', 'exact-accepted-std-sha'),
        }
        bindings = {
            'standards': ('.github/workflows/bijux-std.yml', '.github/workflows/producer-signing.yml',
                          'std / origin / execution origin', 'qualified-accepted-std-signer-sha'),
            'review': ('.github/workflows/review-decision.yml', '.github/workflows/producer-signing.yml',
                       'policy / origin / execution origin', 'qualified-accepted-std-signer-sha'),
        }
        workflows = {}
    else:
        native += ['iac / contracts', 'iac / plan', 'iac / governance',
                   'iac / origin / execution origin', 'common / origin / execution origin',
                   'review / origin / execution origin']
        declarations = {
            'common': ('bijux/bijux-iac', '.github/workflows/infrastructure-common.yml',
                       ['pull_request', 'workflow_dispatch'],
                       ['policy / github', 'std / standard', 'std / report', 'common / origin / execution origin'],
                       '.github/workflows/infrastructure-common.yml', 'qualified-accepted-repository-sha'),
            'review': ('bijux/bijux-iac', '.github/workflows/review-decision.yml',
                       ['pull_request_target', 'pull_request_review'],
                       ['policy / pr approval', 'review / origin / execution origin'],
                       '.github/workflows/review-decision.yml', 'qualified-accepted-repository-sha'),
            'infrastructure': ('bijux/bijux-iac', '.github/workflows/github-governance-plan.yml',
                               ['pull_request', 'workflow_dispatch'],
                               ['iac / contracts', 'iac / plan', 'iac / governance', 'iac / origin / execution origin'],
                               '.github/workflows/github-governance-plan.yml', 'qualified-accepted-repository-sha'),
        }
        bindings = {
            'common': ('.github/workflows/infrastructure-common.yml', '.github/workflows/common-origin.yml',
                       'common / origin / execution origin', 'qualified-accepted-repository-signer-sha'),
            'review': ('.github/workflows/review-decision.yml', '.github/workflows/review-origin.yml',
                       'review / origin / execution origin', 'qualified-accepted-repository-signer-sha'),
            'infrastructure': ('.github/workflows/github-governance-plan.yml', '.github/workflows/infrastructure-origin.yml',
                               'iac / origin / execution origin', 'qualified-accepted-repository-signer-sha'),
        }
        workflows = {}
    for key, (owner, path, events, contexts, source_path, source_ref) in declarations.items():
        workflows[key] = {'owner': owner, 'path': path, 'events': events, 'app_id': 15368,
                          'source_path': source_path, 'source_ref': source_ref,
                          'contexts': contexts, 'qualification': 'unverified'}
    contract['workflows'] = workflows
    contract['profiles']['github-qualification']['candidate_contexts'] = native
    contract['profiles']['github-owned']['required_contexts'] = native
    contract['profiles']['github-validation'] = {
        'development_owner': 'none', 'integration_writer': 'none', 'publication_writer': 'none',
        'github_execution': 'read-only', 'required_contexts': [], 'candidate_contexts': native,
        'canonical_gitlab_execution': 'prohibited', 'personal_gitlab_execution': 'prohibited',
    }
    github = contract['identities']['github']
    contract['producer_bindings'] = {
        'schema': 1, 'repository': github['path'], 'repository_id': github['id'], 'owner_id': 222414480,
        'app_id': 15368, 'qualification': 'unverified', 'writer_grants': False,
        'roles': {role: {'root': root, 'callee_repository': github['path'], 'callee': callee,
                         'callee_source_ref': source_ref, 'signer_context': context}
                  for role, (root, callee, context, source_ref) in bindings.items()},
        'acceptance': ['maintained-authenticated-origin', 'complete-accepted-root-callee-action-closure',
                       'current-source-run-attempt', 'complete-native-job-check-populations',
                       'original-complete-case-or-review-inputs', 'final-successful-signer'],
    }
    contract['handover_requirements'].update({
        'read_only_validation': 'zero-writers-retained-history-custody-and-source-bound-quarantined-roots',
        'activation': 'refuse-unqualified-production-producers-or-unverified-closure',
    })
    if schema == 3:
        contract['schema'] = 3
        contract['default_profile'] = 'github-owned'
        contract['identities']['github']['role'] = 'development-and-integration-owner'
        contract['identities']['gitlab']['role'] = 'nonexecuting-historical-source'
        contract['historical_publication_app'] = contract.pop('current_publication_app')
        contract['profiles']['github-owned']['publication_writer'] = 'none'
        contract['publication'] = {
            'desired_owner': 'github', 'active_writer': 'none',
            'activation': 'separate-qualified-publication-control',
        }
        contract['validation_bootstrap'] = {
            'source': 'https://github.com/bijux/bijux-std.git',
            'runtime': 'shared/bijux-ci/bijux_ci/runtime',
            'gitlab': 'historical-replay-only',
            'provider_settings': 'independent-live-readback-required',
        }
    return contract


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
    declared = repository['foundation_authority']
    if not isinstance(declared, dict):
        raise ValueError('foundation_authority must be an object')
    expected = contract_schema(repository.get('name'), declared.get('schema'))
    _exact(repository['foundation_authority'], expected, 'foundation_authority')
    if repository['name'] == 'bijux-iac' and repository.get('standard_capabilities') != ['common', 'gitlab']:
        raise ValueError('bijux-iac requires common and explicit historical gitlab adapter capabilities')
    return copy.deepcopy(repository['foundation_authority'])


def canonical_json(value) -> bytes:
    return (json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + '\n').encode()


def candidate(repository: dict, profile: str, source_sha: str) -> dict:
    contract = validate_authority(repository)
    if contract is None or profile not in contract['profiles']:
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
