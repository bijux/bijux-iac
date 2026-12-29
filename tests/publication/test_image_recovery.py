"""A failed publisher can settle only through live original no-copy proof."""
import copy
import hashlib
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from scripts.publication.images import claims, exclusion, recovery
from scripts.governance.transition.providers import InvocationBudget
from scripts.standards import source as git_source
from tests.publication import test_image_claims as claim_fixtures
from tests.publication import test_image_history as history_fixtures
from tests.publication import test_image_publisher as native_fixtures
from tests.publication import test_image_claim_verification as origin_fixtures
from tests.publication.fixtures import zip_files
from tests.validation.fixtures import modules


class ImageRecoveryTests(unittest.TestCase):
    def setUp(self):
        fixture = claim_fixtures.ImageClaimTests(); fixture.setUp()
        self.fixture = fixture; self.contract = fixture.contract
        self.image = fixture.image; self.claim = fixture.create()
        history = history_fixtures.ImageHistoryTests(); history.setUp()
        self.row = history.row(self.image)
        self.row['receipt'].update(publication_claim=copy.deepcopy(self.claim),
            publication_claim_sha256=claims.digest(self.claim), package_exclusion='retained',
            controller={'provider': 'github', 'commit_sha': self.claim['controller']['source_revision'],
                **{key: self.claim['controller'][key] for key in ('run_id', 'attempt', 'job_id')}},
            dispatch={'workflow_run_id': self.claim['publisher']['run_id']})
        self.next_image = history.bind(accepted_commit='f' * 40)
        self.technical = {'status': 'pre-copy-refusal', 'reason': 'unaddressable-parent-index',
            'request_sha256': self.claim['request_sha256'], 'claim_sha256': claims.digest(self.claim),
            'publisher': copy.deepcopy(self.claim['publisher']), 'protected_copy_reachable': False,
            'provider_authenticated': False, 'lease_release_authorized': False}
        self.observed = {'claim': {'status': 'verified', 'purpose': 'pre-copy-refusal',
            'claim': copy.deepcopy(self.claim), 'claim_sha256': claims.digest(self.claim),
            'writer_grants': False, 'origin': {'subject_sha256': 'e' * 64}},
            'technical': self.technical, 'registry': {'authenticated': True,
            'target': 'ghcr.io/bijux/bijux-std:v0.1.0', 'state': 'unavailable', 'digest': None}}

    def settle(self, row):
        return recovery.settlement(row, contract=self.contract,
                                   verify=lambda _: copy.deepcopy(self.observed))

    def test_live_settlement_preserves_old_ack_and_permits_only_a_different_request(self):
        original = copy.deepcopy(self.row)
        result = exclusion.available(self.next_image, {'complete': True, 'executions': [self.row]},
            contract=self.contract, verify_pre_copy=self.settle)
        self.assertTrue(result['decision']['dispatch_allowed'])
        self.assertEqual(result['settled_publishers'][0]['completion'], 'pre-copy-refusal')
        self.assertEqual(self.row, original)
        same = exclusion.available(self.image, {'complete': True, 'executions': [self.row]},
            contract=self.contract, verify_pre_copy=lambda _: self.fail('Identical ACK must deduplicate'))
        self.assertEqual(same['decision']['status'], 'already-dispatched')
        self.assertFalse(same['decision']['dispatch_allowed'])

    def test_saved_technical_report_expiry_or_registry_404_alone_never_settles(self):
        with self.assertRaises(ValueError):
            exclusion.available(self.next_image, {'complete': True, 'executions': [self.row]},
                                contract=self.contract)
        for key, value in [('claim', {}), ('technical', {}), ('registry', {})]:
            observed = {**self.observed, key: value}
            with self.subTest(key=key), self.assertRaises(ValueError):
                recovery.settlement(self.row, contract=self.contract, verify=lambda _: observed)
        for key, value in [('protected_copy_reachable', True), ('provider_authenticated', True),
                           ('lease_release_authorized', True), ('claim_sha256', 'f' * 64)]:
            self.observed['technical'] = {**self.technical, key: value}
            with self.subTest(key=key), self.assertRaises(ValueError): self.settle(self.row)

    def test_unknown_or_unretained_original_ack_cannot_borrow_a_no_copy_result(self):
        for key, value in [('remote_writes', None), ('remote_write_attempted', False),
                           ('package_exclusion', 'released'), ('dispatch', {'workflow_run_id': 99})]:
            row = copy.deepcopy(self.row); row['receipt'][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError): self.settle(row)

    def test_historical_signature_purpose_does_not_renew_copy_or_fake_release_success(self):
        kwargs = dict(image=self.image, contract=self.contract, expected_controller=self.fixture.controller,
            expected_publisher=self.fixture.publisher, now=self.fixture.now + 1200)
        result = claims.validate(self.claim, **kwargs, purpose='pre-copy-refusal',
            verify_pre_copy=lambda _: copy.deepcopy(self.technical))
        self.assertEqual(result, self.claim)
        for purpose in ('copy', 'release-receipt', 'pre-copy-refusal'):
            with self.subTest(purpose=purpose), self.assertRaises(ValueError):
                claims.validate(self.claim, **kwargs, purpose=purpose)

    def test_other_version_keeps_successful_publication_callback_and_cannot_borrow_pre_copy(self):
        history = history_fixtures.ImageHistoryTests(); history.setUp()
        earlier = history.bind(release_tag='v0.0.1'); row = history.row(earlier)
        observed = []
        def published(value):
            observed.append(value)
            identity = value['receipt']['operation_identity']
            return {'status': 'verified', 'operation_sha256': identity['sha256'], 'workflow_run_id': 41,
                'repository': 'bijux/bijux-std', 'workflow': self.contract.WORKFLOW,
                'source_revision': 'a' * 40, 'completion': 'published', 'origin_subject_sha256': 'e' * 64}
        result = exclusion.available(self.image, {'complete': True, 'executions': [row]},
            contract=self.contract, verify_completed=published,
            verify_pre_copy=lambda _: self.fail('Another version must retain completed-publication verification'))
        self.assertTrue(result['decision']['dispatch_allowed'])
        self.assertEqual(result['settled_publishers'][0]['completion'], 'published')
        self.assertEqual(len(observed), 1)

    def test_duplicate_ack_settles_once_and_conflicting_original_claim_custody_refuses(self):
        duplicate = copy.deepcopy(self.row); duplicate['execution'] = 'github:2:1'
        observed = []
        def settle(row):
            observed.append(row)
            return self.settle(row)
        result = exclusion.available(self.next_image, {'complete': True, 'executions': [self.row, duplicate]},
            contract=self.contract, verify_pre_copy=settle)
        self.assertTrue(result['decision']['dispatch_allowed'])
        self.assertEqual(len(observed), 1)
        self.assertEqual(len(result['settled_publishers']), 1)
        duplicate['receipt']['publication_claim']['issued_at'] += 1
        with self.assertRaisesRegex(ValueError, 'conflicting original claim'):
            exclusion.available(self.next_image, {'complete': True, 'executions': [self.row, duplicate]},
                                contract=self.contract, verify_pre_copy=settle)

    def test_two_different_acknowledged_runs_cannot_be_cleared_by_separate_settlements(self):
        duplicate = copy.deepcopy(self.row); duplicate['execution'] = 'github:2:1'
        duplicate['receipt']['publication_claim']['publisher']['run_id'] = 72
        duplicate['receipt']['publication_claim_sha256'] = claims.digest(duplicate['receipt']['publication_claim'])
        duplicate['receipt']['dispatch']['workflow_run_id'] = 72
        observed = []
        def settle(row):
            observed.append(row)
            self.assertEqual(len(observed), 1, 'Contradictory ACK must refuse before another settlement')
            return self.settle(row)
        with self.assertRaisesRegex(ValueError, 'Multiple downstream'):
            exclusion.available(self.next_image, {'complete': True, 'executions': [self.row, duplicate]},
                                contract=self.contract, verify_pre_copy=settle)
        self.assertEqual(len(observed), 1)

    def test_duplicate_boolean_native_identity_cannot_equal_the_original_integer_custody(self):
        for recompute in (False, True):
            duplicate = copy.deepcopy(self.row); duplicate['execution'] = 'github:2:1'
            duplicate['receipt']['publication_claim']['publisher']['attempt'] = True
            if recompute:
                duplicate['receipt']['publication_claim_sha256'] = claims.digest(duplicate['receipt']['publication_claim'])
            with self.subTest(recompute=recompute), self.assertRaisesRegex(ValueError, 'conflicting original claim'):
                exclusion.available(self.next_image, {'complete': True, 'executions': [self.row, duplicate]},
                                    contract=self.contract, verify_pre_copy=self.settle)


class FailedPublisherTests(unittest.TestCase):
    def setUp(self):
        fixture = native_fixtures.PublisherClaimStageTests(); fixture.setUp()
        self.fixture = fixture; self.subject = fixture.subject; self.contract = fixture.contract
        self.frame = copy.deepcopy(fixture.frame)
        fixture.queued(self.frame, check=True)
        self.expected = {'repository': self.subject['repository'], 'repository_id': self.subject['repository_id'],
            'owner_id': self.subject['owner_id'], 'source_revision': self.subject['source_revision'],
            'workflow': '.github/workflows/release-foundation-image.yml', 'run_id': 71, 'attempt': 1}
        for key in ('run', 'attempt'): self.frame[key].update(status='completed', conclusion='failure')
        for key, name in (('jobs', 'jobs'), ('checks', 'check_runs')):
            for row in self.frame[key][name]:
                row['status'] = 'completed'
                if row['name'] == 'image / promote':
                    row['conclusion'] = 'failure'; row['completed_at'] = '2026-12-28T19:00:05Z'
                elif row['name'] == 'image / release origin': row['conclusion'] = 'skipped'

    def invoke(self):
        return recovery.failed_publisher(self.frame, self.subject, contract=self.contract, expected=self.expected)

    def test_complete_failed_native_is_historical_observation_not_active_copy_authority(self):
        result = self.invoke()
        self.assertEqual(result['status'], 'completed')
        self.assertEqual(result['conclusion'], 'failure')
        self.assertEqual(result['promote_job_id'], 206)
        self.assertEqual(result['promote_check_id'], 106)
        with self.assertRaises(ValueError): self.fixture.invoke(self.frame)

    def test_wrong_attempt_check_app_actor_source_or_missing_owner_refuses(self):
        original = copy.deepcopy(self.frame)
        for changed in ('attempt', 'app', 'actor', 'source', 'missing', 'success', 'suite'):
            self.frame = copy.deepcopy(original)
            if changed == 'attempt': self.frame['jobs']['jobs'][0]['run_attempt'] = True
            elif changed == 'app': self.frame['checks']['check_runs'][0]['app']['id'] = 99
            elif changed == 'actor': self.frame['run']['actor']['id'] = 222414480
            elif changed == 'source': self.frame['run']['head_sha'] = 'e' * 40
            elif changed == 'missing': self.frame['jobs']['jobs'].pop()
            elif changed == 'suite': self.frame['checks']['check_runs'][0]['check_suite']['id'] = 99
            else: self.frame['jobs']['jobs'][5]['conclusion'] = 'success'
            with self.subTest(changed=changed), self.assertRaises(ValueError): self.invoke()


class HistoricalRecoveryAdapterTests(unittest.TestCase):
    """Represent signatures/provider replies; execute the complete owning composition."""
    def setUp(self):
        fixture = origin_fixtures.ImageClaimVerificationTests(); fixture.setUp()
        self.addCleanup(fixture.doCleanups); self.fixture = fixture
        failed = FailedPublisherTests(); failed.setUp(); self.failed = failed
        self.claim = fixture.claim; self.image = fixture.image; self.contract = fixture.contract
        self.contract.artifact_names = lambda run, attempt: {'layout': f'foundation-image-layout-{run}-{attempt}'}
        self.directory = fixture.directory.absolute(); self.events = []
        self.frame = copy.deepcopy(fixture.native)
        self.target_frame = copy.deepcopy(failed.frame)
        self.candidate_frame = {'repository': copy.deepcopy(self.target_frame['repository']),
                               'run': {'id': 7, 'run_attempt': 2, 'repository': {'id': 1212849789},
                                       'head_sha': 'a' * 40}}
        name = claims.artifact_name(self.image, contract=self.contract)
        self.rows = [{'id': 81, 'name': name}]
        self.layout_rows = [{'id': 91, 'name': 'foundation-image-layout-7-2'}]
        self.snapshots = []
        def controller_snapshot(_):
            self.snapshots.append('controller')
            return copy.deepcopy(self.frame)
        def target_snapshot(run):
            self.snapshots.append('publisher' if run == 71 else 'candidate')
            return copy.deepcopy(self.target_frame if run == 71 else self.candidate_frame)
        self.controller_api = SimpleNamespace(snapshot=controller_snapshot,
            pages=lambda *args: {'artifacts': copy.deepcopy(self.rows)}, reserve_expansion=lambda _: None,
            artifact=lambda *args, **kwargs: ({}, zip_files({name: path.read_bytes()
                for name, path in fixture.paths.items()})), metadata=lambda _: {})
        self.target_api = SimpleNamespace(snapshot=target_snapshot,
            pages=lambda *args: {'artifacts': copy.deepcopy(self.layout_rows)})
        technical = {'status': 'pre-copy-refusal', 'reason': 'unaddressable-parent-index',
            'request_sha256': self.claim['request_sha256'], 'claim_sha256': claims.digest(self.claim),
            'publisher': copy.deepcopy(self.claim['publisher']), 'protected_copy_reachable': False,
            'provider_authenticated': False, 'lease_release_authorized': False}
        def classify(subject, **arguments):
            self.assertEqual(arguments['claim'], self.claim)
            self.assertEqual(arguments['native']['promote_job_id'], 206)
            self.assertEqual(arguments['source_files'], {'shared/owned.py': b'controller'})
            self.events.append('classify'); return copy.deepcopy(technical)
        def extract(source, destination):
            self.assertEqual(source.read_bytes(), b'represented original content-addressed layout')
            destination.mkdir(); return destination
        def native(frame, subject, policy):
            self.assertEqual(frame['run']['id'], 7)
            self.assertEqual(subject['source_revision'], 'a' * 40)
            self.events.append('candidate-native')
        self.capability = SimpleNamespace(contracts=self.contract,
            trust=SimpleNamespace(ROOT_SHA256='f' * 64),
            recovery=SimpleNamespace(SOURCE_FILES={'shared/owned.py': 'e' * 64},
                                     extract_layout=extract, pre_copy_refusal=classify),
            verification=SimpleNamespace(native_candidate=native))
        def binary(meta, run, name, *, names, output):
            self.assertTrue(fixture.origins, 'Maintained claim signature must precede original layout use')
            self.assertEqual(meta['id'], 91); self.assertEqual(names, {'layout.tar'})
            output.mkdir(); (output / 'layout.tar').write_bytes(b'represented original content-addressed layout')
            self.events.append('binary')
        self.binary = SimpleNamespace(read=binary, budget=InvocationBudget(clock=lambda: 0.0))
        self.registry = {'authenticated': True, 'state': 'unavailable', 'digest': None,
                         'target': 'ghcr.io/bijux/bijux-std:v0.1.0'}
        self.verifier = recovery.Verifier(root=self.directory, image=self.image, capability=self.capability,
            controller_api=self.controller_api, target_api=self.target_api, binary=self.binary,
            modules=(None, object(), SimpleNamespace(population=fixture.family), modules()[3]),
            processes=SimpleNamespace(maintained=lambda module, *args, **kwargs: fixture.origin(*args, **kwargs)),
            parser=lambda value: {}, trusted_root=self.directory / 'trust', output=self.directory / 'history',
            read_registry=lambda _: copy.deepcopy(self.registry))
        history = history_fixtures.ImageHistoryTests(); history.setUp()
        self.row = history.row(self.image)
        self.row['receipt'].update(publication_claim=copy.deepcopy(self.claim),
            publication_claim_sha256=claims.digest(self.claim), package_exclusion='retained',
            controller={'provider': 'github', 'commit_sha': self.claim['controller']['source_revision'],
                **{key: self.claim['controller'][key] for key in ('run_id', 'attempt', 'job_id')}},
            dispatch={'workflow_run_id': 71})
        body = b'controller'
        graph = {'nodes': [{'kind': 'root', 'repository': claims.CONTROLLER['repository'],
            'revision': 'c' * 40, 'path': claims.CONTROLLER['workflow'],
            'sha256': hashlib.sha256(body).hexdigest()}]}
        captured = lambda *args: body
        captured.many = lambda keys: self.events.append('source-batch')
        self.patches = [patch.object(recovery, 'CONTROLLER_REVISION', 'c' * 40),
            patch.object(recovery, 'Sources', return_value=captured),
            patch.object(recovery, 'committed_inputs', return_value=fixture.inputs),
            patch.object(recovery, 'git', return_value=body),
            patch.object(recovery.claim_reads, 'source_closure', return_value=(graph, lambda *args: body))]
        for control in self.patches: control.start(); self.addCleanup(control.stop)

    def test_real_claim_consumer_runs_before_classifier_then_reuses_only_immutable_work(self):
        first = self.verifier(self.row)
        self.assertEqual(first['completion'], 'pre-copy-refusal')
        self.assertEqual(self.events[:4], ['candidate-native', 'binary', 'source-batch', 'classify'])
        self.assertEqual(self.events.count('classify'), 2)
        self.assertEqual({kind: self.snapshots.count(kind) for kind in set(self.snapshots)},
                         {'controller': 4, 'publisher': 2, 'candidate': 2})
        self.assertEqual(len(self.fixture.origins), 1)
        self.assertEqual(self.verifier(self.row), first)
        duplicate = copy.deepcopy(self.row); duplicate['execution'] = 'github:2:1'
        self.assertEqual(self.verifier(duplicate), first)
        self.assertEqual(len(self.fixture.origins), 1)
        self.assertEqual(self.events.count('binary'), 1)
        self.target_frame['run']['run_attempt'] = 2
        with self.assertRaisesRegex(ValueError, 'Original controller'): self.verifier(self.row)

    def test_final_registry_presence_or_original_artifact_drift_cannot_use_cached_origin(self):
        self.verifier(self.row)
        self.registry.update(state='present', digest='sha256:' + 'f' * 64)
        with self.assertRaisesRegex(ValueError, 'present, conflicting'): self.verifier(self.row)
        self.registry.update(state='unavailable', digest=None)
        self.rows[0]['id'] = 82
        with self.assertRaisesRegex(ValueError, 'Original controller'): self.verifier(self.row)

    def test_signature_refusal_prevents_layout_read_and_saved_report_never_constructs_proof(self):
        def refuse(*args, **kwargs): raise ValueError('represented maintained refusal')
        self.verifier.processes = SimpleNamespace(maintained=refuse)
        with self.assertRaisesRegex(ValueError, 'maintained refusal'): self.verifier(self.row)
        self.assertEqual(self.events, [])
        self.assertEqual(self.verifier.cache, {})

    def test_slow_registry_read_must_precede_complete_final_original_frames(self):
        self.verifier(self.row)
        for surface, value in ((self.frame, 'controller'), (self.target_frame, 'publisher'),
                               (self.candidate_frame, 'candidate')):
            original = copy.deepcopy(surface)
            def read(_):
                self.snapshots.clear()
                surface['run']['run_attempt'] += 1
                return copy.deepcopy(self.registry)
            self.verifier.read_registry = read
            with self.subTest(surface=value), self.assertRaises(ValueError):
                self.verifier(self.row)
            self.assertTrue(self.snapshots)
            surface.clear(); surface.update(original)

    def test_historical_substage_is_finite_and_survives_a_real_origin_boundary_refusal(self):
        stages=[];self.verifier.progress=stages.append
        def refused(*args,**kwargs):
            raise ValueError('Maintained execution-origin verification is unavailable or failed')
        self.verifier.processes=SimpleNamespace(maintained=refused)
        with self.assertRaisesRegex(ValueError,'Maintained execution-origin'):
            self.verifier(self.row)
        self.assertEqual(stages,['recovery-custody','recovery-controller-native','recovery-publisher-native',
            'recovery-claim-artifact','recovery-source-closure','recovery-source-inputs','recovery-origin'])
        self.assertFalse(self.events)
        with self.assertRaisesRegex(ValueError,'source-owned scope'):
            self.verifier.report('credential-sentinel')

    def test_another_historical_controller_source_or_receipt_owner_refuses_before_signature(self):
        with patch.object(recovery, 'CONTROLLER_REVISION', 'd' * 40), self.assertRaisesRegex(ValueError, 'affected controller revision'):
            self.verifier(self.row)
        self.row['receipt']['controller']['run_id'] = 52
        with self.assertRaisesRegex(ValueError, 'original signed-claim dispatch'):
            self.verifier(self.row)
        self.assertEqual(self.fixture.origins, [])
        self.assertEqual(self.events, [])


class HistoricalGitBudgetTests(unittest.TestCase):
    def setUp(self):
        self.clock = [0.0]; self.calls = []
        self.context = object.__new__(recovery.Verifier)
        self.context.binary = SimpleNamespace(budget=InvocationBudget(clock=lambda: self.clock[0]))
        self.body = b'bounded source'
        self.oid = hashlib.sha1(b'blob ' + str(len(self.body)).encode() + b'\0' + self.body).hexdigest()
        self.tree = b''.join(('100644 blob ' + self.oid + '\t' + name).encode() + b'\0'
                             for name in sorted(recovery.inputs.FILES))

    def transport(self, argv, **keywords):
        self.calls.append((argv, keywords['timeout']))
        if 'merge-base' in argv:
            self.clock[0] = 299.0; body = b''
        elif 'ls-tree' in argv:
            self.clock[0] = 299.5; body = self.tree
        else: body = self.body
        return SimpleNamespace(returncode=0, stdout=body)

    def test_every_historical_git_subprocess_uses_the_shared_remaining_deadline(self):
        with patch.object(git_source.subprocess, 'run', side_effect=self.transport):
            result = recovery.committed_inputs(Path('artifacts'), 'c' * 40, remaining=self.context.remaining)
        self.assertEqual(set(result), recovery.inputs.FILES)
        self.assertEqual([timeout for _, timeout in self.calls[:2]], [60, 1.0])
        self.assertTrue(all(timeout == 0.5 for _, timeout in self.calls[2:]))

    def test_expired_shared_deadline_refuses_before_another_git_process(self):
        def transport(argv, **keywords):
            value = self.transport(argv, **keywords)
            if 'ls-tree' in argv: self.clock[0] = 300
            return value
        with patch.object(git_source.subprocess, 'run', side_effect=transport), self.assertRaisesRegex(ValueError, 'deadline exhausted'):
            recovery.committed_inputs(Path('artifacts'), 'c' * 40, remaining=self.context.remaining)
        self.assertEqual(len(self.calls), 2)

    def test_default_git_bound_remains_sixty_seconds_and_invalid_bounds_never_execute(self):
        with patch.object(git_source.subprocess, 'run', return_value=SimpleNamespace(returncode=0, stdout='')) as execute:
            git_source.git(Path('artifacts'), 'status')
            self.assertEqual(execute.call_args.kwargs['timeout'], 60)
            for timeout in (0, -1, 61, True, float('nan')):
                with self.subTest(timeout=timeout), self.assertRaises(ValueError):
                    git_source.git(Path('artifacts'), 'status', timeout=timeout)
            self.assertEqual(execute.call_count, 1)


if __name__ == '__main__':
    unittest.main()
