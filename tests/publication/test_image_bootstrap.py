"""Digest-only publication retains its own typed claim and durable exclusion."""
import copy
import hashlib
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from scripts.publication.images import bootstrap, claims, control, exclusion, history, publisher
from scripts.publication.images.request import ImageRequest, canonical
from scripts.standards.source import git
from tests.publication import test_image_claims as claim_fixtures
from tests.publication import test_image_history as history_fixtures
from tests.publication import test_image_lifecycle as lifecycle_fixtures
from tests.publication import test_image_control as control_fixtures
from tests.publication import test_image_client as client_fixtures
from tests.publication import test_image_publisher as native_fixtures


class BootstrapAdmissionTests(unittest.TestCase):
    def setUp(self):
        self.fixture = claim_fixtures.ImageClaimTests(); self.fixture.setUp()
        self.contract = self.fixture.contract
        self.image = ImageRequest.bind('bijux-std', {
            **self.fixture.image.inputs(), 'operation': 'bootstrap'}, contract=self.contract)

    def test_bootstrap_has_distinct_typed_identity_and_the_same_package_exclusion_key(self):
        promote = self.fixture.image
        self.assertNotEqual(self.image.identity(contract=self.contract), promote.identity(contract=self.contract))
        self.assertEqual(self.image.release_key(contract=self.contract), promote.release_key(contract=self.contract))
        self.assertEqual(claims.intent(self.image, self.contract), claims.intent(promote, self.contract))
        value = claims.create(self.image, contract=self.contract,
            controller_identity=self.fixture.controller, publisher_identity=self.fixture.publisher,
            issued_at=self.fixture.now, expires_at=self.fixture.now + 300)
        self.assertEqual(value['request']['subject']['operation'], 'bootstrap')
        claims.validate(value, image=self.image, contract=self.contract,
            expected_controller=self.fixture.controller, expected_publisher=self.fixture.publisher,
            now=self.fixture.now + 1)
        with self.assertRaises(ValueError):
            claims.validate(value, image=self.image, contract=self.contract,
                expected_controller=self.fixture.controller, expected_publisher=self.fixture.publisher,
                now=self.fixture.now + 300)

    def test_controller_keeps_the_exact_eight_owner_fields_and_independent_source_proof(self):
        fixture = control_fixtures.ImageControlRequestTests(); fixture.setUp()
        environment = {**fixture.environment, control.FIELD: json.dumps(self.image.inputs())}
        actual = control.ControlRequest.from_environment(environment, contract=self.contract)
        self.assertEqual(actual.image, self.image)
        self.assertEqual((actual.source_run_id, actual.source_run_attempt), (71, 2))

    def test_lifecycle_fsyncs_bootstrap_intent_before_one_post_and_retains_its_claim(self):
        fixture = lifecycle_fixtures.ImageLifecycleTests(); fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        fixture.image = self.image
        actual = fixture.run_image()
        self.assertEqual(actual['status'], 'claim-issued')
        self.assertEqual(actual['package_exclusion'], 'retained')
        self.assertEqual(actual['publication_claim']['request']['subject']['operation'], 'bootstrap')
        self.assertEqual(len([row for row in fixture.calls if row[0] == 'POST']), 1)

    def test_scoped_app_posts_exact_bootstrap_payload_once_without_new_permissions(self):
        fixture = client_fixtures.ImageDispatchClientTests(); fixture.setUp()
        self.assertEqual(fixture.client.dispatch_image(self.image, contract=self.contract), {'workflow_run_id': 71})
        self.assertEqual(fixture.wire.requests, [('POST',
            '/repos/bijux/bijux-std/actions/workflows/release-foundation-image.yml/dispatches',
            {'ref': 'main', 'inputs': self.image.inputs()}, {'expected': 200})])

    def test_same_bootstrap_ack_deduplicates_but_unknown_copy_never_releases(self):
        fixture = history_fixtures.ImageHistoryTests(); fixture.setUp()
        row = fixture.row(self.image)
        result = history.reconcile(self.image, {'complete': True, 'executions': [row]}, contract=self.contract)
        self.assertEqual(result['status'], 'already-dispatched')
        self.assertFalse(result['dispatch_allowed'])
        for image in (self.image, self.fixture.image):
            with self.subTest(operation=image.inputs()['operation']), self.assertRaises(ValueError):
                history.reconcile(image, {'complete': True,
                    'executions': [fixture.row(self.image, outcome='unknown')]}, contract=self.contract)


class BootstrapSettlementTests(unittest.TestCase):
    def setUp(self):
        fixture = BootstrapAdmissionTests(); fixture.setUp()
        self.fixture = fixture; self.contract = fixture.contract
        self.bootstrap = fixture.image; self.promote = fixture.fixture.image
        self.claim = claims.create(self.bootstrap, contract=self.contract,
            controller_identity=fixture.fixture.controller, publisher_identity=fixture.fixture.publisher,
            issued_at=fixture.fixture.now, expires_at=fixture.fixture.now + 300)
        history_fixture = history_fixtures.ImageHistoryTests(); history_fixture.setUp()
        self.row = history_fixture.row(self.bootstrap)
        self.row['receipt'].update(publication_claim=copy.deepcopy(self.claim),
            publication_claim_sha256=claims.digest(self.claim), package_exclusion='retained',
            controller={'provider': 'github', 'commit_sha': self.claim['controller']['source_revision'],
                **{key: self.claim['controller'][key] for key in ('run_id', 'attempt', 'job_id')}},
            dispatch={'workflow_run_id': self.claim['publisher']['run_id']})
        self.effect = {'status': 'verified', 'request_sha256': self.claim['request_sha256'],
            'claim_sha256': claims.digest(self.claim), 'publisher': copy.deepcopy(self.claim['publisher']),
            'image_digest': self.bootstrap.subject(contract=self.contract)['image_digest'],
            'bootstrap_job_id': 201, 'bootstrap_check_id': 101,
            'bootstrap_receipt_sha256': 'f' * 64, 'public_graph_sha256': 'e' * 64}
        self.origin = {'status': 'verified', 'purpose': 'bootstrap-receipt', 'writer_grants': False,
            'claim': copy.deepcopy(self.claim), 'claim_sha256': claims.digest(self.claim),
            'origin': {'subject_sha256': 'd' * 64}}
        self.capability = SimpleNamespace(contracts=self.contract)

    def settle(self, row):
        return bootstrap.settlement(row, image=self.promote, capability=self.capability,
            verify=lambda _: {'claim': copy.deepcopy(self.origin), 'effect': copy.deepcopy(self.effect)})

    def available(self, *rows, **options):
        return exclusion.available(self.promote, {'complete': True, 'executions': list(rows or [self.row])},
            contract=self.contract, **{'verify_bootstrap': self.settle, **options})

    def test_live_terminal_public_bootstrap_allows_only_matching_promote_and_preserves_custody(self):
        original = copy.deepcopy(self.row)
        result = self.available()
        self.assertTrue(result['decision']['dispatch_allowed'])
        self.assertEqual(result['settled_publishers'][0]['completion'], 'public-bootstrap')
        self.assertEqual(self.row, original)
        for key, value in [('accepted_commit', 'f' * 40), ('candidate_run', '8'),
                           ('image_digest', 'sha256:' + 'f' * 64), ('candidate_evidence_sha256', 'f' * 64)]:
            changed = ImageRequest.bind('bijux-std', {**self.promote.inputs(), key: value}, contract=self.contract)
            with self.subTest(key=key), self.assertRaises(ValueError):
                bootstrap.settlement(self.row, image=changed, capability=self.capability,
                    verify=lambda _: self.fail('A different candidate cannot use bootstrap completion'))

    def test_missing_live_proof_or_changed_claim_and_unknown_write_never_settles(self):
        with self.assertRaises(ValueError): self.available(verify_bootstrap=None)
        for key, value in [('remote_writes', None), ('remote_write_attempted', False),
                           ('package_exclusion', 'released'), ('publication_claim_sha256', 'f' * 64)]:
            row = copy.deepcopy(self.row); row['receipt'][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError): self.available(row)
        for key, value in [('purpose', 'copy'), ('writer_grants', True), ('claim_sha256', 'f' * 64)]:
            original = self.origin; self.origin = {**original, key: value}
            with self.subTest(key=key), self.assertRaises(ValueError): self.available()
            self.origin = original

    def test_distinct_bootstrap_and_promote_ack_can_share_legacy_intent_but_not_typed_request(self):
        fixture = history_fixtures.ImageHistoryTests(); fixture.setUp()
        promoted = fixture.row(self.promote, execution='github:2:1')
        promoted['receipt']['dispatch']['workflow_run_id'] = 72
        self.assertEqual(self.row['receipt']['operation_identity'], promoted['receipt']['operation_identity'])
        result = self.available(self.row, promoted)
        self.assertEqual(result['decision']['status'], 'already-dispatched')
        self.assertEqual(result['decision']['acknowledged_run_ids'], [72])
        self.assertFalse(result['decision']['dispatch_allowed'])

    def test_duplicate_bootstrap_custody_verifies_once_and_contradictory_runs_refuse(self):
        duplicate = copy.deepcopy(self.row); duplicate['execution'] = 'github:2:1'; calls = []
        def observe(row):
            calls.append(row)
            return self.settle(row)
        result = self.available(self.row, duplicate, verify_bootstrap=observe)
        self.assertTrue(result['decision']['dispatch_allowed']); self.assertEqual(len(calls), 1)
        duplicate['receipt']['dispatch']['workflow_run_id'] = 72
        with self.assertRaisesRegex(ValueError, 'Multiple downstream'):
            self.available(self.row, duplicate)

    def test_session_reuses_signature_work_but_refreshes_completion_at_every_boundary(self):
        verifier = object.__new__(bootstrap.Verifier)
        verifier.cache = {}; verifier.remaining = Mock(return_value=200)
        fresh = Mock(return_value=copy.deepcopy(self.effect))
        verifier.prepare = Mock(return_value=(copy.deepcopy(self.origin), fresh, copy.deepcopy(self.effect)))
        first = verifier.observe(self.row)
        self.assertEqual(first['effect'], self.effect)
        verifier.prepare.assert_called_once_with(self.row)
        fresh.assert_not_called()
        verifier.observe(self.row)
        fresh.assert_called_once_with(self.claim)
        fresh.side_effect = ValueError('represented later public or native unavailability')
        with self.assertRaises(ValueError): verifier.observe(self.row)
        self.assertEqual(verifier.prepare.call_count, 1)

    def test_expired_claim_has_only_readonly_terminal_purpose_with_positive_effect(self):
        arguments = dict(image=self.bootstrap, contract=self.contract,
            expected_controller=self.claim['controller'], expected_publisher=self.claim['publisher'],
            now=self.claim['expires_at'] + 100)
        with self.assertRaises(ValueError): claims.validate(self.claim, **arguments, purpose='copy')
        with self.assertRaises(ValueError): claims.validate(self.claim, **arguments, purpose='bootstrap-receipt')
        claims.validate(self.claim, **arguments, purpose='bootstrap-receipt', verify_bootstrap=lambda _: self.effect)
        for key, value in [('bootstrap_job_id', True), ('bootstrap_check_id', 0),
                           ('public_graph_sha256', 'g' * 64), ('claim_sha256', 'f' * 64)]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                claims.validate(self.claim, **arguments, purpose='bootstrap-receipt',
                    verify_bootstrap=lambda _: {**self.effect, key: value})


class BootstrapControllerSourceTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(dir=Path('artifacts')); self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).absolute(); git(self.root, 'init', '--quiet')
        (self.root / 'owned').write_text('initial')
        self.initial = self.commit()
        workflow = self.root / claims.CONTROLLER['workflow']; workflow.parent.mkdir(parents=True)
        workflow.write_text('source-owned bootstrap workflow\n')
        pin = self.root / '.github/standards/bijux-std.sha'; pin.parent.mkdir(parents=True)
        pin.write_text('a' * 40 + '\n')
        self.previous = self.commit()
        (self.root / 'owned').write_text('current source maintenance')
        self.current = self.commit()
        fixture = BootstrapAdmissionTests(); fixture.setUp()
        self.claim = claims.create(fixture.image, contract=fixture.contract,
            controller_identity={**fixture.fixture.controller, 'source_revision': self.previous},
            publisher_identity=fixture.fixture.publisher, issued_at=fixture.fixture.now,
            expires_at=fixture.fixture.now + 300)
        self.enterContext(patch.object(bootstrap, 'RETAINED_CONTROLLER', self.previous))
        self.enterContext(patch.object(bootstrap, 'RETAINED_CLAIM', claims.digest(self.claim)))

    def commit(self):
        git(self.root, 'add', '--', '.')
        git(self.root, '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
            'commit', '--quiet', '-m', 'record owned bootstrap source')
        return git(self.root, 'rev-parse', 'HEAD')

    def check(self, *, claim=None, current=None, remaining=lambda: 12):
        bootstrap.controller_source(self.root, claim or self.claim, current or self.current, remaining)

    def test_exact_recorded_claim_uses_real_git_ancestor_with_unchanged_workflow_and_pin(self):
        self.check()
        self.check(current=self.previous)

    def test_arbitrary_historical_claim_and_unrelated_revision_refuse_before_git(self):
        for field in ('issued_at', 'source_revision'):
            value = copy.deepcopy(self.claim)
            if field == 'issued_at': value[field] += 1
            else: value['controller'][field] = 'f' * 40
            with self.subTest(field=field), patch.object(bootstrap, 'git') as transport:
                with self.assertRaisesRegex(ValueError, 'recorded'): self.check(claim=value)
                transport.assert_not_called()

    def test_changed_workflow_or_pin_nonancestor_and_exhausted_deadline_refuse(self):
        with self.assertRaises(ValueError): self.check(current=self.initial)
        with self.assertRaises(ValueError): self.check(remaining=lambda: 0)
        for name in (claims.CONTROLLER['workflow'], '.github/standards/bijux-std.sha'):
            path = self.root / name; original = path.read_bytes(); path.write_bytes(b'changed source\n')
            changed = self.commit()
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, 'source changed'): self.check(current=changed)
            path.write_bytes(original); self.commit()


class TerminalBootstrapNativeTests(unittest.TestCase):
    def setUp(self):
        fixture = native_fixtures.PublisherClaimStageTests(); fixture.setUp()
        fixture.queued(fixture.frame, check=True)
        self.fixture = fixture; self.frame = fixture.frame
        for key in ('run', 'attempt'): self.frame[key].update(status='completed', conclusion='success')
        for kind, member in (('jobs', 'jobs'), ('checks', 'check_runs')):
            for row in self.frame[kind][member]:
                row.update(status='completed', conclusion='success' if row['name'] in
                    ('image / prepare', 'image / promote') else 'skipped')
                if row['conclusion'] == 'success': row['completed_at'] = '2026-12-28T19:00:05Z'
        self.expected = {key: fixture.subject[key] for key in
                        ('repository', 'repository_id', 'owner_id', 'source_revision')}
        self.expected.update(workflow='.github/workflows/release-foundation-image.yml', run_id=71, attempt=1)

    def invoke(self):
        return publisher.terminal(self.frame, self.fixture.subject, contract=self.fixture.contract,
                                  expected=self.expected, conclusion='success')

    def test_terminal_bootstrap_requires_prepare_and_copy_success_and_positive_other_skips(self):
        self.assertEqual(self.invoke()['conclusion'], 'success')
        for mode in ('missing', 'failure', 'release-started', 'app', 'attempt'):
            original = copy.deepcopy(self.frame)
            if mode == 'missing': self.frame['jobs']['jobs'].pop()
            elif mode == 'failure': self.frame['run']['conclusion'] = 'failure'
            elif mode == 'release-started': self.frame['jobs']['jobs'][-1]['conclusion'] = 'success'
            elif mode == 'app': self.frame['checks']['check_runs'][0]['app']['id'] = 1
            else: self.frame['jobs']['jobs'][0]['run_attempt'] = True
            with self.subTest(mode=mode), self.assertRaises(ValueError): self.invoke()
            self.frame = original


class BootstrapOriginAdapterTests(unittest.TestCase):
    def setUp(self):
        from tests.publication import test_image_claim_verification as origin_fixtures
        from tests.publication.fixtures import zip_files
        from tests.validation.fixtures import modules
        fixture = origin_fixtures.ImageClaimVerificationTests(); fixture.setUp()
        self.addCleanup(fixture.doCleanups); self.origin = fixture
        settlement = BootstrapSettlementTests(); settlement.setUp(); self.settlement = settlement
        self.claim = settlement.claim; self.row = settlement.row; self.events = []
        fixture.paths['claim.json'].write_bytes(canonical(self.claim) + b'\n')
        native = TerminalBootstrapNativeTests(); native.setUp(); self.native = native.frame
        self.controller = copy.deepcopy(fixture.native)
        self.controller_rows = [{'id': 81, 'name': claims.artifact_name(settlement.bootstrap, contract=settlement.contract)}]
        self.target_rows = [{'id': 91, 'name': 'foundation-image-bootstrap-71-1'}]
        self.receipt = {'request': settlement.bootstrap.subject(contract=settlement.contract),
                        'status': 'awaiting-public-visibility'}
        self.registry = {'authenticated': True, 'state': 'absent', 'complete': True}
        self.public = {'authenticated': False, 'complete': True, 'graph': {'image_digest': 'sha256:' + 'b' * 64}}
        def snapshot(name, value):
            self.events.append(name); return copy.deepcopy(value)
        self.controller_api = SimpleNamespace(snapshot=lambda _: snapshot('controller', self.controller),
            pages=lambda *args: {'artifacts': copy.deepcopy(self.controller_rows)}, reserve_expansion=lambda _: None,
            artifact=lambda *args, **kwargs: ({}, zip_files({name: path.read_bytes()
                for name, path in fixture.paths.items()})), metadata=lambda _: {})
        self.target_api = SimpleNamespace(snapshot=lambda _: snapshot('publisher', self.native),
            pages=lambda *args: {'artifacts': copy.deepcopy(self.target_rows)}, reserve_expansion=lambda _: None,
            artifact=lambda *args, **kwargs: ({}, zip_files({'bootstrap.json': canonical(self.receipt) + b'\n'})))
        self.capability = SimpleNamespace(contracts=settlement.contract, trust=SimpleNamespace(ROOT_SHA256='f' * 64),
            bootstrap=SimpleNamespace(verify_receipt=lambda value, **kwargs: value,
                                      verify_public_digest=lambda value, subject: value))
        def registry(subject):
            self.events.append('registry'); return copy.deepcopy(self.registry)
        def public(subject):
            self.assertTrue(fixture.origins, 'Maintained origin must precede bootstrap effect use')
            self.events.append('public'); return copy.deepcopy(self.public)
        self.verifier = bootstrap.Verifier(root=fixture.directory.absolute(), image=settlement.promote,
            capability=self.capability, controller_revision='c' * 40, controller_api=self.controller_api,
            target_api=self.target_api, modules=(None, object(), SimpleNamespace(population=fixture.family), modules()[3]),
            processes=SimpleNamespace(maintained=lambda module, *args, **kwargs: fixture.origin(*args, **kwargs)),
            parser=lambda value: {}, trusted_root=fixture.directory / 'trust', output=fixture.directory / 'bootstrap-origin',
            remaining=lambda: 200, read_registry=registry, read_public=public)
        body = b'controller'
        graph = {'nodes': [{'kind': 'root', 'repository': claims.CONTROLLER['repository'],
            'revision': 'c' * 40, 'path': claims.CONTROLLER['workflow'], 'sha256': hashlib.sha256(body).hexdigest()}]}
        self.patches = [patch.object(bootstrap, 'git', return_value=body),
            patch.object(bootstrap.recovery, 'committed_inputs', return_value=fixture.inputs),
            patch.object(bootstrap.claim_reads, 'source_closure', return_value=(graph, lambda *args: body)),
            patch.object(bootstrap.source, 'current', side_effect=lambda api, repo, sha: self.events.append('source:' + repo))]
        for value in self.patches: value.start(); self.addCleanup(value.stop)

    def test_real_claim_and_archive_consumers_cache_origin_but_refresh_public_effect_and_native(self):
        first = self.verifier(self.row)
        self.assertEqual(first['completion'], 'public-bootstrap')
        self.assertEqual(len(self.origin.origins), 1)
        self.assertEqual(self.events.count('public'), 1)
        self.assertEqual(self.events[-4:], ['controller', 'publisher', 'source:bijux/bijux-iac', 'source:bijux/bijux-std'])
        self.assertEqual(self.verifier(self.row), first)
        self.assertEqual(len(self.origin.origins), 1)
        self.assertEqual(self.events.count('public'), 2)
        self.native['run']['run_attempt'] = 2
        with self.assertRaisesRegex(ValueError, 'publisher highest attempt'): self.verifier(self.row)

    def test_slow_public_read_cannot_use_old_native_or_artifact_catalogue_and_signature_refusal_blocks(self):
        self.verifier(self.row)
        for changed in ('controller', 'publisher', 'artifacts'):
            controller = copy.deepcopy(self.controller); native = copy.deepcopy(self.native)
            rows = copy.deepcopy(self.target_rows)
            def public(subject):
                if changed == 'controller': self.controller['run']['run_attempt'] += 1
                elif changed == 'publisher': self.native['run']['run_attempt'] += 1
                else: self.target_rows[0]['id'] += 1
                return copy.deepcopy(self.public)
            self.verifier.read_public = public
            with self.subTest(changed=changed), self.assertRaises(ValueError): self.verifier(self.row)
            self.controller.clear(); self.controller.update(controller)
            self.native.clear(); self.native.update(native)
            self.target_rows[:] = rows
        self.verifier.controller_revision = 'd' * 40; self.verifier.cache.clear()
        with self.assertRaisesRegex(ValueError, 'independently recorded controller'): self.verifier(self.row)
        self.assertEqual(len(self.origin.origins), 1)


if __name__ == '__main__':
    unittest.main()
