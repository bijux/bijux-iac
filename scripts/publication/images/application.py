"""Compose the source-owned foundation claim controller over its existing App."""
from __future__ import annotations

import copy
import hashlib
import importlib
import json
import os
from pathlib import Path
import re
import time
from types import SimpleNamespace

from scripts.governance.transition.github.proof_transport import Sources
from scripts.governance.transition.providers import InvocationBudget
from scripts.governance.transition.qualification.process import Processes
from scripts.publication import credentials, requests
from scripts.publication.controller import Request as ProductRequest
from scripts.publication.credentials import require
from scripts.publication.github import claim_reads
from scripts.publication.images import artifacts, boundary, candidate, client, control, controller, controller_history
from scripts.publication.images import bootstrap, diagnostics, issuer, lifecycle, publisher, recovery, registry, runtime, source
from scripts.publication.images import claims, mapping_proofs, mapping_recovery
from scripts.publication.images.request import canonical
from scripts.standards import ci, images
from scripts.standards.source import git


class Controller:
    """One invocation owns initial proof, fresh final callbacks and durable custody."""
    def __init__(self, root, environment, *, general=False):
        self.root = Path(root).absolute()
        self.environment = {key: value for key, value in environment.items()
            if key not in {'BIJUX_PUBLICATION_APP_KEY_PEM', 'BIJUX_PUBLICATION_READ_TOKEN', 'BIJUX_GITLAB_READ_TOKEN'}}
        self.failure_phase = 'controller-initialization'; self.last_app_request = None
        self.budget = InvocationBudget(); self.started_control = False
        self.checkout, self.capability = images.load_api(self.root)
        self.request = None if general else control.ControlRequest.from_environment(
            environment, contract=self.capability.contracts, signer_revision=git(self.checkout, 'rev-parse', 'HEAD'))
        self.modules = ci.load_ci(self.root, checkout=self.checkout)
        self.output = claim_reads.fresh_directory(self.root / 'artifacts/publication' /
                                                 ('general-control' if general else 'image-control'))
        self.http_calls = 0; self.registry_reads = 0
        paths = runtime.paths(self.root, importlib.import_module(
            self.modules[1].__package__.removesuffix('.provenance') + '.runtime.bootstrap'))
        self.broker = claim_reads.Broker(self.root, gh=paths['gh'], token=environment.get('GH_TOKEN', ''),
            home=self.output / 'controller-read-home', budget=self.budget)
        closure = importlib.import_module(self.modules[1].__package__ + '.closure')
        self.source_blobs = claim_reads.SourceBlobs(self.broker)
        self.controller_api = claim_reads.Reader('bijux/bijux-iac', broker=self.broker,
            blob_cache=self.source_blobs, shared_requests=True,
            native_class=self.modules[-1].NativeAPI, closure=closure,
            actions=('actions/checkout', 'actions/upload-artifact', 'actions/download-artifact', 'actions/attest', 'actions/cache'))
        self.failure_readers = {'controller': self.controller_api}
        self.processes = Processes(self.broker)
        # Preserve every maintained verifier helper and byte contract; supply
        # only the already pinned, deadline-bound subprocess transport.
        bounded = SimpleNamespace(**vars(self.modules[1]))
        bounded.verify = lambda *args, **kwargs: self.processes.maintained(self.modules[1], *args, **kwargs)
        self.source_modules = (self.modules[0], bounded, *self.modules[2:])
        bootstrap = importlib.import_module(self.modules[1].__package__.removesuffix('.provenance') + '.runtime.bootstrap')
        self.parser = claim_reads.StructuralParser(bootstrap, self.processes, executable=paths['ruby'])
        self.initial = controller.admit(self.root, environment, api=self.controller_api,
                                         population=self.modules[2].population)
        self.initial_used = False
        self.journal = lifecycle.Journal(self.root / 'artifacts/publication/control' /
            ('github-' + str(self.initial['run_id']) + '-' + str(self.initial['attempt']) + '.json'))

    def remaining(self):
        value = self.budget.seconds - (self.budget.clock() - self.budget.started)
        require(value > 0 and self.budget.calls <= self.budget.maximum_calls,
                'Shared foundation controller deadline or request count exhausted')
        return value

    def reserve_http(self):
        self.remaining()
        require(self.budget.calls < self.budget.maximum_calls, 'Aggregate source/HTTP request ceiling exhausted')
        self.budget.calls += 1; self.http_calls += 1

    def observe_app(self, value):
        self.last_app_request = copy.deepcopy(value)

    def observe_recovery(self, stage):
        require(stage in diagnostics.RECOVERY_PHASES, 'Historical diagnostic stage is outside its source-owned scope')
        self.failure_phase = stage

    def app_factory(self, token):
        return client.bounded_factory(self.budget, factory=credentials.shared_api_factory(),
            account_http=self.reserve_http, observe=self.observe_app)(token)

    def read_controller(self):
        if not self.initial_used:
            self.initial_used = True
            return copy.deepcopy(self.initial)
        return controller.admit(self.root, self.environment, api=self.controller_api,
                                  population=self.modules[2].population)

    def run(self, key_path):
        require(not getattr(self, 'started_control', False),
                'A controller invocation cannot repeat an already entered publication operation')
        self.started_control = True; self.failure_phase = 'controller-entry'
        contract = self.capability.contracts; image = self.request.image
        subject = image.subject(contract=contract); environment = self.environment
        repair = subject['operation'] == 'repair-mapping'; code = claims.publisher_revision(subject)
        operation = ProductRequest(self.request.operation, image.repository, contract.WORKFLOW,
            code, subject['release_tag'], str(subject['candidate_run']))
        self.journal({'version': 1, 'authority': 'manual-publication-request', 'status': 'operation-not-completed',
            'operation': self.request.operation, 'controller': self.initial,
            'foundation_image_request': image.identity(contract=contract),
            'operation_identity': requests.operation_identity(operation, {'repository': image.repository,
                'commit': code, 'path': None}),
            'remote_writes': False, 'remote_write_attempted': False})
        self.failure_phase = 'app-credential'
        require(environment.get('BIJUX_PUBLICATION_APP_ID') == str(credentials.APP_ID)
                and environment.get('BIJUX_PUBLICATION_ACTOR_ID') == str(credentials.ACTOR_ID)
                and re.fullmatch(r'[1-9][0-9]*', environment.get('BIJUX_PUBLICATION_INSTALLATION_ID', '')),
                'Existing exact selected App identity and installation are required')
        app = client.installation_client(image.repository, str(key_path),
            installation_id=int(environment['BIJUX_PUBLICATION_INSTALLATION_ID']), api_factory=self.app_factory)
        require(app.repository == image.repository, 'Selected existing App returned another publisher')
        self.failure_phase = 'app-actor'
        actual = app.read('users/' + credentials.ACTOR)
        require(actual.get('id') == credentials.ACTOR_ID and actual.get('login') == credentials.ACTOR
                and actual.get('type') == 'Bot', 'Selected App actor numeric identity differs')
        if self.request.operation == 'verify-credential':
            request = ProductRequest('verify-credential', image.repository, contract.WORKFLOW,
                code, subject['release_tag'], str(subject['candidate_run']))
            result = {'version': 1, 'authority': 'manual-publication-request', 'status': 'credential-verified',
                'operation': 'verify-credential', 'controller': self.initial, 'foundation_image_request': image.identity(contract=contract),
                'operation_identity': requests.operation_identity(request, {'repository': image.repository,
                    'commit': code, 'path': None}),
                'remote_writes': False, 'remote_write_attempted': False}
            self.journal(result); return result
        self.failure_phase = 'source-proof-runtime'
        target_broker = claim_reads.Broker(self.root, gh=self.broker.pins['github']['path'],
            token=environment.get('GH_TOKEN', ''), home=self.output / 'target-read-home', budget=self.budget)
        target = claim_reads.Reader(subject['repository'], broker=target_broker, shared_requests=True,
            blob_cache=self.source_blobs,
            native_class=self.modules[-1].NativeAPI, closure=self.controller_api.closure,
            actions=tuple(self.controller_api.actions), source_revision=code)
        self.failure_readers['publisher'] = target
        sources = Sources(target)
        trust = self.capability.trust.materialize(claim_reads.fresh_directory(self.output / 'trust'))
        self.failure_phase = 'source-proof'
        proof = source.prepare(self.root, image.repository, code, self.request.source_run_id,
            self.request.source_run_attempt, api=target, source_bytes=sources, metadata=target.metadata,
            modules=getattr(self, 'source_modules', self.modules), parser=self.parser, trusted_root=trust,
            trusted_root_sha256=self.capability.trust.ROOT_SHA256)
        binary = artifacts.CandidateArtifacts(subject['repository'], environment.get('GH_TOKEN', ''),
            native_class=self.modules[-1].NativeAPI, budget=self.budget, account_http=self.reserve_http)
        self.failure_binary = binary
        self.failure_phase = 'candidate-proof'
        prepared = None if repair else candidate.prepare(image, capability=self.capability, api=target, binary=binary,
            source_root=self.checkout if image.repository == 'bijux-std' else self.root,
            sources=sources, parser=self.parser, modules=self.modules, processes=self.processes,
            trusted_root=trust, output=self.output / 'candidate')
        image_workflow = source.workflow(target, self.capability.contracts.profile(subject['repository'])['workflow'])
        self.failure_phase = 'registry-runtime'
        registry_reader = registry.open_reader(self.capability, subject, broker=self.broker,
            output=self.output, token=environment.get('GH_TOKEN', ''), actor='bijux')
        anonymous = {}; public_reads = 0
        def public_digest(previous):
            nonlocal public_reads
            comparison = {**previous, 'operation': subject['operation']}
            if repair: comparison['signer_revision'] = subject['signer_revision']
            require(canonical(comparison) == canonical(subject),
                    'Public digest observation cannot borrow another source or candidate')
            if not anonymous:
                anonymous['reader'] = registry.open_reader(self.capability, subject, broker=self.broker,
                    output=self.output, token=None, actor=None)
            public_reads += 1
            value = anonymous['reader'].public_pull(self.output / ('public-digest-' + str(public_reads)),
                                                    subject['image_digest'])
            self.remaining()
            return self.capability.bootstrap.verify_public_digest(value, previous)
        def publisher_admission(_subject):
            require(source.workflow(target, self.capability.contracts.profile(subject['repository'])['workflow'])
                    == (image_workflow if repair else prepared.summary()['workflow_id']),
                    'Owning image publisher workflow changed')
            prefix = 'repos/' + subject['repository'] + '/actions/variables/'
            require(app.read(prefix + 'BIJUX_FOUNDATION_IMAGE_PUBLICATION_ENABLED').get('value') == 'true'
                    and app.read(prefix + 'BIJUX_FOUNDATION_CONTROLLER_REVISION').get('value') == self.initial['commit_sha']
                    and app.read(prefix + 'BIJUX_PUBLICATION_ACTOR_ID').get('value') == str(credentials.ACTOR_ID),
                    'Current installed foundation publisher source or actor policy is inactive or differs')
            self.registry_reads += 1
            fact = boundary.observe(subject, read_registry=lambda: registry_reader.read(self.output / ('registry-' + str(self.registry_reads))),
                registry_fact=self.capability.promotion.registry_fact)
            require(fact['registry_before']['state'] == 'present' if repair else fact['registry_before']['state'] != 'present',
                    'Existing version recovery is unavailable; no overwrite or inferred successful receipt')
            result = {'status': 'admitted', 'repository': subject['repository'], 'commit': code,
                    'candidate': (self.capability.mapping_recovery.recorded(subject) if repair else prepared.summary()),
                    'current_writer_boundary': fact}
            if subject['operation'] == 'promote':
                require(fact['registry_before']['state'] == 'absent',
                        'Promotion requires complete authenticated version absence after digest bootstrap')
                public = public_digest(subject)
                result['public_digest_graph_sha256'] = hashlib.sha256(canonical(public['graph'])).hexdigest()
            return result
        history = controller_history.History(api=self.controller_api, controller=self.initial,
            source_bytes=Sources(self.controller_api), parser=self.parser, artifacts=self.modules[3])
        def read_history():
            self.failure_phase = 'package-history'
            value = history()
            self.failure_phase = 'package-exclusion'
            return value
        historical = {}
        bootstrap_history = {}
        mapping_history = {}
        def mapping_registry(previous):
            require(previous['destination'] == subject['destination']
                    and previous['release_tag'] == subject['release_tag'],
                    'Mapping repair cannot borrow another package/version registry observation')
            self.registry_reads += 1
            return registry_reader.read(self.output / ('mapping-registry-' + str(self.registry_reads)))
        def mapping_verifier():
            if not mapping_history:
                mapping_history['verifier'] = mapping_proofs.Verifier(root=self.root, image=image,
                    capability=self.capability, controller_revision=self.initial['commit_sha'],
                    controller_api=self.controller_api, target_api=target, modules=self.modules,
                    processes=self.processes, parser=self.parser, trusted_root=trust,
                    output=self.output / 'mapping-promotion', remaining=self.remaining,
                    read_registry=mapping_registry,
                    read_public=public_digest)
            return mapping_history['verifier']
        def settle_bootstrap(row):
            if not bootstrap_history:
                prior_reader = claim_reads.Reader(subject['repository'], broker=target_broker, shared_requests=True,
                    blob_cache=self.source_blobs,
                    native_class=self.modules[-1].NativeAPI, closure=self.controller_api.closure,
                    actions=tuple(self.controller_api.actions))
                self.failure_readers['bootstrap-publisher'] = prior_reader
                def old_registry(previous):
                    require(previous['destination'] == subject['destination']
                            and previous['release_tag'] == subject['release_tag'],
                            'Bootstrap registry read cannot borrow another package/version')
                    self.registry_reads += 1
                    return registry_reader.read(self.output / ('registry-' + str(self.registry_reads)))
                bootstrap_history['verifier'] = bootstrap.Verifier(root=self.root, image=image,
                    capability=self.capability, controller_revision=self.initial['commit_sha'],
                    controller_api=self.controller_api, target_api=prior_reader, modules=self.modules,
                    processes=self.processes, parser=self.parser, trusted_root=trust,
                    output=self.output / 'bootstrap-publisher', remaining=self.remaining,
                    read_registry=old_registry, read_public=public_digest)
            return bootstrap_history['verifier'](row)
        def settle_prior(row):
            if not historical:
                prior_reader = claim_reads.Reader(subject['repository'], broker=target_broker, shared_requests=True,
                    blob_cache=self.source_blobs,
                    native_class=self.modules[-1].NativeAPI, closure=self.controller_api.closure,
                    actions=tuple(self.controller_api.actions))
                self.failure_readers['historical-publisher'] = prior_reader
                def old_registry(previous):
                    require(previous['destination'] == subject['destination']
                            and previous['release_tag'] == subject['release_tag'],
                            'Historical registry read cannot borrow another package/version')
                    self.registry_reads += 1
                    return boundary.observe(previous,
                        read_registry=lambda: registry_reader.read(self.output / ('registry-' + str(self.registry_reads))),
                        registry_fact=self.capability.promotion.registry_fact)['registry_before']
                historical['verifier'] = recovery.Verifier(root=self.root, image=image, capability=self.capability,
                    controller_api=self.controller_api, target_api=prior_reader, binary=binary,
                    modules=self.modules, processes=self.processes, parser=self.parser, trusted_root=trust,
                    output=self.output / 'historical-publisher', read_registry=old_registry,
                    progress=self.observe_recovery)
            value = historical['verifier'](row)
            self.failure_phase = 'package-exclusion'
            return value
        def final_admission(_subject):
            # The slow current registry census precedes complete final
            # native proofs. Its latency cannot turn an earlier source frame fresh.
            destination = publisher_admission(_subject)
            accepted = proof.fresh()
            native = controller.admit(self.root, environment, api=self.controller_api,
                population=self.modules[2].population)
            if prepared is not None: prepared.fresh()
            source.current(target, subject['repository'], code)
            source.current(self.controller_api, 'bijux/bijux-iac', self.initial['commit_sha'])
            self.remaining()
            return {'controller': native, 'source': accepted, 'publisher': destination}
        self.failure_phase = 'lifecycle'
        result = lifecycle.execute(image, contract=contract, operation=self.request.operation,
            read_controller=self.read_controller, admit_source=lambda _: proof.fresh(),
            admit_publisher=publisher_admission, read_history=read_history,
            dispatch=lambda _: app.dispatch_image(image, contract=contract,
                deadline=time.monotonic() + self.remaining()),
            observe_publisher=lambda identifier: publisher.current_run(target, subject, identifier),
            retain=self.journal, publish_claim=lambda claim, name:
                bool(issuer.emit(self.root, image, claim, contract=contract, environment=environment)),
            verify_pre_copy=settle_prior, verify_bootstrap=settle_bootstrap,
            verify_mapping_history=(lambda census: mapping_recovery.available(image, census,
                capability=self.capability, verify=mapping_verifier())) if repair else None,
            final_admission=final_admission)
        with (self.output / 'source-proof.json').open('xb') as stream: stream.write(canonical(proof.result) + b'\n')
        with (self.output / 'history-observation.json').open('xb') as stream: stream.write(canonical(history.observation()) + b'\n')
        self.remaining()
        self.failure_phase = 'complete'
        return result


def main(context=None, *, root=None, environment=None):
    try:
        environment = dict(os.environ) if environment is None else environment
        context = context or Controller(root or Path(__file__).resolve().parents[3], environment)
        result = context.run(environment.get('BIJUX_PUBLICATION_APP_PRIVATE_KEY', ''))
    except Exception as error:
        failure = diagnostics.failure(error, context)
        try:
            retained = diagnostics.retain(context, failure)
        except Exception:
            retained = False
        print(json.dumps({'status': 'blocked', 'error_type': diagnostics.error_type(error), 'writer_grants': False,
                          'failure': failure, 'diagnostics_retained': retained}, sort_keys=True))
        return 1
    print(json.dumps({'status': result['status'], 'operation': result['operation'],
                      'remote_writes': result['remote_writes']}, sort_keys=True))
    return 0
