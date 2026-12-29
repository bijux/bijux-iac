"""Original promotion evidence cannot grant a registry or asset writer."""
import copy
import json
import unittest
from unittest.mock import patch

from scripts.publication.images import claims, mapping_recovery, publisher
from scripts.publication.images import control
from scripts.publication.images.request import ImageRequest, canonical
from tests.publication import test_image_bootstrap as bootstrap_fixtures
from tests.publication import test_image_claims as claim_fixtures
from tests.publication import test_image_control as control_fixtures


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
               'PUBLICATION_TARGET_COMMIT': self.inputs['accepted_commit']}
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
