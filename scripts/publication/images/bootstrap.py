"""Settle digest bootstrap only for its matching, publicly readable continuation."""
from __future__ import annotations

import copy
import hashlib
import time

from scripts.io.json import strict_json
from scripts.publication.credentials import require
from scripts.publication.github import claim_reads
from scripts.publication.images import claims, publisher, recovery, source, verification
from scripts.publication.images.request import ImageRequest, canonical
from scripts.standards.source import git

RETAINED_CONTROLLER = 'f42b211d3313a561e927074ef8382f777b7e2d3b'
RETAINED_CLAIM = 'f783a4de42b68b9239225cfe96258eeebf0d0486502a7e857accf5911ae83a09'


def controller_source(root, claim, current_revision, remaining):
    """Retain one independently recorded bootstrap across source maintenance."""
    revision = claim['controller']['source_revision']
    if revision == current_revision:
        return
    require(revision == RETAINED_CONTROLLER and claims.digest(claim) == RETAINED_CLAIM,
            'Historical bootstrap requires its exact independently recorded controller claim')
    def read(*args):
        return git(root, *args, binary=True, timeout=min(60, remaining()))
    read('merge-base', '--is-ancestor', revision, current_revision)
    for path in (claims.CONTROLLER['workflow'], '.github/standards/bijux-std.sha'):
        require(read('show', revision + ':' + path) == read('show', current_revision + ':' + path),
                'Historical bootstrap workflow or accepted shared source changed')


def continuation(previous, current, *, contract):
    """A bootstrap's digest cannot reserve a different source, version or candidate."""
    before = previous.subject(contract=contract); after = current.subject(contract=contract)
    require(before['operation'] == 'bootstrap' and after['operation'] == 'promote'
            and canonical({**before, 'operation': 'promote'}) == canonical(after),
            'Bootstrap continuation must promote the exact same tested source, digest and candidate')


def effect(claim, receipt, *, capability, native, registry, public_digest):
    """Bind independently authenticated bytes and live source-owned registry reads."""
    subject = claim['request']['subject']; expected = claim['publisher']
    checked = capability.bootstrap.verify_receipt(receipt, request=subject,
        expected_publisher=expected, claim_sha256=claims.digest(claim), registry=registry)
    public = capability.bootstrap.verify_public_digest(public_digest, subject)
    require(native['status'] == 'completed' and native['conclusion'] == 'success'
            and canonical({key: native[key] for key in expected}) == canonical(expected),
            'Bootstrap effect requires its exact independently successful native publisher')
    return {'status': 'verified', 'request_sha256': claim['request_sha256'],
        'claim_sha256': claims.digest(claim), 'publisher': copy.deepcopy(expected),
        'image_digest': subject['image_digest'], 'bootstrap_job_id': native['promote_job_id'],
        'bootstrap_check_id': native['promote_check_id'],
        'bootstrap_receipt_sha256': hashlib.sha256(canonical(checked) + b'\n').hexdigest(),
        'public_graph_sha256': hashlib.sha256(canonical(public['graph'])).hexdigest()}


def settlement(row, *, image, capability, verify):
    """Keep the original ACK and claim; no saved receipt or expiry releases custody."""
    require(callable(verify), 'Bootstrap settlement requires an owning live verifier')
    contract = capability.contracts; receipt = row['receipt']
    previous = ImageRequest.from_identity(receipt.get('foundation_image_request'), contract=contract)
    continuation(previous, image, contract=contract)
    claim = receipt.get('publication_claim'); owner = receipt.get('controller', {})
    require(receipt.get('remote_write_attempted') is True and receipt.get('remote_writes') is True
            and receipt.get('package_exclusion') == 'retained' and isinstance(claim, dict)
            and receipt.get('publication_claim_sha256') == claims.digest(claim)
            and canonical(receipt['operation_identity']) == canonical(claims.intent(previous, contract))
            and claim.get('intent_sha256') == receipt['operation_identity']['sha256']
            and canonical(claim.get('request')) == canonical(previous.identity(contract=contract)['request'])
            and isinstance(claim.get('controller'), dict) and owner.get('provider') == 'github'
            and canonical({signed: owner.get(recorded) for recorded, signed in
                (('commit_sha', 'source_revision'), ('run_id', 'run_id'), ('attempt', 'attempt'), ('job_id', 'job_id'))})
                == canonical({key: claim['controller'].get(key)
                    for key in ('source_revision', 'run_id', 'attempt', 'job_id')})
            and canonical(receipt.get('dispatch')) == canonical({'workflow_run_id': claim.get('publisher', {}).get('run_id')}),
            'Bootstrap settlement requires the original acknowledged signed-claim custody')
    observed = verify(copy.deepcopy(row))
    require(isinstance(observed, dict) and set(observed) == {'claim', 'effect'}
            and observed['claim'].get('status') == 'verified'
            and observed['claim'].get('purpose') == 'bootstrap-receipt'
            and observed['claim'].get('writer_grants') is False
            and canonical(observed['claim'].get('claim')) == canonical(claim)
            and observed['claim'].get('claim_sha256') == claims.digest(claim),
            'Bootstrap settlement requires maintained claim origin and live public completion')
    checked = observed['effect']
    claims.validate(claim, image=previous, contract=contract,
        expected_controller=claim['controller'], expected_publisher=claim['publisher'],
        now=int(time.time()), purpose='bootstrap-receipt',
        verify_bootstrap=lambda _: checked)
    digest = observed['claim'].get('origin', {}).get('subject_sha256')
    require(isinstance(digest, str) and len(digest) == 64
            and all(char in '0123456789abcdef' for char in digest),
            'Bootstrap completion requires its maintained signed controller subject')
    return {'status': 'verified', 'completion': 'public-bootstrap',
        'operation_sha256': receipt['operation_identity']['sha256'],
        'workflow_run_id': claim['publisher']['run_id'], 'request_sha256': claim['request_sha256'],
        'claim_sha256': claims.digest(claim), 'publisher': copy.deepcopy(claim['publisher']),
        'origin_subject_sha256': digest, 'bootstrap_receipt_sha256': checked['bootstrap_receipt_sha256'],
        'public_graph_sha256': checked['public_graph_sha256']}


class Verifier:
    """Cache immutable origin work, refresh all completion and registry facts."""
    def __init__(self, *, root, image, capability, controller_revision, controller_api,
                 target_api, modules, processes, parser, trusted_root, output,
                 remaining, read_registry, read_public):
        self.root, self.image, self.capability = root, image, capability
        self.controller_revision = controller_revision
        self.controller_api, self.target_api, self.modules = controller_api, target_api, modules
        self.processes, self.parser, self.trusted_root = processes, parser, trusted_root
        self.output, self.remaining = output, remaining
        self.read_registry, self.read_public = read_registry, read_public
        self.cache = {}

    def __call__(self, row):
        return settlement(row, image=self.image, capability=self.capability, verify=self.observe)

    def observe(self, row):
        self.remaining(); claim = row['receipt']['publication_claim']; key = claims.digest(claim)
        if key not in self.cache:
            origin, read_effect, checked = self.prepare(row)
            self.cache[key] = origin, read_effect
            return {'claim': copy.deepcopy(origin), 'effect': checked}
        origin, read_effect = self.cache[key]
        checked = read_effect(claim)
        self.remaining()
        return {'claim': copy.deepcopy(origin), 'effect': checked}

    def prepare(self, row):
        from scripts.publication.github.claims import inline_policy
        api, target, capability = self.controller_api, self.target_api, self.capability
        contract = capability.contracts; claim = row['receipt']['publication_claim']
        image = ImageRequest.from_identity(row['receipt']['foundation_image_request'], contract=contract)
        subject = image.subject(contract=contract); expected = claim['publisher']
        controller = claim['controller']; revision = controller['source_revision']; run_id = controller['run_id']
        controller_source(self.root, claim, self.controller_revision, self.remaining)
        directory = claim_reads.fresh_directory(self.output / claims.digest(claim))
        controller_frame = recovery.stable_frame(api.snapshot(run_id))
        target_frame = recovery.stable_frame(target.snapshot(expected['run_id']))
        native = publisher.terminal(target_frame, subject, contract=contract, expected=expected, conclusion='success')
        claim_rows = api.pages('/actions/runs/' + str(run_id) + '/artifacts', 'artifacts')['artifacts']
        name = claims.artifact_name(image, contract=contract)
        selected = [value for value in claim_rows if value.get('name') == name]
        require(len(selected) == 1, 'Original bootstrap claim artifact is missing or ambiguous')
        _, raw = api.artifact(selected[0]['id'], run=controller_frame['run'], name=name, observed_metadata=selected[0])
        files = self.modules[3].archive_members(raw, allowed_members=set(verification.FILES),
                                               reserve=api.reserve_expansion)['files']
        require(canonical(strict_json(files['claim.json'])) == canonical(claim),
                'Bootstrap receipt custody differs from its maintained signed claim')
        paths = {}
        for member, body in files.items():
            path = directory / member
            with path.open('xb') as stream: stream.write(body)
            paths[member] = path
        rows = target.pages('/actions/runs/' + str(expected['run_id']) + '/artifacts', 'artifacts')['artifacts']
        name = 'foundation-image-bootstrap-' + str(expected['run_id']) + '-' + str(expected['attempt'])
        selected = [value for value in rows if value.get('name') == name]
        require(len(selected) == 1, 'Exact terminal bootstrap receipt is missing or ambiguous')
        _, raw = target.artifact(selected[0]['id'], run=target_frame['run'], name=name, observed_metadata=selected[0])
        files = self.modules[3].archive_members(raw, allowed_members={'bootstrap.json'},
                                               reserve=target.reserve_expansion)['files']
        receipt = strict_json(files['bootstrap.json'])
        require(files['bootstrap.json'] == canonical(receipt) + b'\n',
                'Bootstrap receipt must retain canonical newline JSON bytes')
        graph, source_bytes = claim_reads.source_closure(api, self.parser,
            repository=claims.CONTROLLER['repository'], revision=revision, path=claims.CONTROLLER['workflow'])
        root_body = source_bytes(claims.CONTROLLER['repository'], revision, claims.CONTROLLER['workflow'])
        require(root_body == git(self.root, 'show', revision + ':' + claims.CONTROLLER['workflow'],
                                 binary=True, timeout=min(60, self.remaining())),
                'Bootstrap controller root differs from the installed accepted source')
        policy = inline_policy(self.root, revision, controller_frame, graph,
                               capability.trust.ROOT_SHA256, root_body=root_body)
        expected_inputs = recovery.committed_inputs(self.root, revision, remaining=self.remaining)
        def controller_fresh():
            require(recovery.stable_frame(api.snapshot(run_id)) == controller_frame
                    and api.pages('/actions/runs/' + str(run_id) + '/artifacts', 'artifacts')['artifacts'] == claim_rows,
                    'Bootstrap controller or signed claim artifact changed')
            return controller_frame
        def fresh():
            controller_fresh()
            require(recovery.stable_frame(target.snapshot(expected['run_id'])) == target_frame
                    and target.pages('/actions/runs/' + str(expected['run_id']) + '/artifacts', 'artifacts')['artifacts'] == rows,
                    'Bootstrap publisher highest attempt or complete receipt artifact census changed')
            publisher.terminal(target_frame, subject, contract=contract, expected=expected, conclusion='success')
            source.current(api, claims.CONTROLLER['repository'], self.controller_revision)
            source.current(target, subject['repository'], subject['source_revision'])
        last_effect = []
        def read_effect(authenticated):
            require(canonical(authenticated) == canonical(claim), 'Bootstrap completion borrowed a different claim')
            registry = self.read_registry(subject)
            self.remaining()
            public = self.read_public(subject)
            self.remaining()
            checked = effect(claim, receipt, capability=capability, native=native,
                             registry=registry, public_digest=public)
            fresh()
            self.remaining()
            last_effect[:] = [copy.deepcopy(checked)]
            return checked
        origin = verification.verify(image, contract=contract, policy=policy, native=controller_frame,
            paths=paths, expected_source_inputs=expected_inputs, expected_publisher=expected,
            population=self.modules[2].population,
            verify_origin=lambda *args, **kwargs: self.processes.maintained(self.modules[1], *args, **kwargs),
            source_bytes=source_bytes, metadata=api.metadata, trusted_root=self.trusted_root,
            reobserve=controller_fresh, now=lambda: int(time.time()), purpose='bootstrap-receipt',
            verify_bootstrap=read_effect, parser=self.parser)
        require(len(last_effect) == 1, 'Bootstrap origin omitted live public completion verification')
        return origin, read_effect, last_effect[0]
