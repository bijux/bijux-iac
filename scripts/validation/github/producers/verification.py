"""Consume only independently admitted common/review execution proof through maintained verification."""
import hashlib
from scripts.standards.source import require
from scripts.validation.github.execution import same

def verify(root, profile, run_id, attempt, *, api, source_bytes, metadata, config,
           modules, complete, parser=None):
    """Consume an independently admitted root/callee policy through maintained verification."""
    from pathlib import Path
    from scripts.io.json import strict_json
    from scripts.standards.source import ordinary
    _, attestation, family, artifacts, _ = modules
    policy = profile['policy']; expected = config['execution']
    require(profile.get('admission') == expected['mode']
            and policy.get('root_path') == config['root_path']
            and policy.get('repository') == expected['repository']
            and policy.get('repository_id') == expected['repository_id']
            and policy.get('owner_id') == expected['owner_id']
            and policy.get('signer_job_name') == config['signer']
            and policy.get('signer_path') == config['callee_path']
            and policy.get('signer_repository') == expected['repository']
            and policy.get('role') in ({'review-decision'} if config['role'] == 'review'
                                     else {'accepted-pull-request', 'existing-main'}),
            'Independent root, callee and numeric execution policy are required')
    initial = api.snapshot(run_id); run = initial['run']
    require(run.get('run_attempt') == attempt and run.get('status') == 'completed'
            and run.get('conclusion') == 'success', 'Current complete producer attempt did not succeed')

    def current():
        rows = api.pages('/actions/workflows/' + str(policy['workflow_id']) + '/runs', 'workflow_runs')['workflow_runs']
        matching = [row for row in rows if row.get('head_sha') == run.get('head_sha')
                    and row.get('event') == run.get('event') and row.get('head_branch') == run.get('head_branch')]
        require(matching and max(matching, key=lambda row: (row['run_number'], row['id']))['id'] == run_id,
                'A newer producer execution supersedes this proof, including failed attempts')
        if policy['role'] == 'existing-main':
            require(api.request('/commits/main').get('sha') == run.get('head_sha'), 'Current producer main changed')
        else:
            source_ref = policy.get('source_ref', '').split('/')
            if policy['role'] == 'accepted-pull-request':
                require(len(source_ref) == 4 and source_ref[:2] == ['refs', 'pull']
                        and source_ref[2].isdecimal() and source_ref[3] == 'merge',
                        'Actual independently admitted PR merge ref is required')
                number = int(source_ref[2])
            else:
                number = profile.get('pull_request')
                require(type(number) is int and number > 0, 'Independent current review PR identity required')
            pull = api.request('/pulls/' + str(number))
            require(pull.get('state') == 'open' and pull.get('head', {}).get('sha') == run.get('head_sha')
                    and pull.get('head', {}).get('repo', {}).get('id') == expected['repository_id']
                    and pull.get('base', {}).get('repo', {}).get('id') == expected['repository_id'],
                    'Current producer pull request attachment changed')
            if policy['role'] == 'accepted-pull-request' or policy['source_ref'] == 'refs/pull/' + str(number) + '/merge':
                commit = api.request('/git/commits/' + policy['context_source_revision'])
                require([row.get('sha') for row in commit.get('parents', [])]
                        == [pull.get('base', {}).get('sha'), run.get('head_sha')],
                        'Current PR tested merge relationship changed')
            else:
                require(policy['source_ref'] == 'refs/heads/main'
                        and pull.get('base', {}).get('sha') == policy['context_source_revision']
                        == api.request('/commits/main').get('sha'), 'Current trusted review base changed')
    current()
    prefix = 'iac-' + config['role'] + '-origin'
    name = prefix + '-' + str(run_id) + '-' + str(attempt)
    inventory = api.pages('/actions/runs/' + str(run_id) + '/artifacts', 'artifacts')['artifacts']
    rows = [row for row in inventory if row.get('name') == name]
    require(len(rows) == 1, 'Exact current public origin artifact is missing or duplicated')
    artifact, body = api.artifact(rows[0]['id'], run=run, name=name, observed_metadata=rows[0])
    members = artifacts.archive_members(body, allowed_members={'subject.json', 'source-inputs.json', 'attestation.sigstore.json'},
                                        reserve=api.reserve_expansion)
    directory = Path(root) / 'artifacts/native-producers' / config['role'] / 'verification' / (str(run_id) + '-' + str(attempt))
    require(not any(path.is_symlink() for path in (directory, *directory.parents)), 'Public proof storage must be ordinary')
    directory.mkdir(parents=True, exist_ok=True)
    for member, data in members['files'].items():
        destination = directory / member
        require(not destination.is_symlink(), 'Public proof storage has an alias')
        if destination.exists():
            require(ordinary(destination).stat().st_nlink == 1 and destination.read_bytes() == data,
                    'Previously retained public proof differs or has an alias')
        else:
            with destination.open('xb') as stream: stream.write(data)
    baseline = {key: initial[key] for key in ('run', 'jobs', 'checks')}; observations = 0

    def reobserve():
        nonlocal observations
        observations += 1
        if observations == 1: return baseline
        current(); fresh = api.snapshot(run_id)
        return {key: fresh[key] for key in baseline}
    origin = attestation.verify(directory / 'subject.json', directory / 'attestation.sigstore.json', policy,
        run=run, jobs=initial['jobs'], checks=initial['checks'], metadata=metadata, source_bytes=source_bytes,
        trusted_root=ordinary(profile['trusted_root']), reobserve=reobserve, parser=parser)
    subject = strict_json(members['files']['subject.json']); sidecar = members['files']['source-inputs.json']
    require(strict_json(sidecar) == subject.get('source_inputs')
            and hashlib.sha256(sidecar).hexdigest() == subject.get('source_inputs_sha256'),
            'Authenticated collector source inventory differs from its sidecar')
    result = complete(members['files']['subject.json'], initial, origin, config, population=family.population)
    current()
    require(same(api.snapshot(run_id), initial), 'Producer changed after maintained verification')
    return {**result, 'artifact_id': artifact['id'], 'observation': api.observation()}
