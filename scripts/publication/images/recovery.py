"""Authenticate historical publishers without renewing their copy authority."""
from __future__ import annotations

import copy
import hashlib
import time

from scripts.execution import inputs
from scripts.governance.transition.github.proof_transport import Sources
from scripts.io.json import strict_json
from scripts.publication.credentials import ACTOR, ACTOR_ID, require
from scripts.publication.github import claim_reads
from scripts.publication.images import claims, publisher, verification
from scripts.publication.images.request import ImageRequest, canonical
from scripts.standards.source import git

# The signed input cannot select the trusted historical controller revision.
CONTROLLER_REVISION = '45abfe6700a117cf26a38fcf19f44deb0a4184f6'


def failed_publisher(frame, subject, *, contract, expected):
    """Require every actual failed promotion owner and independent check.

    This historical observation is deliberately separate from the active copy
    stage. A skipped downstream owner is not a successful release receipt.
    """
    claims.publisher(expected, subject, contract)
    require(isinstance(frame, dict) and all(isinstance(frame.get(key), dict)
            for key in ('repository', 'run', 'attempt', 'jobs', 'checks')),
            'Complete historical publisher frame required')
    repo = frame['repository']; run = frame['run']; attempt = frame['attempt']
    require(repo.get('full_name') == expected['repository']
            and type(repo.get('id')) is int and repo['id'] == expected['repository_id']
            and type(repo.get('owner', {}).get('id')) is int
            and repo['owner']['id'] == expected['owner_id']
            and repo.get('default_branch') == 'main' and repo.get('private') is False
            and repo.get('archived') is False and repo.get('disabled') is False,
            'Historical publisher repository custody differs')
    require(type(run.get('id')) is int and run['id'] == expected['run_id']
            and type(run.get('run_attempt')) is int and run['run_attempt'] == expected['attempt']
            and run.get('repository', {}).get('id') == expected['repository_id']
            and run.get('head_sha') == expected['source_revision']
            and run.get('path') == expected['workflow'] and run.get('head_branch') == 'main'
            and run.get('event') == 'workflow_dispatch' and claims.positive(run.get('workflow_id'))
            and claims.positive(run.get('check_suite_id'))
            and run.get('status') == 'completed' and run.get('conclusion') == 'failure'
            and all(run.get(key, {}).get('id') == ACTOR_ID for key in ('actor', 'triggering_actor'))
            and run.get('actor', {}).get('login') == ACTOR
            and all(attempt.get(key) == run.get(key) for key in
                ('id', 'run_attempt', 'head_sha', 'workflow_id', 'check_suite_id', 'event', 'path',
                 'status', 'conclusion')),
            'Historical failed publisher source, App or highest attempt differs')
    jobs = frame['jobs'].get('jobs'); checks = frame['checks'].get('check_runs')
    require(isinstance(jobs, list) and isinstance(checks, list)
            and type(frame['jobs'].get('total_count')) is int
            and frame['jobs']['total_count'] == len(jobs) == len(publisher.JOBS)
            and type(frame['checks'].get('total_count')) is int
            and frame['checks']['total_count'] == len(checks) == len(publisher.JOBS)
            and all(isinstance(row, dict) for row in jobs + checks)
            and {row.get('name') for row in jobs} == set(publisher.JOBS)
            and {row.get('name') for row in checks} == set(publisher.JOBS)
            and all(claims.positive(row.get('id')) for row in jobs + checks)
            and len({row['id'] for row in jobs}) == len(jobs)
            and len({row['id'] for row in checks}) == len(checks),
            'Historical publisher requires all seven distinct physical jobs and checks')
    by_name = {row['name']: row for row in checks}
    for job in jobs:
        name = job['name']; check = by_name[name]
        conclusion = 'success' if name == publisher.JOBS[0] else 'failure' if name == publisher.JOBS[5] else 'skipped'
        url = 'https://api.github.com/repos/' + expected['repository'] + '/check-runs/' + str(check['id'])
        require(type(job.get('run_id')) is int and job['run_id'] == expected['run_id']
                and type(job.get('run_attempt')) is int and job['run_attempt'] == expected['attempt']
                and job.get('head_sha') == expected['source_revision']
                and job.get('check_run_url') == check.get('url') == url
                and check.get('head_sha') == expected['source_revision']
                and check.get('check_suite', {}).get('id') == run['check_suite_id']
                and check.get('app', {}).get('id') == 15368
                and check.get('app', {}).get('slug') == 'github-actions'
                and job.get('status') == check.get('status') == 'completed'
                and job.get('conclusion') == check.get('conclusion') == conclusion,
                'Historical physical job/check association, App, head or lifecycle differs')
        if conclusion != 'skipped':
            require(publisher.timestamp(run.get('run_started_at')) <= publisher.timestamp(job.get('started_at'))
                    <= publisher.timestamp(job.get('completed_at')),
                    'Historical publisher physical owner predates its attempt')
    promote = next(row for row in jobs if row['name'] == publisher.JOBS[5])
    check = by_name[publisher.JOBS[5]]
    return {**copy.deepcopy(expected), 'status': 'completed', 'conclusion': 'failure',
            'promote_job_id': promote['id'], 'promote_check_id': check['id']}


def settlement(row, *, contract, verify):
    """Reduce live authenticated proof; retained technical JSON grants nothing."""
    require(callable(verify), 'Historical settlement requires an owning live verifier')
    receipt = row['receipt']; identity = receipt['operation_identity']
    claim = receipt.get('publication_claim')
    image = ImageRequest.from_identity(receipt.get('foundation_image_request'), contract=contract)
    owner = receipt.get('controller', {})
    require(receipt.get('remote_write_attempted') is True and receipt.get('remote_writes') is True
            and receipt.get('package_exclusion') == 'retained'
            and isinstance(claim, dict) and receipt.get('publication_claim_sha256') == claims.digest(claim)
            and claim.get('intent_sha256') == identity['sha256']
            and identity == claims.intent(image, contract)
            and claim.get('request') == image.identity(contract=contract)['request']
            and isinstance(claim.get('controller'), dict)
            and owner.get('provider') == 'github'
            and canonical({signed: owner.get(recorded) for recorded, signed in
                (('commit_sha', 'source_revision'), ('run_id', 'run_id'), ('attempt', 'attempt'), ('job_id', 'job_id'))})
                == canonical({key: claim['controller'].get(key)
                    for key in ('source_revision', 'run_id', 'attempt', 'job_id')})
            and receipt.get('dispatch') == {'workflow_run_id': claim.get('publisher', {}).get('run_id')},
            'Historical settlement must preserve the original signed-claim dispatch acknowledgment')
    observed = verify(copy.deepcopy(row))
    require(isinstance(observed, dict) and set(observed) == {'claim', 'technical', 'registry'}
            and observed['claim'].get('status') == 'verified'
            and observed['claim'].get('purpose') == 'pre-copy-refusal'
            and observed['claim'].get('writer_grants') is False
            and observed['claim'].get('claim') == claim
            and observed['claim'].get('claim_sha256') == claims.digest(claim),
            'Historical settlement requires maintained claim origin and live technical verification')
    technical = observed['technical']; registry = observed['registry']
    require(isinstance(technical, dict) and technical.get('status') == 'pre-copy-refusal'
            and technical.get('reason') == 'unaddressable-parent-index'
            and technical.get('request_sha256') == claim['request_sha256']
            and technical.get('claim_sha256') == claims.digest(claim)
            and technical.get('publisher') == claim['publisher']
            and technical.get('protected_copy_reachable') is False
            and technical.get('provider_authenticated') is False
            and technical.get('lease_release_authorized') is False,
            'Historical settlement requires the exact source-owned pre-copy impossibility proof')
    require(isinstance(registry, dict) and registry.get('authenticated') is True
            and registry.get('target') == claim['release_key']['destination'] + ':' + claim['release_key']['release_tag']
            and registry.get('state') in {'absent', 'unavailable'}
            and registry.get('digest') is None,
            'Historical settlement cannot ignore a present, conflicting or unauthenticated version')
    origin = observed['claim'].get('origin', {})
    digest = origin.get('subject_sha256')
    require(isinstance(digest, str) and len(digest) == 64
            and all(char in '0123456789abcdef' for char in digest),
            'Historical settlement requires its exact maintained signed subject identity')
    return {'status': 'verified', 'completion': 'pre-copy-refusal',
        'operation_sha256': identity['sha256'], 'workflow_run_id': claim['publisher']['run_id'],
        'request_sha256': claim['request_sha256'], 'claim_sha256': claims.digest(claim),
        'publisher': copy.deepcopy(claim['publisher']), 'origin_subject_sha256': digest,
        'technical_fact_sha256': hashlib.sha256(canonical(technical)).hexdigest(),
        'technical_fact': copy.deepcopy(technical)}


def stable_frame(frame):
    """Ignore unrelated repository activity while retaining all execution facts."""
    value = copy.deepcopy(frame); repo = value['repository']
    value['repository'] = {key: repo.get(key) for key in
        ('id', 'full_name', 'default_branch', 'private', 'archived', 'disabled')}
    value['repository']['owner'] = {key: repo.get('owner', {}).get(key) for key in ('id', 'login')}
    return value


def committed_inputs(root, revision, *, remaining=None):
    """Compare a historical sidecar to exact ancestor Git blobs, never itself."""
    claims.revision(revision)
    require(remaining is None or callable(remaining), 'Historical source requires a live deadline callback')
    def read(*arguments, binary=False):
        seconds = 60 if remaining is None else min(60, remaining())
        return git(root, *arguments, binary=binary, timeout=seconds)
    read('merge-base', '--is-ancestor', revision, 'HEAD')
    rows = read('ls-tree', '-rz', '--full-tree', revision, binary=True)
    result = {}; total = 0
    for row in filter(None, rows.split(b'\0')):
        header, raw_name = row.split(b'\t', 1); name = raw_name.decode()
        if not inputs.selected(name): continue
        mode, kind, oid = header.decode().split()
        require(kind == 'blob' and mode in {'100644', '100755'},
                'Historical controller source contains an alias or special input')
        body = read('cat-file', 'blob', oid, binary=True); total += len(body)
        require(hashlib.sha1(b'blob ' + str(len(body)).encode() + b'\0' + body).hexdigest() == oid,
                'Historical controller input differs from its immutable Git blob')
        result[name] = hashlib.sha256(body).hexdigest()
        require(len(result) <= 2000 and total <= 64 * 1024 * 1024,
                'Historical controller census exceeds its finite source bound')
    require(inputs.FILES <= set(result), 'Historical controller census omits required inputs')
    return dict(sorted(result.items()))


class Verifier:
    """Reuse immutable origin work, but refresh original execution and registry facts.

    Construction grants nothing. The owning controller supplies only its pinned
    read transport, maintained verifier and existing binary/deadline budget.
    """
    def __init__(self, *, root, image, capability, controller_api, target_api, binary,
                 modules, processes, parser, trusted_root, output, read_registry):
        self.root, self.image, self.capability = root, image, capability
        self.controller_api, self.target_api, self.binary = controller_api, target_api, binary
        self.modules, self.processes, self.parser = modules, processes, parser
        self.trusted_root, self.output, self.read_registry = trusted_root, output, read_registry
        self.cache = {}

    def remaining(self):
        budget = self.binary.budget
        value = budget.seconds - (budget.clock() - budget.started)
        require(value > 0, 'Shared historical settlement deadline exhausted')
        return value

    def __call__(self, row):
        return settlement(row, contract=self.capability.contracts,
                          verify=lambda original: self.observe(original))

    def observe(self, row):
        self.remaining()
        contract = self.capability.contracts; receipt = row['receipt']
        image = ImageRequest.from_identity(receipt['foundation_image_request'], contract=contract)
        subject = image.subject(contract=contract); claim = receipt['publication_claim']
        require(image.release_key(contract=contract) == self.image.release_key(contract=contract),
                'Pre-copy recovery is limited to the exact currently requested package/version')
        require(hasattr(self.capability, 'recovery'),
                'Accepted owning source has no pre-copy settlement capability')
        key = claims.digest(claim)
        if key not in self.cache:
            self.cache[key] = self.prepare(image, claim, row)
        proof, fresh = self.cache[key]
        fresh()
        registry = self.read_registry(subject)
        fresh()
        self.remaining()
        return {'claim': copy.deepcopy(proof['claim']), 'technical': copy.deepcopy(proof['technical']),
                'registry': registry}

    def prepare(self, image, claim, row):
        from scripts.publication.github.claims import inline_policy
        api = self.controller_api; target = self.target_api; capability = self.capability
        contract = capability.contracts; subject = image.subject(contract=contract)
        directory = claim_reads.fresh_directory(self.output / claims.digest(claim))
        controller = claim['controller']; expected = claim['publisher']
        revision = controller['source_revision']; run_id = controller['run_id']
        require(revision == CONTROLLER_REVISION,
                'Historical settlement requires the independently admitted affected controller revision')
        controller_frame = stable_frame(api.snapshot(run_id))
        target_frame = stable_frame(target.snapshot(expected['run_id']))
        native = failed_publisher(target_frame, subject, contract=contract, expected=expected)
        name = claims.artifact_name(image, contract=contract)
        claim_rows = api.pages('/actions/runs/' + str(run_id) + '/artifacts', 'artifacts')['artifacts']
        selected = [value for value in claim_rows if value.get('name') == name]
        require(len(selected) == 1, 'Original signed claim artifact is missing or ambiguous')
        meta = selected[0]
        _, raw = api.artifact(meta['id'], run=controller_frame['run'], name=name, observed_metadata=meta)
        files = self.modules[3].archive_members(raw, allowed_members=set(verification.FILES),
                                               reserve=api.reserve_expansion)['files']
        require(strict_json(files['claim.json']) == claim,
                'Historical receipt claim differs from the original maintained signed subject')
        paths = {}
        for member, body in files.items():
            path = directory / member
            with path.open('xb') as stream: stream.write(body)
            paths[member] = path
        source_bytes = Sources(api)
        graph, closure_sources = claim_reads.source_closure(api, self.parser,
            repository=claims.CONTROLLER['repository'], revision=revision, path=claims.CONTROLLER['workflow'])
        root_body = source_bytes(claims.CONTROLLER['repository'], revision, claims.CONTROLLER['workflow'])
        require(root_body == git(self.root, 'show', revision + ':' + claims.CONTROLLER['workflow'],
                                 binary=True, timeout=min(60, self.remaining())),
                'Historical signed controller root differs from its retained accepted ancestor')
        policy = inline_policy(self.root, revision, controller_frame, graph,
                               capability.trust.ROOT_SHA256, root_body=root_body)
        expected_inputs = committed_inputs(self.root, revision, remaining=self.remaining)
        retained_layout = {}
        def fresh():
            require(stable_frame(api.snapshot(run_id)) == controller_frame
                    and stable_frame(target.snapshot(expected['run_id'])) == target_frame
                    and api.pages('/actions/runs/' + str(run_id) + '/artifacts', 'artifacts')['artifacts'] == claim_rows,
                    'Original controller, failed publisher, highest attempt or claim artifact changed')
            failed_publisher(target_frame, subject, contract=contract, expected=expected)
            if retained_layout:
                require(stable_frame(target.snapshot(subject['candidate_run'])) == retained_layout['candidate']
                        and target.pages('/actions/runs/' + str(subject['candidate_run']) + '/artifacts',
                            'artifacts')['artifacts'] == retained_layout['artifacts'],
                        'Historical candidate highest attempt or complete layout artifact census changed')
                require(capability.recovery.pre_copy_refusal(subject, claim=claim, native=native,
                    layout_root=retained_layout['root'], source_files=retained_layout['source_files']) == technical,
                    'Original local OCI layout changed after historical origin verification')
            return controller_frame
        technical = {}
        def classify(authenticated):
            require(authenticated == claim, 'Historical technical proof borrowed another authenticated claim')
            candidate_id = subject['candidate_run']
            candidate_frame = target.snapshot(candidate_id)
            capability.verification.native_candidate(candidate_frame, subject,
                {'root_path': expected['workflow'], 'workflow_id': target_frame['run']['workflow_id']})
            rows = target.pages('/actions/runs/' + str(candidate_id) + '/artifacts', 'artifacts')['artifacts']
            layout_name = contract.artifact_names(candidate_id, subject['candidate_attempt'])['layout']
            layout_meta = [value for value in rows if value.get('name') == layout_name]
            require(len(layout_meta) == 1, 'Original exact layout artifact is missing or ambiguous')
            self.binary.read(layout_meta[0], candidate_frame['run'], layout_name,
                names={'layout.tar'}, output=directory / 'image')
            layout = capability.recovery.extract_layout(directory / 'image/layout.tar', directory / 'layout')
            sources = Sources(target)
            source_files = {path: sources(subject['repository'], subject['source_revision'], path)
                            for path in capability.recovery.SOURCE_FILES}
            result = capability.recovery.pre_copy_refusal(subject, claim=authenticated, native=native,
                layout_root=layout, source_files=source_files)
            require(stable_frame(target.snapshot(candidate_id)) == stable_frame(candidate_frame)
                    and target.pages('/actions/runs/' + str(candidate_id) + '/artifacts', 'artifacts')['artifacts'] == rows,
                    'Original candidate highest attempt or complete layout artifact census changed')
            technical.update(result)
            retained_layout.update(candidate=stable_frame(candidate_frame), artifacts=copy.deepcopy(rows),
                                   root=layout, source_files=source_files)
            return result
        verified = verification.verify(image, contract=contract, policy=policy, native=controller_frame,
            paths=paths, expected_source_inputs=expected_inputs, expected_publisher=expected,
            population=self.modules[2].population,
            verify_origin=lambda *args, **kwargs: self.processes.maintained(self.modules[1], *args, **kwargs),
            source_bytes=closure_sources, metadata=api.metadata, trusted_root=self.trusted_root,
            reobserve=fresh, now=lambda: int(time.time()), purpose='pre-copy-refusal',
            verify_pre_copy=classify, parser=self.parser)
        require(verified['claim'] == claim, 'Historical maintained verifier returned a different original claim')
        return {'claim': verified, 'technical': technical}, fresh
