"""Complete native/physical controls around the explicit maintained-verifier boundary."""
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from scripts.publication.images import claims, verification
from scripts.publication.images.request import canonical
from tests.publication import test_image_claims as claim_fixtures
from tests.validation.fixtures import modules


class ImageClaimVerificationTests(unittest.TestCase):
    def setUp(self):
        fixture = claim_fixtures.ImageClaimTests(); fixture.setUp()
        self.contract = fixture.contract; self.image = fixture.image
        self.claim = fixture.create(); self.publisher = fixture.publisher; self.now = fixture.now
        self.family = modules()[2].population
        temporary = tempfile.TemporaryDirectory(dir=Path('artifacts')); self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.paths = {name: self.directory / name for name in verification.FILES}
        self.paths['claim.json'].write_bytes(canonical(self.claim) + b'\n')
        self.paths['claim.sigstore.json'].write_bytes(b'represented verifier boundary; not a valid signature')
        self.inputs = {'Makefile': 'f' * 64}
        self.paths['source-inputs.json'].write_bytes(canonical({'schema_version': 1,
            'source_revision': 'c' * 40, 'files': self.inputs}) + b'\n')
        self.policy = {'repository': 'bijux/bijux-iac', 'repository_id': 1223469411,
            'owner_id': 222414480, 'workflow_id': 41, 'root_path': claims.CONTROLLER['workflow'],
            'source_ref': 'refs/heads/main', 'role': 'existing-main', 'signer_mode': 'inline-root',
            'signer_repository': 'bijux/bijux-iac', 'signer_repository_id': 1223469411,
            'signer_owner_id': 222414480, 'signer_path': claims.CONTROLLER['workflow'],
            'signer_revision': 'c' * 40, 'context_source_revision': 'c' * 40,
            'signer_job_name': 'publication / control', 'root_sha256': 'd' * 64,
            'signer_sha256': 'd' * 64,
            'tested_source': {'repository': 'bijux/bijux-iac', 'repository_id': 1223469411,
                             'owner_id': 222414480, 'revision': 'c' * 40}}
        run = {'id': 51, 'run_attempt': 2, 'workflow_id': 41, 'head_sha': 'c' * 40,
            'head_branch': 'main', 'repository': {'id': 1223469411}, 'check_suite_id': 71,
            'path': claims.CONTROLLER['workflow'], 'event': 'workflow_dispatch',
            'actor': {'id': 222414480}, 'triggering_actor': {'id': 222414480},
            'status': 'completed', 'conclusion': 'success', 'run_started_at': '2026-12-28T19:00:00Z'}
        jobs = []; checks = []
        for offset, name in enumerate(verification.JOBS):
            url = 'https://api.github.com/repos/bijux/bijux-iac/check-runs/' + str(80 + offset)
            jobs.append({'name': name, 'id': 60 + offset, 'run_id': 51, 'run_attempt': 2,
                'head_sha': 'c' * 40, 'check_run_url': url, 'status': 'completed', 'conclusion': 'success',
                'created_at': '2026-12-28T19:00:00Z', 'started_at': '2026-12-28T19:00:01Z',
                'completed_at': '2026-12-28T19:00:02Z'})
            checks.append({'name': name, 'id': 80 + offset, 'url': url, 'head_sha': 'c' * 40,
                'check_suite': {'id': 71}, 'app': {'id': 15368, 'slug': 'github-actions'},
                'status': 'completed', 'conclusion': 'success'})
        self.native = {'repository': {'id': 1223469411, 'full_name': 'bijux/bijux-iac',
            'owner': {'id': 222414480}, 'default_branch': 'main', 'private': False,
            'archived': False, 'disabled': False}, 'run': run, 'attempt': copy.deepcopy(run),
            'jobs': {'total_count': 2, 'jobs': jobs}, 'checks': {'total_count': 2, 'check_runs': checks}}
        self.origins = []

    def origin(self, subject, bundle, policy, **arguments):
        self.origins.append(True)
        expected = {key: self.native[key] for key in ('run', 'jobs', 'checks')}
        self.assertEqual(arguments['reobserve'](), expected)
        self.assertEqual(arguments['reobserve'](), expected)
        return {'status': 'verified', 'subject_sha256': hashlib.sha256(subject.read_bytes()).hexdigest(),
            'repository_id': 1223469411, 'owner_id': 222414480,
            'execution': {'run_id': 51, 'attempt': 2, 'event': 'workflow_dispatch'},
            'context_source': {'revision': 'c' * 40, 'ref': 'refs/heads/main'},
            'root_source': {'revision': 'c' * 40, 'path': claims.CONTROLLER['workflow']},
            'signer': {'repository': 'bijux/bijux-iac', 'revision': 'c' * 40,
                'path': claims.CONTROLLER['workflow'], 'job_id': 61}, 'closure': {'status': 'verified'},
            'tested_source': {**self.policy['tested_source'], 'relationship': 'accepted-executed-root-checkout-contract'}}

    def invoke(self, **changes):
        arguments = dict(contract=self.contract, policy=self.policy, native=self.native,
            paths=self.paths, expected_source_inputs=self.inputs, expected_publisher=self.publisher,
            population=self.family, verify_origin=self.origin, source_bytes=lambda *args: b'not used by represented verifier',
            metadata=lambda name: {}, trusted_root=self.directory / 'trust.json',
            reobserve=lambda: copy.deepcopy(self.native), now=lambda: self.now + 1)
        arguments.update(changes)
        return verification.verify(self.image, **arguments)

    def test_complete_successful_controller_and_two_fresh_frames_bind_exact_claim(self):
        result = self.invoke()
        self.assertEqual(result['status'], 'verified')
        self.assertEqual(result['purpose'], 'copy')
        self.assertEqual(result['claim'], self.claim)
        self.assertEqual(result['publisher_run_id'], 71)
        self.assertEqual(result['publisher_attempt'], 1)
        self.assertFalse(result['writer_grants'])
        self.assertIn('not a signed subject', result['supporting_source_inputs'])

    def test_missing_failed_duplicate_old_or_wrong_app_physical_job_refuses(self):
        for change in ('missing', 'failed', 'duplicate', 'attempt', 'app', 'suite', 'actor', 'branch'):
            frame = copy.deepcopy(self.native)
            if change == 'missing': frame['jobs']['jobs'].pop()
            elif change == 'failed': frame['jobs']['jobs'][0]['conclusion'] = 'failure'
            elif change == 'duplicate': frame['jobs']['jobs'][0]['id'] = 61
            elif change == 'attempt': frame['jobs']['jobs'][0]['run_attempt'] = 1
            elif change == 'app': frame['checks']['check_runs'][0]['app']['id'] = 1
            elif change == 'suite': frame['checks']['check_runs'][0]['check_suite']['id'] = 1
            elif change == 'actor': frame['run']['actor']['id'] = 1
            else: frame['run']['head_branch'] = 'feature'
            with self.subTest(change=change), self.assertRaises(ValueError): self.invoke(native=frame)
        self.assertEqual(self.origins, [])

    def test_controller_policy_cannot_borrow_other_namespace_root_signer_or_source(self):
        for key, value in [('repository', 'bijux/bijux-std'), ('root_path', '.github/workflows/other.yml'),
                ('role', 'accepted-pull-request'), ('signer_mode', None), ('signer_revision', 'a' * 40),
                ('signer_job_name', 'policy / github'), ('signer_sha256', 'f' * 64), ('tested_source', {})]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.invoke(policy={**self.policy, key: value})

    def test_supporting_sidecar_is_independent_and_cannot_authenticate_itself(self):
        original = self.paths['source-inputs.json'].read_bytes()
        wrong = {'Makefile': 'a' * 64}
        self.paths['source-inputs.json'].write_bytes(canonical({'schema_version': 1,
            'source_revision': 'c' * 40, 'files': wrong}))
        with self.assertRaisesRegex(ValueError, 'supporting source inputs'): self.invoke()
        self.paths['source-inputs.json'].write_bytes(original)
        with self.assertRaises(ValueError): self.invoke(expected_source_inputs={})
        self.assertEqual(self.origins, [])

    def test_saved_origin_missing_rechecks_and_signature_refusal_never_qualify(self):
        def refused(*args, **kwargs): raise ValueError('represented maintained signature refusal')
        with self.assertRaises(ValueError): self.invoke(verify_origin=refused)
        with self.assertRaises(ValueError): self.invoke(verify_origin={'status': 'verified'})
        with self.assertRaises(ValueError): self.invoke(verify_origin=lambda *args, **kwargs: {'status': 'verified'})
        def wrong(*args, **kwargs):
            value = self.origin(*args, **kwargs); value['execution']['attempt'] = 3
            return value
        with self.assertRaises(ValueError): self.invoke(verify_origin=wrong)

    def test_changed_full_frame_or_changed_subject_during_verification_refuses(self):
        frame = copy.deepcopy(self.native); frame['checks']['total_count'] += 1
        with self.assertRaises(ValueError): self.invoke(reobserve=lambda: frame)
        def changed(*args, **kwargs):
            result = self.origin(*args, **kwargs)
            self.paths['claim.json'].write_bytes(self.paths['claim.json'].read_bytes() + b'\n')
            return result
        with self.assertRaisesRegex(ValueError, 'changed during'): self.invoke(verify_origin=changed)

    def test_alias_extra_file_and_noncanonical_subject_cannot_borrow_signature(self):
        with self.assertRaises(ValueError): self.invoke(paths={**self.paths, 'extra.json': self.directory / 'extra.json'})
        alias = self.directory / 'alias.json'; alias.symlink_to(self.paths['claim.json'])
        with self.assertRaises(ValueError): self.invoke(paths={**self.paths, 'claim.json': alias})
        self.paths['claim.json'].write_text(json.dumps(self.claim, indent=2))
        with self.assertRaisesRegex(ValueError, 'canonical'): self.invoke()

    def test_copy_window_is_checked_after_signature_and_release_purpose_requires_live_effect(self):
        now = self.now + 1
        def late(*args, **kwargs):
            nonlocal now
            result = self.origin(*args, **kwargs); now += 300
            return result
        with self.assertRaisesRegex(ValueError, 'expired'):
            self.invoke(verify_origin=late, now=lambda: now)
        with self.assertRaisesRegex(ValueError, 'live verified promotion'):
            self.invoke(purpose='release-receipt', now=lambda: now)


if __name__ == '__main__':
    unittest.main()
