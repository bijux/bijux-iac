"""Consume a controller claim through maintained origin and complete native facts."""
from __future__ import annotations

import copy
import hashlib
from pathlib import Path
import re

from scripts.io.json import strict_json
from scripts.io.source import source_bytes as capture
from scripts.publication.credentials import require
from scripts.publication.images import claims
from scripts.publication.images.request import canonical

JOBS = ('publication / admission', 'publication / control')
FILES = frozenset({'claim.json', 'claim.sigstore.json', 'source-inputs.json'})


def native_controller(frame, policy, *, population):
    require(isinstance(frame, dict) and all(isinstance(frame.get(key), dict)
            for key in ('repository', 'run', 'attempt', 'jobs', 'checks')),
            'Complete current native controller frame required')
    repository = frame['repository']; run = frame['run']; attempt = frame['attempt']
    require(repository.get('full_name') == claims.CONTROLLER['repository']
            and type(repository.get('id')) is int and repository['id'] == claims.CONTROLLER['repository_id']
            and type(repository.get('owner', {}).get('id')) is int
            and repository['owner']['id'] == claims.CONTROLLER['owner_id']
            and repository.get('default_branch') == 'main' and repository.get('private') is False
            and repository.get('archived') is False and repository.get('disabled') is False,
            'Controller actual numeric ownership or active public repository differs')
    require(run.get('repository', {}).get('id') == claims.CONTROLLER['repository_id']
            and claims.positive(run.get('id')) and claims.positive(run.get('run_attempt'))
            and run.get('head_sha') == policy.get('context_source_revision')
            and run.get('head_branch') == 'main' and run.get('event') == 'workflow_dispatch'
            and run.get('path') == claims.CONTROLLER['workflow']
            and claims.positive(run.get('workflow_id')) and run['workflow_id'] == policy.get('workflow_id')
            and run.get('status') == 'completed' and run.get('conclusion') == 'success'
            and run.get('actor', {}).get('id') == claims.CONTROLLER['owner_id']
            and run.get('triggering_actor', {}).get('id') == claims.CONTROLLER['owner_id']
            and all(attempt.get(key) == run.get(key) for key in
                    ('id', 'run_attempt', 'head_sha', 'workflow_id', 'check_suite_id', 'event', 'path',
                     'status', 'conclusion')),
            'Controller manual main, owner, successful workflow or current attempt differs')
    require(callable(population), 'Maintained native population observer required')
    observed = population({name: {'frontend': False, 'timeout_seconds': 600} for name in JOBS}, frame)
    require(len(observed) == len(JOBS) and all(row['status'] == 'passed' for row in observed),
            'Complete successful controller job/check population required')
    signer = next(row for row in observed if row['owner'] == JOBS[-1])
    return claims.controller({**claims.CONTROLLER, 'source_revision': run['head_sha'],
        'run_id': run['id'], 'attempt': run['run_attempt'], 'job_id': signer['job_id']})


def verify(image, *, contract, policy, native, paths, expected_source_inputs, expected_publisher,
           population, verify_origin, source_bytes, metadata, trusted_root, reobserve, now,
           purpose='copy', verify_promotion=None, verify_pre_copy=None, verify_bootstrap=None,
           verify_mapping_repair=None, parser=None):
    """The caller owns installed source policy and live bounded provider readers.

    Signatures are always interpreted by the accepted maintained verifier. The
    sidecar is independently compared supporting data, not an authenticated
    statement merely because it shares an artifact with the signed claim.
    """
    policy = copy.deepcopy(policy); initial = copy.deepcopy(native)
    require(isinstance(policy, dict) and callable(verify_origin) and callable(reobserve)
            and callable(now), 'Independent installed source policy and live proof capabilities required')
    claims.revision(policy.get('context_source_revision'))
    require(all(policy.get(key) == value for key, value in {
        'repository': claims.CONTROLLER['repository'], 'repository_id': claims.CONTROLLER['repository_id'],
        'owner_id': claims.CONTROLLER['owner_id'], 'root_path': claims.CONTROLLER['workflow'],
        'source_ref': 'refs/heads/main', 'role': 'existing-main', 'signer_mode': 'inline-root',
        'signer_repository': claims.CONTROLLER['repository'],
        'signer_repository_id': claims.CONTROLLER['repository_id'],
        'signer_owner_id': claims.CONTROLLER['owner_id'], 'signer_path': claims.CONTROLLER['workflow'],
        'signer_revision': policy['context_source_revision'], 'signer_job_name': JOBS[-1]}.items())
        and policy.get('signer_sha256') == policy.get('root_sha256'),
        'Claim cannot substitute installed controller source, inline signer or accepted-main policy')
    tested = {key: contract_claim for key, contract_claim in (
        ('repository', claims.CONTROLLER['repository']), ('repository_id', claims.CONTROLLER['repository_id']),
        ('owner_id', claims.CONTROLLER['owner_id']), ('revision', policy['context_source_revision']))}
    require(policy.get('tested_source') == tested,
            'Claim verification requires the exact independently installed controller checkout contract')
    controller = native_controller(initial, policy, population=population)
    require(isinstance(paths, dict) and set(paths) == FILES, 'Claim artifact requires exactly three retained members')
    paths = {name: Path(path).absolute() for name, path in paths.items()}
    require(len(set(paths.values())) == len(FILES) and len({path.parent for path in paths.values()}) == 1
            and all(path.name == name for name, path in paths.items()),
            'Claim artifact members must retain their exact distinct physical names')
    files = {name: capture(path) for name, path in paths.items()}
    require(all(0 < len(body) <= (16 * 1024 * 1024 if name == 'claim.sigstore.json' else 1024 * 1024)
                for name, body in files.items()), 'Claim artifact exceeds its retained byte bound')
    value = strict_json(files['claim.json'])
    require(files['claim.json'] == canonical(value) + b'\n', 'Signed claim must retain canonical newline JSON bytes')
    require(isinstance(expected_source_inputs, dict) and 0 < len(expected_source_inputs) <= 4096,
            'Independent complete controller source input census required')
    inputs = copy.deepcopy(expected_source_inputs)
    from scripts.execution.inputs import selected
    for name, digest in inputs.items():
        require(selected(name) and isinstance(digest, str) and re.fullmatch(r'[a-f0-9]{64}', digest),
                'Independent controller source input identity differs')
    require(strict_json(files['source-inputs.json']) == {'schema_version': 1,
        'source_revision': policy['context_source_revision'], 'files': inputs},
        'Claim supporting source inputs differ from independently accepted controller bytes')
    calls = []
    def fresh():
        frame = reobserve()
        require(frame == initial, 'Controller source, highest attempt or full native population changed')
        native_controller(frame, policy, population=population); calls.append(True)
        return {key: frame[key] for key in ('run', 'jobs', 'checks')}
    origin = verify_origin(paths['claim.json'], paths['claim.sigstore.json'], policy,
        run=initial['run'], jobs=initial['jobs'], checks=initial['checks'], metadata=metadata,
        source_bytes=source_bytes, trusted_root=trusted_root, reobserve=fresh, parser=parser)
    require(len(calls) >= 2 and isinstance(origin, dict) and origin.get('status') == 'verified'
            and origin.get('subject_sha256') == hashlib.sha256(files['claim.json']).hexdigest()
            and origin.get('repository_id') == controller['repository_id']
            and origin.get('owner_id') == controller['owner_id']
            and origin.get('execution', {}).get('run_id') == controller['run_id']
            and origin.get('execution', {}).get('attempt') == controller['attempt']
            and origin.get('execution', {}).get('event') == 'workflow_dispatch'
            and origin.get('context_source', {}) == {'revision': controller['source_revision'], 'ref': 'refs/heads/main'}
            and origin.get('root_source', {}).get('revision') == controller['source_revision']
            and origin.get('root_source', {}).get('path') == controller['workflow']
            and origin.get('signer', {}).get('repository') == controller['repository']
            and origin.get('signer', {}).get('revision') == controller['source_revision']
            and origin.get('signer', {}).get('path') == controller['workflow']
            and origin.get('signer', {}).get('job_id') == controller['job_id']
            and all(origin.get('tested_source', {}).get(key) == body for key, body in tested.items())
            and origin.get('tested_source', {}).get('relationship') == 'accepted-executed-root-checkout-contract'
            and origin.get('closure', {}).get('status') == 'verified',
            'Maintained origin does not bind this actual successful controller and complete source closure')
    for name, path in paths.items():
        require(capture(path) == files[name], 'Retained claim artifact changed during maintained verification')
    repair_reports = []
    def observe_repair(expected):
        require(callable(verify_mapping_repair), 'Mapping repair requires its owning live observation')
        observed = verify_mapping_repair(expected)
        repair_reports.append(copy.deepcopy(observed))
        return observed
    claim = claims.validate(value, image=image, contract=contract, expected_controller=controller,
        expected_publisher=expected_publisher, now=now(), purpose=purpose,
        verify_promotion=verify_promotion, verify_pre_copy=verify_pre_copy, verify_bootstrap=verify_bootstrap,
        verify_mapping_repair=observe_repair if purpose == 'mapping-repair' else None)
    result = {'status': 'verified', 'request_sha256': claim['request_sha256'], 'purpose': purpose,
        'claim_sha256': claims.digest(claim),
        'controller_revision': controller['source_revision'], 'publisher_run_id': expected_publisher['run_id'],
        'publisher_attempt': expected_publisher['attempt'], 'claim': claim, 'origin': origin,
        'supporting_source_inputs': 'independently-compared; not a signed subject', 'writer_grants': False}
    if purpose == 'mapping-repair':
        from scripts.publication.images.mapping_recovery import report
        require(len(repair_reports) == 1, 'Maintained claim omitted its live mapping repair observation')
        result['repair'] = report(repair_reports[0],
            image.subject(contract=contract), claim['request_sha256'])
    return result
