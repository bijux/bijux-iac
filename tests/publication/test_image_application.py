"""Run the owning composition with real durable lifecycle and controlled providers."""
from contextlib import ExitStack
import copy
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from scripts.governance.transition.providers import InvocationBudget
from scripts.publication.credentials import ACTOR, ACTOR_ID, APP_ID
from scripts.publication.images import application, control, lifecycle
from tests.publication import test_image_lifecycle as fixtures
from tests.publication import test_image_source_proofs as source_fixtures
from tests.validation.fixtures import modules


class ImageApplicationTests(unittest.TestCase):
    def setUp(self):
        fixture = fixtures.ImageLifecycleTests(); fixture.setUp(); self.addCleanup(fixture.doCleanups)
        self.fixture = fixture; self.events = []; self.posts = []; self.issued = []
        context = object.__new__(application.Controller); self.context = context
        context.root = self.fixture.path.parent.absolute(); context.output = context.root / 'read-only'; context.output.mkdir()
        context.initial = {**fixture.controller, 'workflow_id': 41}; context.initial_used = False
        context.request = control.ControlRequest('dispatch', fixture.image, 10, 1)
        context.source_blobs = object()
        context.budget = InvocationBudget(clock=lambda: 0); context.http_calls = 0; context.registry_reads = 0
        context.environment = {'BIJUX_PUBLICATION_APP_ID': str(APP_ID), 'BIJUX_PUBLICATION_ACTOR_ID': str(ACTOR_ID),
            'BIJUX_PUBLICATION_INSTALLATION_ID': '912', 'GH_TOKEN': 'represented-owning-read-token'}
        context.journal = lifecycle.Journal(fixture.path); context.checkout = context.root
        context.modules = modules(); context.parser = json.loads; context.processes = SimpleNamespace()
        context.controller_api = source_fixtures.API('bijux-iac'); context.controller_api.head = 'c' * 40
        context.failure_readers = {'controller': context.controller_api}
        context.controller_api.closure = 'represented-accepted-closure'; context.controller_api.actions = ()
        context.broker = SimpleNamespace(pins={'github': {'path': '/qualified/gh'}}, execute=context.budget)
        self.target = source_fixtures.API('bijux-std')
        self.target.metadata = lambda repository: {}
        path = '.github/workflows/release-foundation-image.yml'
        self.target.workflows[path.rsplit('/', 1)[-1]] = {'id': 71, 'path': path, 'state': 'active'}
        self.publishing = {'id': 71, 'run_attempt': 1, 'repository': {'id': 1212849789}, 'head_sha': 'a' * 40,
            'head_branch': 'main', 'event': 'workflow_dispatch', 'path': path, 'workflow_id': 71,
            'actor': {'id': ACTOR_ID, 'login': ACTOR}, 'triggering_actor': {'id': ACTOR_ID},
            'status': 'queued', 'conclusion': None}
        request = self.target.request
        self.target.request = lambda route: copy.deepcopy(self.publishing) if route == '/actions/runs/71' else request(route)
        self.value = {'schema_version': 1, 'target': 'ghcr.io/bijux/bijux-std:v0.1.0',
            'authenticated': True, 'complete': True, 'state': 'absent', 'digest': None, 'media_type': None, 'body': None}
        self.proof = SimpleNamespace(summary=lambda: copy.deepcopy(fixture.source),
            result={'status': 'represented-maintained-proof'}, fresh=lambda: self.record('source', fixture.source))
        self.candidate = SimpleNamespace(summary=lambda: {'status': 'verified-candidate', 'workflow_id': 71},
            fresh=lambda: self.record('candidate', {}))
        self.policy = {'BIJUX_FOUNDATION_IMAGE_PUBLICATION_ENABLED': 'true',
            'BIJUX_FOUNDATION_CONTROLLER_REVISION': 'c' * 40, 'BIJUX_PUBLICATION_ACTOR_ID': str(ACTOR_ID)}
        def read(path):
            if path == 'users/' + ACTOR: return {'id': ACTOR_ID, 'login': ACTOR, 'type': 'Bot'}
            return {'value': self.policy[path.rsplit('/', 1)[-1]]}
        def dispatch(image, **kwargs):
            state = json.loads(fixture.path.read_bytes())
            self.assertEqual(state['status'], 'dispatching'); self.assertTrue(state['remote_write_attempted'])
            self.posts.append(image); return {'workflow_run_id': 71}
        self.app = SimpleNamespace(repository='bijux-std', _api=SimpleNamespace(_token='represented-scoped-app-token'),
            read=read, dispatch_image=dispatch)
        self.registry = SimpleNamespace(read=lambda path: self.record('registry', self.value),
            public_pull=lambda path, digest: self.record('public', {'graph': {'image_digest': digest}}))
        context.capability = SimpleNamespace(contracts=fixture.contract,
            trust=SimpleNamespace(ROOT_SHA256='f' * 64, materialize=lambda path: path),
            promotion=SimpleNamespace(registry_fact=lambda value, subject: value),
            bootstrap=SimpleNamespace(verify_public_digest=lambda value, subject: value))
        self.history = SimpleNamespace(observation=lambda: {'legacy_history': 'unavailable'})
        class History:
            def __call__(_self): return {'complete': True, 'executions': []}
            def observation(_self): return {'legacy_history': 'unavailable'}
        self.history = History()

    def record(self, name, value):
        self.events.append(name); return copy.deepcopy(value)

    def run_control(self):
        context = self.context
        with ExitStack() as stack:
            stack.enter_context(patch.object(application.client, 'installation_client', return_value=self.app))
            self.proof_broker = stack.enter_context(patch.object(application.claim_reads, 'Broker', return_value=context.broker))
            self.proof_reader = stack.enter_context(patch.object(application.claim_reads, 'Reader', return_value=self.target))
            stack.enter_context(patch.object(application.source, 'prepare', return_value=self.proof))
            stack.enter_context(patch.object(application.candidate, 'prepare', return_value=self.candidate))
            self.binary_reader = stack.enter_context(patch.object(application.artifacts, 'CandidateArtifacts', return_value=SimpleNamespace()))
            self.registry_factory = stack.enter_context(patch.object(application.registry, 'open_reader', return_value=self.registry))
            stack.enter_context(patch.object(application.controller_history, 'History', return_value=self.history))
            stack.enter_context(patch.object(application.controller, 'admit',
                side_effect=lambda *args, **kwargs: self.record('controller', context.initial)))
            stack.enter_context(patch.object(application.issuer, 'emit',
                side_effect=lambda root, image, claim, **kwargs: self.issued.append(claim) or {'retained': True}))
            return context.run('/represented/existing-private-key')

    def test_real_journal_claim_sequence_checks_slow_registry_before_final_native_sources(self):
        result = self.run_control()
        self.assertEqual(result['status'], 'claim-issued'); self.assertEqual(len(self.posts), 1)
        self.assertEqual(len(self.issued), 1)
        self.assertEqual(self.proof_broker.call_args.kwargs['token'], 'represented-owning-read-token')
        self.assertIs(self.proof_reader.call_args.kwargs['blob_cache'], self.context.source_blobs)
        self.assertEqual(self.binary_reader.call_args.args[1], 'represented-owning-read-token')
        last_registry = len(self.events) - 1 - self.events[::-1].index('registry')
        self.assertEqual(self.events[last_registry + 1:], ['public', 'source', 'controller', 'candidate'])
        self.assertEqual(self.events.count('candidate'), 1)
        states = [json.loads(path.read_bytes()) for path in (self.fixture.path.parent / 'receipt-history').glob('*.json')]
        self.assertIn('operation-not-completed', {state['status'] for state in states})
        self.assertIn('dispatching', {state['status'] for state in states})
        self.assertTrue(all('represented-scoped-app-token' not in json.dumps(state) for state in states))

    def test_registry_latency_cannot_borrow_stale_source_or_controller_before_post(self):
        for changed in ('source', 'controller'):
            with self.subTest(changed=changed):
                self.setUp(); reads = []
                def registry(path):
                    reads.append(path)
                    if len(reads) == 2:
                        (self.target if changed == 'source' else self.context.controller_api).head = 'f' * 40
                    return copy.deepcopy(self.value)
                self.registry.read = registry
                with self.assertRaises(lifecycle.Failure): self.run_control()
                self.assertEqual(self.posts, []); self.assertEqual(self.issued, [])

    def test_promotion_requires_public_fullgraph_before_any_post_with_no_credential_fallback(self):
        def unavailable(path, digest):
            raise ValueError('represented private namespace; no public graph')
        self.registry.public_pull = unavailable
        with self.assertRaises(lifecycle.Failure): self.run_control()
        self.assertEqual(self.posts, []); self.assertEqual(self.issued, [])
        calls = self.registry_factory.call_args_list
        self.assertEqual(calls[0].kwargs['token'], 'represented-owning-read-token')
        self.assertIsNone(calls[1].kwargs['token']); self.assertIsNone(calls[1].kwargs['actor'])

    def test_digest_bootstrap_can_start_with_unavailable_namespace_without_public_claim(self):
        from scripts.publication.images.request import ImageRequest
        image = ImageRequest.bind('bijux-std', {**self.fixture.image.inputs(), 'operation': 'bootstrap'},
                                  contract=self.fixture.contract)
        self.context.request = control.ControlRequest('dispatch', image, 10, 1)
        self.value.update(state='unavailable', complete=False)
        result = self.run_control()
        self.assertEqual(result['status'], 'claim-issued')
        self.assertEqual(result['publication_claim']['request']['subject']['operation'], 'bootstrap')
        self.assertNotIn('public', self.events)
        self.assertEqual(self.registry_factory.call_count, 1)

    def test_public_graph_latency_cannot_borrow_source_or_controller_before_post(self):
        for changed in ('source', 'controller'):
            with self.subTest(changed=changed):
                self.setUp(); reads = []
                def public(path, digest):
                    reads.append(path)
                    if len(reads) == 2:
                        (self.target if changed == 'source' else self.context.controller_api).head = 'f' * 40
                    return {'graph': {'image_digest': digest}}
                self.registry.public_pull = public
                with self.assertRaises(lifecycle.Failure): self.run_control()
                self.assertEqual(self.posts, []); self.assertEqual(self.issued, [])

    def test_public_graph_observation_cannot_overrun_the_shared_controller_deadline(self):
        def public(path, digest):
            self.context.budget.clock = lambda: 300.0
            return {'graph': {'image_digest': digest}}
        self.registry.public_pull = public
        with self.assertRaises(lifecycle.Failure) as failure: self.run_control()
        self.assertEqual(self.posts, []); self.assertEqual(self.issued, [])
        self.assertFalse(failure.exception.receipt['remote_write_attempted'])
        self.assertFalse(failure.exception.receipt['remote_writes'])

    def test_inactive_policy_and_expired_global_budget_have_no_dispatch(self):
        self.policy['BIJUX_FOUNDATION_IMAGE_PUBLICATION_ENABLED'] = ''
        with self.assertRaises(lifecycle.Failure): self.run_control()
        self.assertEqual(self.posts, [])
        self.context.budget.clock = lambda: 300
        with self.assertRaises(ValueError): self.context.remaining()
        self.context.budget.clock = lambda: 0; self.context.budget.calls = 512
        with self.assertRaises(ValueError): self.context.reserve_http()

    def test_credential_verification_stops_before_candidate_registry_and_target_dispatch(self):
        self.context.request = control.ControlRequest('verify-credential', self.fixture.image, 10, 1)
        result = self.run_control()
        self.assertEqual(result['status'], 'credential-verified')
        self.assertEqual(self.events, []); self.assertEqual(self.posts, [])
        self.assertFalse(result['remote_writes'])
        with self.assertRaisesRegex(ValueError, 'cannot repeat'): self.run_control()

    def test_aggregate_http_accounting_shares_the_real_invocation_ceiling(self):
        self.context.budget.calls = 511
        self.context.reserve_http()
        self.assertEqual(self.context.budget.calls, 512)
        with self.assertRaises(ValueError): self.context.reserve_http()
        self.assertEqual(self.context.budget.calls, 512)

    def test_github_publication_never_invokes_retired_gitlab_transport(self):
        from scripts.publication import retirement
        with patch.object(retirement, 'observe_retirement', side_effect=AssertionError('retired GitLab gate')), \
             patch.object(retirement, 'observe_archived_sources', side_effect=AssertionError('retired GitLab archive read')):
            result = self.run_control()
        self.assertEqual(result['status'], 'claim-issued')
        self.assertEqual(result['destination_admission']['current_writer_boundary']['legacy_execution_history'], 'unavailable')

    def test_final_combined_admission_cannot_be_replaced_by_a_saved_boolean(self):
        with patch.object(application.lifecycle, 'execute') as execute:
            execute.side_effect = lambda *args, **kwargs: self.assertTrue(callable(kwargs['final_admission'])) or {
                'status': 'represented-composition-only', 'operation': 'dispatch', 'remote_writes': False}
            self.run_control()
            self.assertTrue(callable(execute.call_args.kwargs['final_admission']))

    def test_actual_accepted_trust_materializer_receives_an_owned_physical_directory(self):
        import hashlib
        from scripts.inventory.repositories import ROOT
        from scripts.io.source import source_bytes
        from scripts.standards.source import git
        relative='.bijux/shared/bijux-gh/scripts/foundation_image/trust.py'
        path=ROOT/relative;body=source_bytes(path)
        self.assertEqual(body,git(ROOT,'show','HEAD:'+relative,binary=True))
        namespace={'__file__':str(path)}
        exec(compile(body,str(path),'exec'),namespace)
        self.context.capability.trust=SimpleNamespace(**namespace)
        self.assertFalse((self.context.output/'trust').exists())
        result=self.run_control()
        self.assertEqual(result['status'],'claim-issued')
        trust=self.context.output/'trust/trusted-root.jsonl'
        self.assertEqual(hashlib.sha256(trust.read_bytes()).hexdigest(),namespace['ROOT_SHA256'])
        self.assertEqual(trust.stat().st_mode&0o777,0o444)
        self.assertEqual(trust.parent.stat().st_mode&0o777,0o700)

    def test_existing_trust_output_is_preserved_and_cannot_be_reused(self):
        directory=self.context.output/'trust';directory.mkdir()
        marker=directory/'preserve.txt';marker.write_bytes(b'owned-existing-evidence')
        with self.assertRaisesRegex(ValueError,'fresh ordinary'):
            self.run_control()
        self.assertEqual(marker.read_bytes(),b'owned-existing-evidence')
        self.assertEqual(self.posts,[])
