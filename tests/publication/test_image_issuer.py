"""Actual fsynced claim subjects do not include credentials or invent signatures."""
import copy
import hashlib
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from scripts.publication.images import claims, issuer
from scripts.publication.images.request import canonical
from tests.publication import test_claim_reads as source_fixtures
from tests.publication import test_image_claims as claim_fixtures


class ImageClaimIssuerTests(unittest.TestCase):
    def setUp(self):
        source = source_fixtures.ClaimReadTests(); source.setUp(); self.addCleanup(source.doCleanups)
        claim = claim_fixtures.ImageClaimTests(); claim.setUp()
        self.root = source.root; self.source = source; self.image = claim.image; self.contract = claim.contract
        self.claim = claim.create(controller_identity={**claim.controller, 'source_revision': source.revision})
        runner = source.base / 'runner'; folder = runner / '_runner_file_commands'; folder.mkdir(parents=True)
        self.output = folder / 'set_output_12345678-1234-1234-1234-123456789abc'; self.output.write_text('prior=preserved\n')
        self.environment = {'GITHUB_SHA': source.revision, 'GITHUB_RUN_ID': '51', 'GITHUB_RUN_ATTEMPT': '2',
            'GITHUB_JOB': 'execution', 'RUNNER_TEMP': str(runner), 'GITHUB_OUTPUT': str(self.output),
            'GH_TOKEN': 'must-never-be-retained', 'BIJUX_PUBLICATION_APP_PRIVATE_KEY': '/private/key'}

    def emit(self, **changes):
        arguments = dict(contract=self.contract, environment=self.environment); arguments.update(changes)
        return issuer.emit(self.root, self.image, self.claim, **arguments)

    def test_only_public_claim_and_independent_accepted_inputs_are_emitted_before_signing(self):
        result = self.emit(); folder = Path(result['directory'])
        self.assertEqual({path.name for path in folder.iterdir()}, {'claim.json', 'source-inputs.json'})
        self.assertEqual((folder / 'claim.json').read_bytes(), canonical(self.claim) + b'\n')
        self.assertEqual(result['claim_sha256'], claims.digest(self.claim))
        self.assertNotEqual(result['claim_sha256'], hashlib.sha256((folder / 'claim.json').read_bytes()).hexdigest())
        sidecar = json.loads((folder / 'source-inputs.json').read_bytes())
        self.assertEqual(sidecar['files'], issuer.accepted_inputs(self.root, self.source.revision))
        self.assertEqual(sidecar['source_revision'], self.source.revision)
        self.assertEqual(result['signature'], 'not-created')
        self.assertEqual(result['provider_upload'], 'not-performed')
        self.assertTrue(self.output.read_text().startswith('prior=preserved\n'))
        self.assertIn('claim_artifact=foundation-image-claim-', self.output.read_text())
        self.assertFalse(any('must-never' in path.read_text() or '/private/key' in path.read_text() for path in folder.iterdir()))

    def test_subject_is_exclusive_and_never_overwrites_an_earlier_claim(self):
        result = self.emit(); before = (Path(result['directory']) / 'claim.json').read_bytes()
        with self.assertRaises(ValueError): self.emit()
        self.assertEqual((Path(result['directory']) / 'claim.json').read_bytes(), before)

    def test_wrong_native_source_attempt_or_request_refuses_before_publishing_outputs(self):
        for key, value in [('GITHUB_SHA', 'f' * 40), ('GITHUB_RUN_ID', '52'), ('GITHUB_RUN_ATTEMPT', '3'),
                           ('GITHUB_JOB', 'admission')]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.emit(environment={**self.environment, key: value})
        changed = copy.deepcopy(self.claim); changed['intent_sha256'] = 'f' * 64
        with self.assertRaises(ValueError): issuer.emit(self.root, self.image, changed, contract=self.contract, environment=self.environment)
        self.assertEqual(self.output.read_text(), 'prior=preserved\n')

    def test_changed_physical_source_or_output_alias_is_not_a_usable_claim(self):
        (self.root / 'scripts/entry.py').write_text('changed\n')
        with self.assertRaises(ValueError): self.emit()
        (self.root / 'scripts/entry.py').write_text('print("owned")\n')
        alias = self.output.parent / 'set_output_00000000-0000-0000-0000-000000000000'; alias.symlink_to(self.output)
        with self.assertRaises(ValueError): self.emit(environment={**self.environment, 'GITHUB_OUTPUT': str(alias)})
        self.assertEqual(self.output.read_text(), 'prior=preserved\n')

    def test_interrupted_subject_fsync_never_sets_successful_artifact_outputs(self):
        with patch.object(issuer.os, 'fsync', side_effect=OSError('controlled failure')), self.assertRaises(OSError):
            self.emit()
        self.assertEqual(self.output.read_text(), 'prior=preserved\n')
        folder = self.root / 'artifacts/publication/claims' / self.claim['request_sha256']
        self.assertTrue(folder.exists())
        self.assertNotIn('claim.sigstore.json', {path.name for path in folder.iterdir()})


if __name__ == '__main__':
    unittest.main()
