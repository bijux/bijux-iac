"""Authenticate one recorded promotion while granting only mapping asset repair."""
from __future__ import annotations

import copy
import hashlib
import time

from scripts.io.json import strict_json
from scripts.publication.credentials import require
from scripts.publication.github import claim_reads
from scripts.publication.images import claims, controller_history, mapping_recovery, recovery, source, verification
from scripts.publication.images.request import ImageRequest, canonical
from scripts.standards.source import git


class Verifier:
    """Retain immutable original signatures and refresh actual completion/effects."""
    def __init__(self, *, root, image, capability, controller_revision, controller_api,
                 target_api, modules, processes, parser, trusted_root, output,
                 remaining, read_registry, read_public):
        self.root, self.image, self.capability = root, image, capability
        self.controller_revision = controller_revision
        self.controller_api, self.target_api, self.modules = controller_api, target_api, modules
        self.processes, self.parser, self.trusted_root = processes, parser, trusted_root
        self.output = output
        require(callable(remaining), 'Mapping proof requires its actual shared deadline')
        def bounded_remaining():
            value = remaining()
            require(type(value) in {int, float} and 0 < value <= 300,
                    'Shared mapping proof deadline is exhausted or invalid')
            return value
        self.remaining = bounded_remaining
        self.read_registry, self.read_public = read_registry, read_public
        self.cached = None
        capability.mapping_recovery.recorded(image.subject(contract=capability.contracts))

    def original_row(self):
        """Read the exact provider-retained controller receipt, never a local verdict."""
        api = self.controller_api; run_id = 52501570109
        frame = api.snapshot(run_id)
        jobs = [row for row in frame['jobs']['jobs'] if row.get('name') == 'publication / control']
        require(len(jobs) == 1, 'Original mapping controller physical owner is unavailable')
        name = 'publication-control-' + str(run_id) + '-1'
        rows = api.pages('/actions/runs/' + str(run_id) + '/artifacts', 'artifacts')['artifacts']
        selected = [row for row in rows if row.get('name') == name]
        require(len(selected) == 1, 'Original mapping controller receipt is missing or ambiguous')
        _, body = api.artifact(selected[0]['id'], run=frame['run'], name=name, observed_metadata=selected[0])
        receipt = controller_history.receipt_archive(body, run=frame['run'], attempt=1,
            caller=jobs[0], artifacts=self.modules[3], reserve=api.reserve_expansion)
        return {'execution': 'github:' + str(run_id) + ':1', 'receipt': receipt}

    def __call__(self, row=None):
        self.remaining()
        if row is None:
            row = self.original_row() if self.cached is None else self.cached['row']
        claim = mapping_recovery.custody(row, image=self.image, capability=self.capability)
        first = self.cached is None
        if self.cached is None:
            self.prepare(row, claim)
        require(canonical(row) == canonical(self.cached['row']), 'Original mapping repair custody changed')
        if not first: self.cached['effect'](claim)
        self.remaining()
        subject = self.image.subject(contract=self.capability.contracts)
        known = self.capability.mapping_recovery.recorded(subject)
        result = {key: known[key] for key in ('original_publisher', 'original_claim_sha256',
            'original_promotion_receipt_sha256', 'mapping_sha256', 'image_source_revision',
            'signer_source_revision', 'image_digest')}
        result.update(schema_version=1, status='verified',
            request_sha256=self.image.identity(contract=self.capability.contracts)['sha256'])
        result = self.capability.mapping_recovery.verify_report(result, subject)
        return {'repair': result, 'origin_subject_sha256': self.cached['origin']['origin']['subject_sha256']}

    def prepare(self, row, claim):
        from scripts.publication.github.claims import inline_policy
        api, target, capability = self.controller_api, self.target_api, self.capability
        contract = capability.contracts
        old = ImageRequest.from_identity(row['receipt']['foundation_image_request'], contract=contract)
        subject = old.subject(contract=contract); expected = claim['publisher']
        owner = claim['controller']; revision = mapping_recovery.ORIGINAL_CONTROLLER; run_id = owner['run_id']
        require(revision == owner['source_revision'], 'Original mapping controller source differs')
        git(self.root, 'merge-base', '--is-ancestor', revision, self.controller_revision,
            timeout=min(60, self.remaining()))
        require(git(self.root, 'show', revision + ':.github/standards/bijux-std.sha',
            timeout=min(60, self.remaining())).strip() == mapping_recovery.ORIGINAL_IMAGE_SOURCE,
            'Original mapping controller did not use its recorded accepted image source')
        directory = claim_reads.fresh_directory(self.output)
        controller_frame = recovery.stable_frame(api.snapshot(run_id))
        target_frame = recovery.stable_frame(target.snapshot(expected['run_id']))
        native = mapping_recovery.prior_publisher(target_frame, claim=claim, subject=subject, contract=contract)
        claim_rows = api.pages('/actions/runs/' + str(run_id) + '/artifacts', 'artifacts')['artifacts']
        name = claims.artifact_name(old, contract=contract)
        selected = [value for value in claim_rows if value.get('name') == name]
        require(len(selected) == 1, 'Original promotion signed claim is missing or ambiguous')
        _, raw = api.artifact(selected[0]['id'], run=controller_frame['run'], name=name, observed_metadata=selected[0])
        files = self.modules[3].archive_members(raw, allowed_members=set(verification.FILES),
                                               reserve=api.reserve_expansion)['files']
        require(canonical(strict_json(files['claim.json'])) == canonical(claim),
                'Original promotion claim bytes differ from their exact recorded custody')
        paths = {}
        for name, body in files.items():
            path = directory / name
            with path.open('xb') as stream: stream.write(body)
            paths[name] = path
        rows = target.pages('/actions/runs/' + str(expected['run_id']) + '/artifacts', 'artifacts')['artifacts']
        name = 'foundation-image-promotion-' + str(expected['run_id']) + '-1'
        selected = [value for value in rows if value.get('name') == name]
        require(len(selected) == 1, 'Original successful version promotion receipt is missing or ambiguous')
        _, raw = target.artifact(selected[0]['id'], run=target_frame['run'], name=name, observed_metadata=selected[0])
        files = self.modules[3].archive_members(raw, allowed_members={'promotion.json'},
                                               reserve=target.reserve_expansion)['files']
        body = files['promotion.json']; receipt = strict_json(body)
        require(body == canonical(receipt) + b'\n'
                and hashlib.sha256(body).hexdigest() == mapping_recovery.ORIGINAL_PROMOTION_RECEIPT,
                'Original promotion receipt differs from its exact recorded bytes')
        graph, sources = claim_reads.source_closure(api, self.parser,
            repository=claims.CONTROLLER['repository'], revision=revision, path=claims.CONTROLLER['workflow'])
        root_body = sources(claims.CONTROLLER['repository'], revision, claims.CONTROLLER['workflow'])
        require(root_body == git(self.root, 'show', revision + ':' + claims.CONTROLLER['workflow'],
                                 binary=True, timeout=min(60, self.remaining())),
                'Original mapping controller root differs from accepted ancestor bytes')
        policy = inline_policy(self.root, revision, controller_frame, graph,
                               capability.trust.ROOT_SHA256, root_body=root_body)
        expected_inputs = recovery.committed_inputs(self.root, revision, remaining=self.remaining)
        def controller_fresh():
            require(recovery.stable_frame(api.snapshot(run_id)) == controller_frame
                    and api.pages('/actions/runs/' + str(run_id) + '/artifacts', 'artifacts')['artifacts'] == claim_rows,
                    'Original promotion controller or signed-claim artifact population changed')
            return controller_frame
        effects = []
        def effect(authenticated):
            require(canonical(authenticated) == canonical(claim), 'Mapping repair borrowed another original claim')
            registry = self.read_registry(subject); self.remaining()
            checked = capability.promotion.verify_receipt(receipt, request=subject,
                expected_publisher=expected, claim_sha256=claims.digest(claim), registry=registry)
            require(canonical(checked) == canonical(receipt), 'Original successful promotion receipt changed')
            public = self.read_public(subject); self.remaining()
            capability.bootstrap.verify_public_digest(public, subject)
            controller_fresh()
            require(recovery.stable_frame(target.snapshot(expected['run_id'])) == target_frame
                    and target.pages('/actions/runs/' + str(expected['run_id']) + '/artifacts', 'artifacts')['artifacts'] == rows,
                    'Original version promotion highest attempt or receipt artifacts changed')
            mapping_recovery.prior_publisher(target_frame, claim=claim, subject=subject, contract=contract)
            source.current(api, claims.CONTROLLER['repository'], self.controller_revision)
            source.current(target, subject['repository'], self.image.signer_revision)
            self.remaining()
            result = {'status': 'verified', 'request_sha256': claim['request_sha256'],
                'claim_sha256': claims.digest(claim), 'publisher': copy.deepcopy(expected),
                'image_digest': subject['image_digest'], 'promotion_job_id': native['promotion_job_id'],
                'promotion_check_id': native['promotion_check_id'],
                'promotion_receipt_sha256': hashlib.sha256(body).hexdigest()}
            effects.append(True)
            return result
        origin = verification.verify(old, contract=contract, policy=policy, native=controller_frame,
            paths=paths, expected_source_inputs=expected_inputs, expected_publisher=expected,
            population=self.modules[2].population,
            verify_origin=lambda *args, **kwargs: self.processes.maintained(self.modules[1], *args, **kwargs),
            source_bytes=sources, metadata=api.metadata, trusted_root=self.trusted_root,
            reobserve=controller_fresh, now=lambda: int(time.time()), purpose='release-receipt',
            verify_promotion=effect, parser=self.parser)
        require(len(effects) == 1, 'Original maintained promotion verification omitted its live effect')
        self.cached = {'row': copy.deepcopy(row), 'origin': origin, 'effect': effect}
