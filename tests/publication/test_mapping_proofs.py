"""Exercise maintained claim/archive composition with represented external replies."""
import copy
import hashlib
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from scripts.publication.images import claims, mapping_proofs, mapping_recovery
from scripts.publication.images.request import ImageRequest, canonical
from tests.publication import test_image_claim_verification as origin_fixtures
from tests.publication.fixtures import zip_files
from tests.validation.fixtures import modules


class MappingProofTests(unittest.TestCase):
    def setUp(self):
        fixture = origin_fixtures.ImageClaimVerificationTests(); fixture.setUp()
        self.addCleanup(fixture.doCleanups); self.fixture = fixture
        self.claim = fixture.claim; self.controller = copy.deepcopy(fixture.native)
        self.target = {'run': {'id': 71, 'run_attempt': 1}, 'repository': {
            'id': 1212849789, 'full_name': 'bijux/bijux-std', 'owner': {'id': 222414480, 'login': 'bijux'},
            'default_branch': 'main', 'private': False, 'archived': False, 'disabled': False}}
        self.image = ImageRequest.bind('bijux-std', {**fixture.image.inputs(), 'operation': 'repair-mapping'},
                                       contract=fixture.contract, signer_revision='f' * 40)
        self.row = {'execution': 'github:51:2', 'receipt': {'publication_claim': self.claim,
            'foundation_image_request': fixture.image.identity(contract=fixture.contract)}}
        self.events = []; self.receipt = {'represented': 'actual owning promotion interpreter boundary'}
        self.claim_rows = [{'id': 81, 'name': claims.artifact_name(fixture.image, contract=fixture.contract)}]
        self.target_rows = [{'id': 91, 'name': 'foundation-image-promotion-71-1'}]
        self.registry = {'authenticated': True, 'state': 'present'}
        self.public = {'authenticated': False, 'complete': True, 'graph': {'image_digest': 'sha256:' + 'b' * 64}}
        self.api = SimpleNamespace(snapshot=lambda _: copy.deepcopy(self.controller),
            pages=lambda *args: {'artifacts': copy.deepcopy(self.claim_rows)}, reserve_expansion=lambda _: None,
            artifact=lambda *args, **kwargs: ({}, zip_files({name: path.read_bytes() for name, path in fixture.paths.items()})),
            metadata=lambda _: {})
        self.target_api = SimpleNamespace(snapshot=lambda _: copy.deepcopy(self.target),
            pages=lambda *args: {'artifacts': copy.deepcopy(self.target_rows)}, reserve_expansion=lambda _: None,
            artifact=lambda *args, **kwargs: ({}, zip_files({'promotion.json': canonical(self.receipt) + b'\n'})))
        def known(subject):
            return {'original_publisher': copy.deepcopy(self.claim['publisher']),
                'original_claim_sha256': claims.digest(self.claim),
                'original_promotion_receipt_sha256': hashlib.sha256(canonical(self.receipt) + b'\n').hexdigest(),
                'mapping_sha256': 'a' * 64, 'image_source_revision': 'a' * 40,
                'signer_source_revision': 'f' * 40, 'image_digest': 'sha256:' + 'b' * 64}
        def promotion(value, **kwargs):
            self.assertEqual(kwargs['expected_publisher'], self.claim['publisher'])
            self.assertEqual(kwargs['claim_sha256'], claims.digest(self.claim))
            if kwargs['registry'] != self.registry: raise ValueError('changed live registry')
            return value
        def public(value, subject):
            if value != self.public: raise ValueError('incomplete public graph')
            return value
        self.capability = SimpleNamespace(contracts=fixture.contract, trust=SimpleNamespace(ROOT_SHA256='f' * 64),
            promotion=SimpleNamespace(verify_receipt=promotion), bootstrap=SimpleNamespace(verify_public_digest=public),
            mapping_recovery=SimpleNamespace(recorded=known, verify_report=lambda value, subject: value))
        def read_registry(subject):
            self.assertTrue(fixture.origins, 'Maintained origin must precede use of promotion effects')
            self.events.append('registry'); return copy.deepcopy(self.registry)
        def read_public(subject):
            self.events.append('public'); return copy.deepcopy(self.public)
        self.verifier = mapping_proofs.Verifier(root=fixture.directory.absolute(), image=self.image,
            capability=self.capability, controller_revision='d' * 40, controller_api=self.api,
            target_api=self.target_api, modules=(None, object(), SimpleNamespace(population=fixture.family), modules()[3]),
            processes=SimpleNamespace(maintained=lambda module, *args, **kwargs: fixture.origin(*args, **kwargs)),
            parser=lambda value: {}, trusted_root=fixture.directory / 'trust',
            output=fixture.directory / 'mapping-proof', remaining=lambda: 200,
            read_registry=read_registry, read_public=read_public)
        body = b'controller'; graph = {'nodes': [{'kind': 'root', 'repository': claims.CONTROLLER['repository'],
            'revision': 'c' * 40, 'path': claims.CONTROLLER['workflow'], 'sha256': hashlib.sha256(body).hexdigest()}]}
        def git(root, *arguments, **kwargs):
            if arguments[0] == 'show' and arguments[1].endswith('bijux-std.sha'): return 'a' * 40
            return body
        changes = [patch.object(mapping_recovery, 'ORIGINAL_CONTROLLER', 'c' * 40),
            patch.object(mapping_recovery, 'ORIGINAL_IMAGE_SOURCE', 'a' * 40),
            patch.object(mapping_recovery, 'ORIGINAL_PROMOTION_RECEIPT', hashlib.sha256(canonical(self.receipt) + b'\n').hexdigest()),
            patch.object(mapping_recovery, 'custody', side_effect=lambda row, **kwargs: copy.deepcopy(self.claim)),
            patch.object(mapping_recovery, 'prior_publisher', return_value={'promotion_job_id': 206, 'promotion_check_id': 106}),
            patch.object(mapping_proofs, 'git', side_effect=git),
            patch.object(mapping_proofs.recovery, 'committed_inputs', return_value=fixture.inputs),
            patch.object(mapping_proofs.claim_reads, 'source_closure', return_value=(graph, lambda *args: body)),
            patch.object(mapping_proofs.source, 'current', side_effect=lambda api, repo, sha: self.events.append('current:' + sha))]
        for change in changes: self.enterContext(change)

    def test_maintained_signature_is_reused_but_public_registry_native_and_code_refresh(self):
        first = self.verifier(self.row)
        self.assertEqual(first['repair']['signer_source_revision'], 'f' * 40)
        self.assertEqual(len(self.fixture.origins), 1)
        self.assertEqual(self.events.count('public'), 1)
        self.assertEqual(self.verifier(self.row), first)
        self.assertEqual(len(self.fixture.origins), 1)
        self.assertEqual(self.events.count('public'), 2)
        self.assertEqual(self.events[-2:], ['current:' + 'd' * 40, 'current:' + 'f' * 40])

    def test_changed_target_or_original_receipt_catalogue_after_slow_public_read_refuses(self):
        self.verifier(self.row)
        for changed in ('target', 'controller', 'artifacts'):
            target = copy.deepcopy(self.target); controller = copy.deepcopy(self.controller)
            rows = copy.deepcopy(self.target_rows)
            def public(subject):
                if changed == 'target': self.target['run']['run_attempt'] += 1
                elif changed == 'controller': self.controller['run']['run_attempt'] += 1
                else: self.target_rows[0]['id'] += 1
                return copy.deepcopy(self.public)
            self.verifier.read_public = public
            with self.subTest(changed=changed), self.assertRaises(ValueError): self.verifier(self.row)
            self.target, self.controller, self.target_rows = target, controller, rows

    def test_signature_refusal_never_creates_cached_verdict(self):
        def refuse(*args, **kwargs): raise ValueError('represented maintained signature refusal')
        self.verifier.processes = SimpleNamespace(maintained=refuse)
        with self.assertRaisesRegex(ValueError, 'signature refusal'): self.verifier(self.row)
        self.assertIsNone(self.verifier.cached)
        self.assertEqual(self.events, [])

    def test_changed_original_promotion_bytes_refuse_before_maintained_signature(self):
        self.receipt['foreign'] = True
        with self.assertRaisesRegex(ValueError, 'exact recorded bytes'): self.verifier(self.row)
        self.assertIsNone(self.verifier.cached)
        self.assertEqual(self.fixture.origins, [])

