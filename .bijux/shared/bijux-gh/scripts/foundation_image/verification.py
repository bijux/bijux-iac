"""Consume maintained signatures before admitting executable candidate evidence."""
from __future__ import annotations

import copy
from datetime import datetime
import hashlib
import os
from pathlib import Path
import re
import stat

from . import contracts, evidence

JOBS = ('image / prepare', 'image / build / linux-amd64', 'image / build / linux-arm64',
        'image / assemble', 'image / candidate origin', 'image / promote', 'image / release origin')
CANDIDATE_JOBS = frozenset(JOBS[:5])
ARTIFACT_FILES = {'context': 'context.tar', 'graph': 'graph.json', 'qualification': 'qualification.json',
                  'source_version': 'source_version.json', 'sbom': 'sbom.json', 'provenance': 'provenance.json'}
ORIGIN_FILES = frozenset({'candidate.json', 'candidate.sigstore.json', 'source-inputs.json'})


def require(condition, message):
    if not condition:
        raise ValueError(message)


def positive(value):
    return type(value) is int and value > 0


def capture(path, maximum):
    path = Path(path).absolute()
    require(path.resolve() == path and all(not parent.is_symlink() for parent in (path, *path.parents)),
            'Origin artifact paths must be ordinary without aliases')
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as stream:
        before = os.fstat(stream.fileno())
        require(stat.S_ISREG(before.st_mode) and before.st_nlink == 1 and 0 < before.st_size <= maximum,
                'Origin artifact requires bounded ordinary single-link bytes')
        body = stream.read(maximum + 1); after = os.fstat(stream.fileno())
    current = path.lstat(); fields = ('st_dev', 'st_ino', 'st_size', 'st_mtime_ns', 'st_ctime_ns', 'st_nlink')
    require(len(body) == before.st_size and len(body) <= maximum
            and all(getattr(before, key) == getattr(after, key) == getattr(current, key) for key in fields),
            'Origin artifact changed during its captured read')
    return path, body


def timestamp(value):
    require(isinstance(value, str), 'Successful candidate jobs require actual native timestamps')
    result = datetime.fromisoformat(value.replace('Z', '+00:00'))
    require(result.tzinfo is not None, 'Native candidate lifecycle must include its timezone')
    return result


def native_candidate(native, request, policy):
    """Interpret the complete current attempt, including explicit inapplicable jobs."""
    require(isinstance(native, dict) and all(isinstance(native.get(name), dict)
            for name in ('repository', 'run', 'attempt', 'jobs', 'checks')), 'Complete native candidate frame required')
    repository = native['repository']; run = native['run']; attempt = native['attempt']
    require(repository.get('full_name') == request['repository']
            and positive(repository.get('id')) and repository['id'] == request['repository_id']
            and repository.get('owner', {}).get('id') == request['owner_id']
            and repository.get('default_branch') == 'main' and repository.get('archived') is False
            and repository.get('disabled') is False, 'Candidate numeric repository or active source custody differs')
    require(positive(run.get('id')) and positive(run.get('run_attempt')) and positive(run.get('check_suite_id'))
            and run.get('repository', {}).get('id') == request['repository_id']
            and run.get('head_sha') == request['source_revision'] and run.get('head_branch') == 'main'
            and run.get('event') == 'workflow_dispatch' and run.get('path') == policy['root_path']
            and positive(run.get('workflow_id')) and run['workflow_id'] == policy['workflow_id']
            and run.get('status') == 'completed' and run.get('conclusion') == 'success',
            'Candidate actual manual workflow, source, successful run or attempt differs')
    if request['operation'] in {'bootstrap', 'promote'}:
        require(run['id'] == request['candidate_run'] and run['run_attempt'] == request['candidate_attempt'],
                'Candidate differs from the exact requested run and current attempt')
    require(all(positive(attempt.get(key)) for key in ('id', 'run_attempt', 'workflow_id', 'check_suite_id'))
            and all(attempt.get(key) == run.get(key) for key in
                ('id', 'run_attempt', 'head_sha', 'workflow_id', 'check_suite_id', 'event', 'path'))
            and attempt.get('status') == 'completed' and attempt.get('conclusion') == 'success',
            'Candidate latest attempt frame differs from the run')
    jobs = native['jobs']; checks = native['checks']
    require(type(jobs.get('total_count')) is int and jobs['total_count'] == len(JOBS)
            and isinstance(jobs.get('jobs'), list) and len(jobs['jobs']) == len(JOBS)
            and all(isinstance(row, dict) for row in jobs['jobs'])
            and {row.get('name') for row in jobs['jobs']} == set(JOBS)
            and all(positive(row.get('id')) for row in jobs['jobs'])
            and len({row['id'] for row in jobs['jobs']}) == len(JOBS),
            'Candidate complete seven-job population is missing, duplicated or unexpected')
    require(isinstance(checks.get('check_runs'), list) and type(checks.get('total_count')) is int
            and checks['total_count'] == len(checks['check_runs'])
            and all(isinstance(row, dict) and positive(row.get('id')) for row in checks['check_runs'])
            and len({row['id'] for row in checks['check_runs']}) == len(checks['check_runs']),
            'Candidate complete independent check census is unavailable')
    prefix = 'https://api.github.com/repos/' + request['repository'] + '/check-runs/'
    by_url = {}
    for row in checks['check_runs']:
        url = row.get('url')
        require(isinstance(url, str) and re.fullmatch(re.escape(prefix) + r'[1-9][0-9]*', url)
                and int(url[len(prefix):]) == row['id'] and url not in by_url
                and row.get('head_sha') == run['head_sha']
                and positive(row.get('check_suite', {}).get('id'))
                and row.get('check_suite', {}).get('id') == run['check_suite_id']
                and row.get('app', {}).get('id') == 15368 and row.get('app', {}).get('slug') == 'github-actions',
                'Candidate independent check URL, source, App or suite differs')
        by_url[url] = row
    observed = []; started = timestamp(attempt.get('run_started_at'))
    for row in jobs['jobs']:
        check = by_url.get(row.get('check_run_url')); applicable = row['name'] in CANDIDATE_JOBS
        require(positive(row.get('run_id')) and positive(row.get('run_attempt'))
                and row.get('run_id') == run['id'] and row.get('run_attempt') == run['run_attempt']
                and row.get('head_sha') == run['head_sha'] and isinstance(check, dict)
                and check.get('name') == row['name'] and check.get('status') == row.get('status')
                and check.get('conclusion') == row.get('conclusion')
                and row.get('status') == 'completed'
                and row.get('conclusion') == ('success' if applicable else 'skipped'),
                'Candidate physical job/check identity or applicable lifecycle differs')
        if applicable:
            created = timestamp(row.get('created_at')); began = timestamp(row.get('started_at'))
            ended = timestamp(row.get('completed_at'))
            require(created <= began <= ended and started <= began,
                    'Candidate successful job was projected from an earlier attempt or has invalid lifecycle')
        observed.append({'name': row['name'], 'job_id': row['id'], 'check_run_url': row['check_run_url'],
                         'status': 'passed' if applicable else 'inapplicable-skipped'})
    return sorted(observed, key=lambda row: row['name'])


def candidate(request, *, policy, native, evidence_files, origin_paths, expected_source_inputs,
              verify_origin, source_bytes, metadata, trusted_root, reobserve, parser=None):
    """Call the maintained verifier; metadata and saved success JSON are not authority.

    The caller supplies independently admitted policy/readers and an actual
    maintained attestation.verify callback. Its bounded full-frame reobserver
    also owns current protected-main membership and highest-attempt observation.
    Supporting source-input bytes are compared independently, never called signed.
    """
    request = copy.deepcopy(request); policy = copy.deepcopy(policy)
    contracts.request_identity(request)
    owned = contracts.profile(request['repository'], request['repository_id'], request['owner_id'])
    require(isinstance(policy, dict) and callable(verify_origin) and callable(reobserve),
            'Independent source policy and live maintained verification callbacks required')
    require(policy.get('repository') == request['repository'] and policy.get('repository_id') == request['repository_id']
            and policy.get('owner_id') == request['owner_id'] and policy.get('root_path') == owned['workflow']
            and policy.get('source_ref') == 'refs/heads/main' and policy.get('role') == 'existing-main'
            and policy.get('context_source_revision') == request['source_revision']
            and policy.get('signer_mode') == 'inline-root'
            and policy.get('signer_repository') == request['repository']
            and policy.get('signer_repository_id') == request['repository_id']
            and policy.get('signer_owner_id') == request['owner_id']
            and policy.get('signer_path') == policy['root_path']
            and policy.get('signer_revision') == request['source_revision']
            and policy.get('signer_sha256') == policy.get('root_sha256')
            and policy.get('signer_job_name') == 'image / candidate origin',
            'Candidate cannot substitute root, inline signer, namespace or accepted source policy')
    tested = policy.get('tested_source')
    require(isinstance(tested, dict) and all(tested.get(key) == request[field] for key, field in
            (('repository', 'repository'), ('repository_id', 'repository_id'), ('owner_id', 'owner_id'),
             ('revision', 'source_revision'))), 'Independent exact candidate checkout contract required')
    initial = copy.deepcopy(native); observed = native_candidate(initial, request, policy)
    require(isinstance(evidence_files, dict) and set(evidence_files) == {'candidate.json', *ARTIFACT_FILES.values()}
            and all(isinstance(body, bytes) and 0 < len(body) <= contracts.MAX_LAYOUT_BYTES for body in evidence_files.values())
            and sum(map(len, evidence_files.values())) <= contracts.MAX_LAYOUT_BYTES,
            'Candidate artifact requires its exact bounded seven-file population')
    files = dict(evidence_files); value = evidence.decode(files['candidate.json'])
    require(evidence.canonical(value) == files['candidate.json'], 'Candidate subject bytes must be canonical semantic JSON')
    require(isinstance(origin_paths, dict) and set(origin_paths) == ORIGIN_FILES,
            'Candidate origin artifact requires its exact three-file population')
    captured = {name: capture(path, 16 * 1024 * 1024 if name == 'candidate.sigstore.json'
                              else contracts.MAX_EVIDENCE_BYTES) for name, path in origin_paths.items()}
    require(len({path for path, _ in captured.values()}) == len(ORIGIN_FILES)
            and len({path.parent for path, _ in captured.values()}) == 1
            and all(path.name == name for name, (path, _) in captured.items()),
            'Origin files must retain their exact distinct artifact names in one directory')
    require(captured['candidate.json'][1] == files['candidate.json'],
            'Signed candidate subject bytes differ from the independently retained evidence artifact')
    supporting = evidence.decode(captured['source-inputs.json'][1])
    require(isinstance(expected_source_inputs, dict) and 0 < len(expected_source_inputs) <= 4096,
            'Independent complete source-input census required')
    expected = copy.deepcopy(expected_source_inputs)
    for name, digest in expected.items():
        contracts.relative_file(name)
        require(isinstance(digest, str) and re.fullmatch(r'[a-f0-9]{64}', digest), 'Independent source-input digest differs')
    require(evidence.equal(supporting, {'schema_version': 1, 'source_revision': request['source_revision'],
                                      'files': expected}),
            'Supporting source-input census differs from independent accepted-source observation')
    observations = []
    def fresh():
        current = reobserve()
        require(current == initial, 'Candidate current source, highest attempt or native population changed')
        native_candidate(current, request, policy); observations.append(True)
        return {key: current[key] for key in ('run', 'jobs', 'checks')}
    origin = verify_origin(captured['candidate.json'][0], captured['candidate.sigstore.json'][0], policy,
        run=initial['run'], jobs=initial['jobs'], checks=initial['checks'], metadata=metadata,
        source_bytes=source_bytes, trusted_root=trusted_root, reobserve=fresh, parser=parser)
    signer = next(row for row in initial['jobs']['jobs'] if row['name'] == 'image / candidate origin')
    require(len(observations) >= 2 and isinstance(origin, dict) and origin.get('status') == 'verified'
            and origin.get('subject_sha256') == hashlib.sha256(files['candidate.json']).hexdigest()
            and origin.get('repository_id') == request['repository_id'] and origin.get('owner_id') == request['owner_id']
            and origin.get('closure', {}).get('status') == 'verified'
            and origin.get('context_source', {}).get('revision') == request['source_revision']
            and origin.get('context_source', {}).get('ref') == 'refs/heads/main'
            and origin.get('root_source', {}).get('revision') == request['source_revision']
            and origin.get('root_source', {}).get('path') == policy['root_path']
            and origin.get('signer', {}).get('repository') == request['repository']
            and origin.get('signer', {}).get('revision') == request['source_revision']
            and origin.get('signer', {}).get('path') == policy['root_path']
            and origin.get('signer', {}).get('job_id') == signer['id']
            and origin.get('signer', {}).get('check_run_url') == signer['check_run_url']
            and origin.get('execution', {}).get('run_id') == initial['run']['id']
            and origin.get('execution', {}).get('attempt') == initial['run']['run_attempt']
            and origin.get('execution', {}).get('event') == 'workflow_dispatch'
            and origin.get('execution', {}).get('native_head_sha') == request['source_revision']
            and origin.get('tested_source', {}).get('revision') == request['source_revision']
            and origin.get('tested_source', {}).get('repository') == request['repository']
            and origin.get('tested_source', {}).get('repository_id') == request['repository_id']
            and origin.get('tested_source', {}).get('owner_id') == request['owner_id']
            and origin.get('tested_source', {}).get('relationship') == 'accepted-executed-root-checkout-contract',
            'Candidate requires fresh maintained signature, source closure and exact final signer verification')
    for name, (path, body) in captured.items():
        require(capture(path, 16 * 1024 * 1024)[1] == body, 'Candidate origin artifact changed after verification')
    require(evidence.equal(expected_source_inputs, expected), 'Independent source-input census changed during verification')
    payload = {key: files[name] for key, name in ARTIFACT_FILES.items()}
    for key, name in ARTIFACT_FILES.items():
        require(value.get('artifacts', {}).get(key, {}).get('path') == name,
                'Candidate evidence descriptor differs from the actual fixed artifact filename')
    producer = {'kind': 'github-actions', 'repository': request['repository'],
        'repository_id': request['repository_id'], 'owner_id': request['owner_id'],
        'source_revision': request['source_revision'], 'workflow': owned['workflow'],
        'revision': request['source_revision'], 'run_id': initial['run']['id'],
        'attempt': initial['run']['run_attempt'], 'app_id': 15368,
        'event': initial['run']['event'], 'ref': 'refs/heads/main'}
    validated = evidence.candidate(value, request=request, expected_producer=producer, files=payload)
    return {'schema_version': 1, 'status': 'verified-candidate', 'candidate': validated,
            'origin': origin, 'producer': producer, 'native_jobs': observed,
            'request_sha256': contracts.request_sha256(request),
            'source_inputs_scope': 'independently-compared-supporting-census; not a signed subject',
            'publication_authorization': False}
