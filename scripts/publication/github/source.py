"""Consume accepted Std proof APIs without learning trust from publication candidates."""
from __future__ import annotations

import copy
import hashlib
from pathlib import Path

from scripts.inventory.authority import GITHUB_IDENTITIES
from scripts.io.json import strict_json
from scripts.standards.ci import load_ci as owning_modules
from scripts.publication.credentials import require
from scripts.publication.native import acquire_std_source, commit_id, ordinary, positive


def source_policy(root, name):
    document = strict_json(ordinary(Path(root) / 'inventory/publication-source-proofs.json').read_bytes())
    require(isinstance(document, dict) and set(document) == {'schema', 'profiles'}
            and type(document['schema']) is int and document['schema'] == 1
            and isinstance(document['profiles'], dict) and set(document['profiles']) == {'bijux-std', 'bijux-iac'},
            'Publication source policy must explicitly account for both foundations')
    return document['profiles'][name]


def source_provider(root, name):
    profile = source_policy(root, name)
    if profile is None:
        return 'gitlab'
    require(isinstance(profile, dict) and profile.get('current_provider') in {'gitlab', 'frozen', 'github'},
            'Source provider ownership is unavailable')
    return profile['current_provider']


def trusted_policy(root, name):
    profile = source_policy(root, name)
    require(isinstance(profile, dict) and profile.get('admission') == 'independently-qualified-production',
            'Production GitHub publication proof policy is unavailable; qualification and installation are required')
    policy = profile.get('policy')
    require(profile.get('current_provider') == 'github' and isinstance(policy, dict) and policy.get('repository') == 'bijux/' + name
            and policy.get('repository_id') == GITHUB_IDENTITIES[name]
            and policy.get('owner_id') == 222414480 and policy.get('role') == 'existing-main'
            and policy.get('source_ref') == 'refs/heads/main',
            'Production proof cannot borrow isolated repository ownership or event policy')
    return copy.deepcopy(profile)


def production_owners(value):
    """Require the owning source's complete physical family and essential duties."""
    required = {'policy / github': 'github-policy', 'std / contract discovery': 'discovery',
                'std / input plan': 'plan', 'std / standard': 'standard',
                'std / contracts': 'contracts', 'std / report': 'report'}
    require(isinstance(value, dict) and len(required) <= len(value) <= 512
            and all(isinstance(name, str) and isinstance(row, dict) and row.get('frontend') is False
                    for name, row in value.items())
            and all(name in value and value[name].get('operation') == operation
                    for name, operation in required.items()),
            'Owning production Std workloads must include their complete GitHub policy family')
    return value


def verify_family(root, name, commit, run_id, attempt, profile, *, api, source_bytes, metadata,
                  modules=None, parser=None):
    """The caller owns admitted immutable policy and bounded fixed-origin readers.

    Signature, certificate, complete closure and family interpretation remain in
    the exact accepted Std modules. Neither a saved verifier JSON nor a successful
    run can replace the maintained verifier call below.
    """
    require(name == 'bijux-std', 'GitHub IaC validation requires its separately qualified owning evidence contract')
    commit_id(commit)
    require(positive(run_id) and positive(attempt), 'Exact GitHub source run and attempt are required')
    checkout, attestation, family, artifacts, _ = modules or owning_modules(root)
    policy = copy.deepcopy(profile['policy'])
    require(policy.get('repository') == 'bijux/' + name and policy.get('repository_id') == GITHUB_IDENTITIES[name]
            and policy.get('owner_id') == 222414480 and policy.get('role') == 'existing-main'
            and policy.get('source_ref') == 'refs/heads/main', 'Publication requires its production source policy')
    policy['context_source_revision'] = commit
    policy['tested_source'] = {'repository': 'bijux/' + name, 'repository_id': GITHUB_IDENTITIES[name],
                              'owner_id': 222414480, 'revision': commit}
    initial = api.snapshot(run_id)
    require(initial['run'].get('run_attempt') == attempt and initial['run'].get('head_sha') == commit
            and initial['run'].get('head_branch') == 'main'
            and initial['run'].get('event') in {'push', 'workflow_dispatch'},
            'Current source role, accepted main or highest attempt differs')

    def current():
        require(api.request('/commits/main').get('sha') == commit, 'Publication source main changed')
        rows = api.pages('/actions/workflows/' + str(policy['workflow_id']) + '/runs', 'workflow_runs')['workflow_runs']
        matching = [row for row in rows if row.get('head_sha') == commit
                    and row.get('head_branch') == 'main' and row.get('event') in {'push', 'workflow_dispatch'}]
        require(matching and max(matching, key=lambda row: (row['run_number'], row['id']))['id'] == run_id,
                'A newer complete source role execution supersedes this request')
    current()
    listing = api.pages('/actions/runs/' + str(run_id) + '/artifacts', 'artifacts')['artifacts']
    artifact_name = 'native-origin-' + str(run_id) + '-' + str(attempt)
    selected = [row for row in listing if row.get('name') == artifact_name]
    require(len(selected) == 1, 'Exact source proof artifact is missing or ambiguous')
    meta, body = api.artifact(selected[0]['id'], run=initial['run'], name=artifact_name, observed_metadata=selected[0])
    archive = artifacts.archive_members(body, allowed_members={'subject.json', 'attestation.sigstore.json', 'source-inputs.json'},
                                        reserve=api.reserve_expansion)
    directory = Path(root) / 'artifacts/publication/proofs' / name / (str(run_id) + '-' + str(attempt))
    require(not any(path.is_symlink() for path in (directory, *directory.parents)), 'Source proof storage must be ordinary')
    directory.mkdir(parents=True, exist_ok=True)
    for filename in ('subject.json', 'attestation.sigstore.json'):
        target = directory / filename
        require(not target.exists() or target.is_file() and target.stat().st_nlink == 1, 'Source proof storage is unsafe')
        target.write_bytes(archive['files'][filename])
    baseline = {key: initial[key] for key in ('run', 'jobs', 'checks')}
    observations = 0
    def reobserve():
        nonlocal observations
        observations += 1
        if observations == 1:
            return baseline
        current()
        fresh = api.snapshot(run_id)
        return {key: fresh[key] for key in ('run', 'jobs', 'checks')}
    trust = ordinary(Path(root) / profile['trusted_root'])
    require(trust.resolve().is_relative_to(Path(root).resolve()), 'Trust root must belong to accepted IaC source')
    origin = attestation.verify(directory / 'subject.json', directory / 'attestation.sigstore.json', policy,
        run=initial['run'], jobs=initial['jobs'], checks=initial['checks'], metadata=metadata,
        source_bytes=source_bytes, trusted_root=trust, reobserve=reobserve, parser=parser)
    tested = acquire_std_source(root, commit)
    expected = production_owners(family.native_owners(tested, include_github_policy=True))
    result = family.completed(archive['files']['subject.json'], expected, initial, verified_origin=origin)
    return {'status': 'admitted', 'scope': 'source', 'provider': 'github', 'repository': 'bijux/' + name,
            'commit': commit, 'run_id': run_id, 'attempt': attempt, 'artifact_id': meta['id'],
            'artifact_sha256': hashlib.sha256(body).hexdigest(), 'evidence': result, 'observation': api.observation()}


def admit_source(root, name, commit, run_id, attempt):
    profile = trusted_policy(root, name)
    from scripts.publication.github.reads import source_readers
    modules = owning_modules(root)
    api, sources, metadata = source_readers(root, profile, modules[-1])
    return verify_family(root, name, commit, run_id, attempt, profile,
                         api=api, source_bytes=sources, metadata=metadata, modules=modules)
