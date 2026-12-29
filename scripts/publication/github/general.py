"""Run new foundation publication requests with the native GitHub controller."""
from scripts.governance.transition.github.proof_transport import Sources
from scripts.publication import controller as publication
from scripts.publication import requests
from scripts.publication.credentials import require
from scripts.publication.github import claim_reads
from scripts.publication.history import CONSUMER_DOCUMENTATION, require_new_github_source
from scripts.publication.images import application, controller_history, source
from scripts.inventory.publication import documentation_destination
from scripts.inventory.repositories import validated_inventory
from scripts.standards.source import git
import re
import hashlib
import json

CONTROLLER_EPOCH_BASE = 'e58b34b1b9ee9f1bf55cb9da01892146b6ab4e7d'


def current_epoch(root, revision):
    """The old general GitHub publisher was disabled through this accepted main."""
    if revision == CONTROLLER_EPOCH_BASE:
        return False
    try:
        git(root, 'merge-base', '--is-ancestor', CONTROLLER_EPOCH_BASE, revision)
        return True
    except ValueError:
        git(root, 'merge-base', '--is-ancestor', revision, CONTROLLER_EPOCH_BASE)
        return False


class Controller(application.Controller):
    def __init__(self, root, environment):
        super().__init__(root, environment, general=True)
        self.proofs = {}
        self.history = None
        self.preparation = None
        self.entered_execution = False
        self.prepared_identity = None

    def prepare(self, environment):
        """Retain the bounded invocation before request parsing or source reads."""
        fields = ('PUBLICATION_OPERATION', 'PUBLICATION_TARGET_REPOSITORY', 'PUBLICATION_TARGET_WORKFLOW',
                  'PUBLICATION_TARGET_COMMIT', 'PUBLICATION_TARGET_TAG', 'PUBLICATION_TARGET_CANDIDATE_RUN',
                  'PUBLICATION_TARGET_PIPELINE_ID', 'PUBLICATION_TARGET_RUN_ID', 'PUBLICATION_TARGET_RUN_ATTEMPT')
        invocation = {field: environment.get(field, '') for field in fields}
        require(all(isinstance(value, str) and len(value) <= 256 for value in invocation.values()),
                'Publication invocation exceeds its bounded custody')
        digest = hashlib.sha256(json.dumps(invocation, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        self.preparation = {'version': 1, 'authority': 'manual-publication-request',
            'status': 'operation-not-completed', 'failed_stage': 'request-preparation',
            'controller': self.initial, 'preparation': {'version': 1, 'invocation': invocation, 'sha256': digest},
            'remote_writes': False, 'remote_write_attempted': False}
        self.journal(self.preparation)

    def refuse_preparation(self, error):
        """Retain a failure only while the writer-capable controller is unentered."""
        if self.preparation is None or self.entered_execution:
            return None
        receipt = {**self.preparation, 'status': 'blocked', 'error_type': type(error).__name__}
        if self.prepared_identity is not None:
            receipt['operation_identity'] = self.prepared_identity
        self.journal(receipt)
        return publication.PublicationFailure(receipt)

    def admit_source(self, root, name, commit, pipeline_id, *, run_id=None, attempt=None):
        require(pipeline_id is None and name in {'bijux-std', 'bijux-iac'}
                and run_id is not None and attempt is not None,
                'GitHub publication requires a native foundation source run')
        key = (name, commit, run_id, attempt)
        if key not in self.proofs:
            broker = claim_reads.Broker(self.root, gh=self.broker.pins['github']['path'],
                token=self.environment.get('GH_TOKEN', ''), home=self.output / 'target-read-home', budget=self.budget)
            target = claim_reads.Reader('bijux/' + name, broker=broker, shared_requests=True,
                blob_cache=self.source_blobs, native_class=self.modules[-1].NativeAPI,
                closure=self.controller_api.closure, actions=tuple(self.controller_api.actions), source_revision=commit)
            trust = self.capability.trust.materialize(claim_reads.fresh_directory(self.output / 'trust'))
            self.proofs[key] = source.prepare(self.root, name, commit, run_id, attempt,
                api=target, source_bytes=Sources(target), metadata=target.metadata, modules=self.source_modules,
                parser=self.parser, trusted_root=trust, trusted_root_sha256=self.capability.trust.ROOT_SHA256)
        return self.proofs[key].fresh()

    def controller_history(self, root, admitted):
        if self.history is None:
            self.history = controller_history.History(api=self.controller_api, controller=admitted,
                source_bytes=Sources(self.controller_api), parser=self.parser, artifacts=self.modules[3],
                source_filter=lambda revision: current_epoch(self.root, revision))
        return self.history()

    def execute(self, request, environment):
        require(request.source_pipeline_id is None and
                (request.repository in {'bijux-std', 'bijux-iac'} or
                 request.repository in CONSUMER_DOCUMENTATION and request.workflow == 'deploy-docs'),
                'GitHub controller supports native foundations and selected consumer documentation')
        inventory = validated_inventory()
        request.validate(inventory)
        route = (documentation_destination(inventory, request.repository) if request.workflow == 'deploy-docs'
                 else {'repository': request.repository, 'path': None})
        target = route['repository']
        if request.repository in CONSUMER_DOCUMENTATION:
            require(target == request.repository,
                    'Consumer documentation must publish from its own accepted source')
            main = publication.default_public_reader(self.root, f'repos/bijux/{target}/commits/main')
            require(isinstance(main, dict) and main.get('sha') == request.commit,
                    'Consumer source must be its current GitHub main')
        commit = (request.commit if target == request.repository else
                  publication.default_public_reader(self.root, f'repos/bijux/{target}/commits/main').get('sha'))
        require(isinstance(commit, str) and re.fullmatch('[a-f0-9]{40}', commit),
                'Publication destination requires its exact current commit')
        identity = requests.operation_identity(request, {'repository': target, 'commit': commit, 'path': route['path']})
        self.prepared_identity = identity
        initial = {'version': 1, 'authority': 'manual-publication-request', 'status': 'operation-not-completed',
                   'operation': request.operation, 'controller': self.initial, 'operation_identity': identity,
                   'remote_writes': False, 'remote_write_attempted': False}
        self.journal(initial)
        scope = (require_new_github_source(request, lambda path: publication.default_public_reader(self.root, path))
                 if request.operation == 'dispatch' else None)
        def retain(receipt):
            require(receipt.get('operation_identity', identity) == identity,
                    'Publication destination changed after initial intent retention')
            receipt['operation_identity'] = identity
            if scope is not None:
                receipt['history_scope'] = scope
            return self.journal(receipt)
        self.entered_execution = True
        try:
            return publication.execute(request, root=self.root, environment=environment,
                controller_admitter=lambda _root, _environment: self.read_controller(),
                source_admitter=self.admit_source, history_reader=self.controller_history, retain=retain)
        except publication.PublicationFailure as error:
            receipt = error.receipt
            if (receipt.get('controller') is None and receipt.get('remote_writes') is False
                    and receipt.get('failed_stage') == 'controller-admission'
                    and not receipt.get('receipt_retention_failed')):
                receipt = {**receipt, 'controller': self.initial, 'operation_identity': identity,
                           'remote_write_attempted': False}
                retain(receipt)
                raise publication.PublicationFailure(receipt) from None
            raise
