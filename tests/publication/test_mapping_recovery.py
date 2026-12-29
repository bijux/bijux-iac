"""Original promotion evidence cannot grant a registry or asset writer."""
import copy
import hashlib
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from scripts.publication.images import claims, mapping_recovery, publisher
from scripts.publication.images import control
from scripts.publication.images.request import ImageRequest, canonical
from tests.publication import test_image_bootstrap as bootstrap_fixtures
from tests.publication import test_image_claims as claim_fixtures
from tests.publication import test_image_control as control_fixtures
from tests.publication import test_image_publisher as publisher_fixtures
from tests.publication import test_image_history as history_fixtures
from tests.publication import test_image_lifecycle as lifecycle_fixtures
from scripts.publication.images import lifecycle
from scripts.publication.github import claims as claim_cli


class MappingRepairRequestTests(unittest.TestCase):
    def setUp(self):
        fixture = claim_fixtures.ImageClaimTests(); fixture.setUp()
        self.fixture = fixture; self.contract = fixture.contract
        self.inputs = {**fixture.image.inputs(), 'operation': 'repair-mapping'}
        self.code = 'f' * 40

    def bind(self, signer=None):
        return ImageRequest.bind('bijux-std', self.inputs, contract=self.contract, signer_revision=signer)

    def test_same_eight_inputs_bind_image_and_independently_selected_repair_signer(self):
        image = self.bind(self.code)
        self.assertEqual(len(image.inputs()), 8)
        self.assertNotIn('signer_revision', image.inputs())
        subject = image.subject(contract=self.contract)
        self.assertEqual(subject['source_revision'], self.inputs['accepted_commit'])
        self.assertEqual(subject['signer_revision'], self.code)
        self.assertEqual(ImageRequest.from_identity(image.identity(contract=self.contract), contract=self.contract), image)
        other = self.bind('e' * 40)
        self.assertNotEqual(other.identity(contract=self.contract), image.identity(contract=self.contract))
        self.assertEqual(other.release_key(contract=self.contract), image.release_key(contract=self.contract))

    def test_missing_or_untyped_signer_and_normal_operation_context_injection_refuse(self):
        for value in (None, '', True, 'main', 'a' * 39):
            with self.subTest(value=value), self.assertRaises(ValueError): self.bind(value)
        with self.assertRaises(ValueError):
            ImageRequest.bind('bijux-std', self.fixture.image.inputs(), contract=self.contract, signer_revision=self.code)
        identity = self.bind(self.code).identity(contract=self.contract)
        identity['request']['subject']['signer_revision'] = 'e' * 40
        with self.assertRaises(ValueError): ImageRequest.from_identity(identity, contract=self.contract)

    def test_control_requires_separately_supplied_context_and_keeps_raw_input_width(self):
        fixture = control_fixtures.ImageControlRequestTests(); fixture.setUp()
        env = {**fixture.environment, control.FIELD: json.dumps(self.inputs),
               'PUBLICATION_TARGET_COMMIT': self.code}
        with self.assertRaises(ValueError): control.ControlRequest.from_environment(env, contract=self.contract)
        request = control.ControlRequest.from_environment(env, contract=self.contract, signer_revision=self.code)
        self.assertEqual(request.image.signer_revision, self.code)
        self.assertEqual(len(request.image.inputs()), 8)
        self.assertEqual(canonical(request.image.inputs()), request.image.payload)


class MappingRecoveryNativeTests(unittest.TestCase):
    def setUp(self):
        fixture = bootstrap_fixtures.TerminalBootstrapNativeTests(); fixture.setUp()
        self.frame = fixture.frame; self.subject = fixture.fixture.subject; self.contract = fixture.fixture.contract
        claim = claim_fixtures.ImageClaimTests(); claim.setUp(); self.claim = claim.create()
        for key in ('run', 'attempt'): self.frame[key].update(conclusion='failure')
        origin = self.frame['jobs']['jobs'][-1]
        origin.update(conclusion='failure', started_at='2026-12-28T19:00:06Z', completed_at='2026-12-28T19:00:08Z')
        self.frame['checks']['check_runs'][-1].update(conclusion='failure')
        self.steps = [
            'Authorize current admitted image promotion',
            'Independently pull the public digest and compare with source',
            'Attest immutable release mapping',
            'Retain maintained release signature',
            'Publish immutable version mapping without replacement',
        ]
        origin['steps'] = [{'name': name, 'status': 'completed',
                            'conclusion': 'failure' if name == self.steps[-1] else 'success'} for name in self.steps]
        self.origin = origin
        self.enterContext(patch.object(mapping_recovery, 'ORIGINAL_CONTROLLER', self.claim['controller']['source_revision']))
        self.enterContext(patch.object(mapping_recovery, 'ORIGINAL_CLAIM', claims.digest(self.claim)))

    def invoke(self):
        return mapping_recovery.prior_publisher(self.frame, claim=self.claim, subject=self.subject, contract=self.contract)

    def test_exact_original_successful_copy_and_failed_mapping_are_readonly_facts(self):
        result = self.invoke()
        self.assertEqual(result['publisher'], self.claim['publisher'])
        self.assertEqual(result['original_signer_conclusion'], 'failure')
        for name in ('writer_grants', 'registry_copy_authorized', 'asset_write_authorized'):
            self.assertIs(result[name], False)

    def test_changed_original_claim_or_subject_is_not_an_admitted_repair(self):
        for field in ('issued_at', 'source_revision', 'subject'):
            original, subject = copy.deepcopy(self.claim), copy.deepcopy(self.subject)
            if field == 'issued_at': self.claim[field] += 1
            elif field == 'source_revision': self.claim['controller'][field] = 'f' * 40
            else: self.subject['image_digest'] = 'sha256:' + 'f' * 64
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, 'recorded'): self.invoke()
            self.claim, self.subject = original, subject

    def test_missing_owner_foreign_app_attempt_and_failed_copy_refuse(self):
        for mode in ('owner', 'app', 'attempt', 'copy', 'candidate', 'origin-time'):
            original = copy.deepcopy(self.frame)
            if mode == 'owner': self.frame['jobs']['jobs'].pop()
            elif mode == 'app': self.frame['checks']['check_runs'][0]['app']['id'] = 1
            elif mode == 'attempt': self.frame['run']['run_attempt'] = 2
            elif mode == 'copy':
                self.frame['jobs']['jobs'][-2]['conclusion'] = 'failure'
                self.frame['checks']['check_runs'][-2]['conclusion'] = 'failure'
            elif mode == 'candidate': self.frame['jobs']['jobs'][1]['conclusion'] = 'success'
            else: self.frame['jobs']['jobs'][-1]['started_at'] = '2026-12-28T19:00:01Z'
            with self.subTest(mode=mode), self.assertRaises(ValueError): self.invoke()
            self.frame = original; self.origin = self.frame['jobs']['jobs'][-1]

    def test_public_pull_attestation_retention_and_exact_failed_step_are_mandatory(self):
        for index in range(len(self.steps)):
            original = copy.deepcopy(self.origin['steps'])
            self.origin['steps'][index]['conclusion'] = 'skipped'
            with self.subTest(step=self.steps[index]), self.assertRaisesRegex(ValueError, 'exact qualified'): self.invoke()
            self.origin['steps'] = original
        self.origin['steps'].append(copy.deepcopy(self.origin['steps'][0]))
        with self.assertRaisesRegex(ValueError, 'distinct'): self.invoke()

    def test_generic_terminal_bootstrap_does_not_accept_mapping_failure(self):
        with self.assertRaises(ValueError):
            publisher.terminal(self.frame, self.subject, contract=self.contract,
                               expected=self.claim['publisher'], conclusion='failure')


class MappingRepairClaimTests(unittest.TestCase):
    def setUp(self):
        fixture = claim_fixtures.ImageClaimTests(); fixture.setUp()
        self.fixture = fixture; self.contract = fixture.contract; self.code = 'f' * 40
        raw = {**fixture.image.inputs(), 'operation': 'repair-mapping',
               'accepted_commit': mapping_recovery.ORIGINAL_IMAGE_SOURCE,
               'image_digest': mapping_recovery.ORIGINAL_IMAGE_DIGEST}
        self.image = ImageRequest.bind('bijux-std', raw, contract=self.contract, signer_revision=self.code)
        self.publisher = {**fixture.publisher, 'source_revision': self.code}
        self.subject = self.image.subject(contract=self.contract)

    def create(self, lifetime=600):
        return claims.create(self.image, contract=self.contract, controller_identity=self.fixture.controller,
            publisher_identity=self.publisher, issued_at=self.fixture.now, expires_at=self.fixture.now + lifetime)

    def observe(self, claim):
        return {'schema_version': 1, 'status': 'verified', 'request_sha256': claim['request_sha256'],
            'original_publisher': copy.deepcopy(mapping_recovery.ORIGINAL_PUBLISHER),
            'original_claim_sha256': mapping_recovery.ORIGINAL_CLAIM,
            'original_promotion_receipt_sha256': mapping_recovery.ORIGINAL_PROMOTION_RECEIPT,
            'mapping_sha256': mapping_recovery.ORIGINAL_MAPPING,
            'image_source_revision': mapping_recovery.ORIGINAL_IMAGE_SOURCE,
            'signer_source_revision': self.code, 'image_digest': mapping_recovery.ORIGINAL_IMAGE_DIGEST}

    def validate(self, value, **changes):
        options = dict(image=self.image, contract=self.contract, expected_controller=self.fixture.controller,
            expected_publisher=self.publisher, now=self.fixture.now + 599, purpose='mapping-repair',
            verify_mapping_repair=self.observe)
        options.update(changes)
        return claims.validate(value, **options)

    def test_repair_only_window_binds_new_signer_and_original_image(self):
        value = self.create()
        self.assertEqual(self.validate(value), value)
        self.assertEqual(value['publisher']['source_revision'], self.code)
        self.assertEqual(value['request']['subject']['source_revision'], mapping_recovery.ORIGINAL_IMAGE_SOURCE)
        self.assertEqual(claims.intent(self.image, self.contract)['intent']['source_commit'], self.code)
        self.assertEqual(claims.MAX_LIFETIME, 300)
        for lifetime in (0, 601):
            with self.subTest(lifetime=lifetime), self.assertRaises(ValueError): self.create(lifetime)
        for now in (self.fixture.now + 600, self.fixture.now - 1):
            with self.subTest(now=now), self.assertRaises(ValueError): self.validate(value, now=now)

    def test_repair_never_grants_copy_or_expired_receipt_purposes(self):
        value = self.create()
        for purpose in ('copy', 'release-receipt', 'pre-copy-refusal', 'bootstrap-receipt'):
            with self.subTest(purpose=purpose), self.assertRaisesRegex(ValueError, 'cannot grant copy'):
                self.validate(value, purpose=purpose)
        normal = self.fixture.create()
        with self.assertRaisesRegex(ValueError, 'cannot grant copy'):
            self.fixture.validate(normal, purpose='mapping-repair', verify_mapping_repair=self.observe)

    def test_saved_or_changed_original_proof_refuses(self):
        value = self.create()
        for callback in (None, self.observe(value), True):
            with self.subTest(callback=type(callback).__name__), self.assertRaises(ValueError):
                self.validate(value, verify_mapping_repair=callback)
        for key, body in (('schema_version', True), ('mapping_sha256', 'a' * 64),
                ('signer_source_revision', 'e' * 40), ('original_claim_sha256', 'a' * 64),
                ('original_publisher', {**mapping_recovery.ORIGINAL_PUBLISHER, 'attempt': 2}),
                ('writer_grants', True)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.validate(value, verify_mapping_repair=lambda claim: {**self.observe(claim), key: body})


class MappingRepairPublisherTests(unittest.TestCase):
    def setUp(self):
        fixture = publisher_fixtures.PublisherClaimStageTests(); fixture.setUp()
        self.contract = fixture.contract; self.frame = fixture.receipt()
        self.subject = {**fixture.subject, 'operation': 'repair-mapping', 'signer_revision': 'f' * 40}
        for key in ('run', 'attempt'): self.frame[key]['head_sha'] = 'f' * 40
        for row in self.frame['jobs']['jobs'] + self.frame['checks']['check_runs']:
            row['head_sha'] = 'f' * 40
            if row['name'] == publisher.JOBS[5]:
                row.update(status='completed', conclusion='skipped')

    def invoke(self):
        return publisher.observe(self.frame, self.subject, contract=self.contract,
                                 run_id=71, attempt=1, purpose='mapping-repair')

    def test_current_repair_owner_runs_new_code_and_never_runs_copy(self):
        self.assertEqual(self.invoke()['source_revision'], 'f' * 40)
        for mode in ('missing', 'copy', 'image-source', 'owner', 'app', 'attempt'):
            original = copy.deepcopy(self.frame)
            if mode == 'missing': self.frame['jobs']['jobs'].pop(); self.frame['jobs']['total_count'] -= 1
            elif mode == 'copy':
                self.frame['jobs']['jobs'][5]['conclusion'] = 'success'
                self.frame['checks']['check_runs'][5]['conclusion'] = 'success'
            elif mode == 'image-source': self.frame['run']['head_sha'] = self.subject['source_revision']
            elif mode == 'owner': self.frame['jobs']['jobs'][-1]['status'] = 'completed'
            elif mode == 'app': self.frame['checks']['check_runs'][-1]['app']['id'] = 1
            else: self.frame['jobs']['jobs'][-1]['run_attempt'] = 2
            with self.subTest(mode=mode), self.assertRaises(ValueError): self.invoke()
            self.frame = original

    def test_repair_stage_cannot_validate_ordinary_promotion(self):
        self.subject.pop('signer_revision'); self.subject['operation'] = 'promote'
        with self.assertRaises(ValueError): self.invoke()

    def test_cli_stage_uses_code_revision_and_only_release_origin_for_mapping_repair(self):
        environment = {'GITHUB_REPOSITORY': self.subject['repository'],
            'GITHUB_REPOSITORY_ID': str(self.subject['repository_id']),
            'GITHUB_REPOSITORY_OWNER_ID': str(self.subject['owner_id']),
            'GITHUB_EVENT_NAME': 'workflow_dispatch', 'GITHUB_REF': 'refs/heads/main',
            'GITHUB_SHA': self.subject['signer_revision'], 'GITHUB_RUN_ID': '71',
            'GITHUB_RUN_ATTEMPT': '1', 'GITHUB_JOB': 'release_origin'}
        claim_cli.invocation(self.subject, run_id=71, attempt=1, purpose='mapping-repair', environment=environment)
        for key, value in (('GITHUB_SHA', self.subject['source_revision']), ('GITHUB_JOB', 'promote'),
                           ('GITHUB_RUN_ATTEMPT', '2'), ('GITHUB_REPOSITORY_ID', '1223469411')):
            with self.subTest(key=key), self.assertRaises(ValueError):
                claim_cli.invocation(self.subject, run_id=71, attempt=1, purpose='mapping-repair',
                                     environment={**environment, key: value})
        with self.assertRaises(ValueError):
            claim_cli.invocation(self.subject, run_id=71, attempt=1, purpose='copy', environment=environment)


class MappingRepairHistoryTests(MappingRepairClaimTests):
    def setUp(self):
        super().setUp()
        self.history = history_fixtures.ImageHistoryTests(); self.history.setUp()
        self.history.contract = self.contract
        original = ImageRequest.bind('bijux-std', {**self.image.inputs(), 'operation': 'promote'}, contract=self.contract)
        controller = {**self.fixture.controller, 'source_revision': mapping_recovery.ORIGINAL_CONTROLLER,
                      'run_id': 52501570109, 'attempt': 1}
        self.original_claim = claims.create(original, contract=self.contract, controller_identity=controller,
            publisher_identity=mapping_recovery.ORIGINAL_PUBLISHER,
            issued_at=self.fixture.now, expires_at=self.fixture.now + 300)
        self.row = self.history.row(original)
        self.row['receipt'].update(status='claim-issued', operation='dispatch',
            operation_identity=claims.intent(original, self.contract),
            publication_claim=self.original_claim, publication_claim_sha256=claims.digest(self.original_claim),
            dispatch={'workflow_run_id': mapping_recovery.ORIGINAL_PUBLISHER['run_id']},
            package_exclusion='retained', settled_publishers=[])
        self.enterContext(patch.object(mapping_recovery, 'ORIGINAL_CLAIM', claims.digest(self.original_claim)))
        self.enterContext(patch.object(mapping_recovery, 'SETTLED_CLAIMS', frozenset()))
        self.capability = SimpleNamespace(contracts=self.contract, mapping_recovery=SimpleNamespace(
            recorded=lambda subject: {'original_request': original.subject(contract=self.contract)}))
        self.calls = 0

    def live(self, row):
        self.calls += 1
        self.assertEqual(row, self.row)
        return {'repair': self.observe(self.create()), 'origin_subject_sha256': 'a' * 64}

    def reduce(self, *rows, verify=None):
        digest = hashlib.sha256(canonical(self.row['receipt'])).hexdigest()
        with patch.object(mapping_recovery, 'ORIGINAL_RECEIPT', digest):
            return mapping_recovery.available(self.image, {'complete': True, 'executions': list(rows)},
                capability=self.capability, verify=self.live if verify is None else verify)

    def repair_row(self):
        row = self.history.row(self.image, execution='github:repair:1')
        value = self.create()
        row['receipt'].update(operation_identity=claims.intent(self.image, self.contract),
            publication_claim=value, publication_claim_sha256=claims.digest(value),
            dispatch={'workflow_run_id': value['publisher']['run_id']})
        return row

    def test_original_ack_stays_held_and_live_proof_allows_only_one_mapping_dispatch(self):
        value = self.reduce(self.row)
        self.assertTrue(value['decision']['dispatch_allowed'])
        self.assertEqual(self.calls, 1)
        self.assertEqual(self.row['receipt']['package_exclusion'], 'retained')
        self.assertFalse(self.reduce(self.row, self.repair_row())['decision']['dispatch_allowed'])

    def test_unknown_other_publisher_and_changed_original_custody_refuse(self):
        for mode in ('unknown', 'other-version', 'different-repair', 'changed-original', 'missing-original'):
            rows = [copy.deepcopy(self.row)]
            if mode == 'unknown': rows.append(self.history.row(outcome='unknown', execution='github:other:1'))
            elif mode == 'other-version':
                row = self.repair_row(); row['receipt']['foundation_image_request']['request']['subject']['release_tag'] = 'v0.2.0'
                rows.append(row)
            elif mode == 'different-repair':
                row = self.repair_row(); value = row['receipt']['publication_claim']
                value['request']['subject']['signer_revision'] = 'e' * 40
                row['receipt']['publication_claim_sha256'] = claims.digest(value); rows.append(row)
            elif mode == 'changed-original': rows[0]['receipt']['settled_publishers'] = [{'unverified': True}]
            else: rows = []
            with self.subTest(mode=mode), self.assertRaises(ValueError): self.reduce(*rows)

    def test_duplicate_same_ack_deduplicates_but_another_run_and_typed_custody_refuse(self):
        duplicate = copy.deepcopy(self.row); duplicate['execution'] = 'github:duplicate:1'
        self.assertTrue(self.reduce(self.row, duplicate)['decision']['dispatch_allowed'])
        self.assertEqual(self.calls, 1)
        for mode in ('run', 'bool'):
            row = copy.deepcopy(duplicate)
            if mode == 'run': row['receipt']['dispatch']['workflow_run_id'] += 1
            else: row['receipt']['publication_claim']['publisher']['attempt'] = True
            with self.subTest(mode=mode), self.assertRaises(ValueError): self.reduce(self.row, row)

    def test_saved_verdict_cannot_replace_live_original_signature_and_effect_callback(self):
        with self.assertRaises(ValueError): self.reduce(self.row, verify={'status': 'verified'})
        with self.assertRaises(ValueError): self.reduce(self.row, verify=lambda _: {'repair': self.observe(self.create())})


class MappingRepairLifecycleTests(unittest.TestCase):
    def setUp(self):
        fixture = lifecycle_fixtures.ImageLifecycleTests(); fixture.setUp()
        self.fixture = fixture; self.addCleanup(fixture.doCleanups)
        fixture.image = ImageRequest.bind('bijux-std', {**fixture.image.inputs(), 'operation': 'repair-mapping'},
                                          contract=fixture.contract, signer_revision='f' * 40)
        fixture.source['commit'] = 'f' * 40; fixture.publisher['source_revision'] = 'f' * 40
        self.reads = []

    def lease(self, census):
        self.reads.append(copy.deepcopy(census))
        return {'decision': {'dispatch_allowed': True, 'status': 'unclaimed'},
                'settled_publishers': [{'represented': 'live original proof boundary'}]}

    def test_repair_keeps_asset_only_identity_and_600_second_claim_after_final_history(self):
        result = self.fixture.run_image(verify_mapping_history=self.lease)
        self.assertEqual(len(self.reads), 2)
        claim = result['publication_claim']
        self.assertEqual(claim['expires_at'] - claim['issued_at'], 600)
        self.assertEqual(claim['publisher']['source_revision'], 'f' * 40)
        self.assertEqual(claim['request']['subject']['source_revision'], 'a' * 40)
        self.assertEqual(result['operation_identity']['intent']['source_commit'], 'f' * 40)
        self.assertEqual(len([row for row in self.fixture.calls if row[0] == 'POST']), 1)

    def test_missing_live_history_or_old_image_used_as_current_code_cannot_dispatch(self):
        with self.assertRaises(ValueError): self.fixture.run_image()
        self.fixture.source['commit'] = 'a' * 40
        with self.assertRaises(lifecycle.Failure): self.fixture.run_image(verify_mapping_history=self.lease)
        self.assertFalse(any(row[0] == 'POST' for row in self.fixture.calls))

    def test_final_history_latency_cannot_borrow_stale_repair_source(self):
        def drift(census):
            result = self.lease(census)
            if len(self.reads) == 2: self.fixture.source['commit'] = 'e' * 40
            return result
        with self.assertRaises(lifecycle.Failure): self.fixture.run_image(verify_mapping_history=drift)
        self.assertFalse(any(row[0] == 'POST' for row in self.fixture.calls))
