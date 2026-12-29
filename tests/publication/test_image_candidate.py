"""Exercise candidate adapter wiring; native signatures remain an explicit boundary."""
import copy
import hashlib
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from scripts.publication.images import candidate
from scripts.publication.credentials import ACTOR, ACTOR_ID
from tests.publication import test_image_history as histories
from tests.publication import test_image_source_proofs as sources
from tests.publication.fixtures import zip_files
from tests.validation.fixtures import modules

ROOT = Path(__file__).resolve().parents[2]


class CandidateAdapterTests(unittest.TestCase):
    def setUp(self):
        folder = ROOT / 'artifacts/tests/image-candidate'; folder.mkdir(parents=True, exist_ok=True)
        temporary = tempfile.TemporaryDirectory(dir=folder); self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name); self.source_root = self.root / 'source'; self.source_root.mkdir()
        fixture = histories.ImageHistoryTests(); fixture.setUp(); self.contract = fixture.contract
        original = self.contract.profile
        self.contract.profile = lambda *args, **kwargs: {**original(*args, **kwargs),
            'workflow': '.github/workflows/release-foundation-image.yml'}
        self.contract.artifact_names = lambda run, attempt: {'evidence': f'foundation-image-evidence-{run}-{attempt}'}
        self.image = fixture.bind(); self.subject = self.image.subject(contract=self.contract)
        self.api = sources.API('bijux-std'); run = self.api.frames.pop(10)['run']
        self.path = '.github/workflows/release-foundation-image.yml'
        run.update(id=7, run_number=7, run_attempt=2, path=self.path, workflow_id=41)
        self.native = {'repository': self.api.repo, 'run': run, 'jobs': {}, 'checks': {}}
        self.api.frames = {7: self.native}; self.api.rows = {41: [run]}
        self.api.workflows = {'release-foundation-image.yml': {'id': 41, 'path': self.path, 'state': 'active'}}
        self.body = b'{"jobs":{"origin":{"steps":[{"run":"true"}]}}}'
        path = self.source_root / self.path; path.parent.mkdir(parents=True); path.write_bytes(self.body)
        self.inputs = {self.path: hashlib.sha256(self.body).hexdigest()}
        self.rows = [{'id': 81, 'name': 'foundation-image-evidence-7-2'},
                     {'id': 82, 'name': 'foundation-image-origin-7-2'}]
        original_pages = self.api.pages
        self.api.pages = lambda path, member: {'artifacts': copy.deepcopy(self.rows)} if member == 'artifacts' else original_pages(path, member)
        self.api.metadata = lambda repo: {}; self.api.reserve_expansion = lambda count: None
        origin = {name: b'represented immutable origin' for name in candidate.ORIGIN_FILES}
        self.api.artifact = lambda *args, **kwargs: ({}, zip_files(origin))
        self.signature_calls = []; self.verifier_calls = []; self.census_calls = []
        def census(root, repository, revision, **kwargs):
            self.census_calls.append((root, repository, revision))
            return {'files': copy.deepcopy(self.inputs)}
        def maintained(module, *args, **kwargs):
            self.signature_calls.append((module, args, kwargs)); return {'status': 'represented-maintained-boundary'}
        self.processes = SimpleNamespace(maintained=maintained)
        def verify(subject, **kwargs):
            self.verifier_calls.append((subject, kwargs))
            kwargs['verify_origin']('subject', 'bundle', kwargs['policy'])
            self.assertEqual(kwargs['reobserve'](), kwargs['native'])
            self.assertEqual(kwargs['reobserve'](), kwargs['native'])
            return {'status': 'verified-candidate', 'publication_authorization': False,
                'request_sha256': self.image.identity(contract=self.contract)['sha256']}
        self.capability = SimpleNamespace(contracts=self.contract, census=SimpleNamespace(observe=census),
            verification=SimpleNamespace(candidate=verify), trust=SimpleNamespace(ROOT_SHA256='f' * 64))
        self.binary_reads = []
        def binary(meta, run, name, **kwargs):
            self.binary_reads.append((meta, run, name, kwargs)); return {name: b'represented payload' for name in candidate.EVIDENCE_FILES}
        self.binary = SimpleNamespace(read=binary)

    def invoke(self):
        with patch.object(candidate, 'clean_checkout', return_value=self.source_root), \
             patch.object(candidate, 'git', return_value='https://github.com/bijux/bijux-std.git'), \
             patch.object(candidate.claim_reads, 'source_closure', return_value=({'nodes': []}, lambda *args: b'closure')):
            return candidate.prepare(self.image, capability=self.capability, api=self.api, binary=self.binary,
                source_root=self.source_root, sources=lambda *args: self.body, parser=json.loads,
                modules=modules(), processes=self.processes, trusted_root=self.root / 'roots', output=self.root / 'proof')

    def test_exact_candidate_calls_owning_api_and_retains_only_compact_live_summary(self):
        result = self.invoke()
        self.assertEqual(len(self.signature_calls), 1); self.assertEqual(len(self.binary_reads), 1)
        self.assertEqual(result.summary()['run_id'], 7)
        self.assertEqual(result.summary()['candidate_evidence_sha256'], 'e' * 64)
        policy = self.verifier_calls[0][1]['policy']
        self.assertEqual(policy['signer_mode'], 'inline-root')
        self.assertEqual(policy['signer_job_name'], 'image / candidate origin')
        with patch.object(candidate, 'clean_checkout', return_value=self.source_root):
            self.assertEqual(result.fresh(), result.summary())
        self.assertEqual(len(self.signature_calls), 1)

    def test_missing_or_duplicate_origin_and_changed_workflow_source_refuse(self):
        for mode in ('missing', 'duplicate', 'source'):
            with self.subTest(mode=mode):
                self.setUp()
                if mode == 'missing': self.rows.pop()
                elif mode == 'duplicate': self.rows.append(copy.deepcopy(self.rows[-1]))
                else: (self.source_root / self.path).write_bytes(b'changed independently installed source')
                with self.assertRaises(ValueError): self.invoke()
                self.assertEqual(self.signature_calls, [])

    def test_final_native_attempt_current_main_and_supporting_input_drift_refuse(self):
        for mode in ('attempt', 'head', 'input'):
            with self.subTest(mode=mode):
                self.setUp(); result = self.invoke()
                if mode == 'attempt': self.native['run']['run_attempt'] = 3
                elif mode == 'head': self.api.head = 'f' * 40
                else: self.inputs[self.path] = 'f' * 64
                with patch.object(candidate, 'clean_checkout', return_value=self.source_root), self.assertRaises(ValueError):
                    result.fresh()

    def test_saved_report_and_owning_nonverifying_callback_cannot_construct_live_candidate(self):
        with self.assertRaises(ValueError): candidate.VerifiedCandidate({}, {}, lambda: {}, {}, token=object())
        self.capability.verification.candidate = lambda *args, **kwargs: {'status': 'verified-candidate'}
        with self.assertRaises(ValueError): self.invoke()

    def publisher_row(self):
        row = copy.deepcopy(self.native['run'])
        row.update(id=8, run_number=8, actor={'id': ACTOR_ID, 'login': ACTOR, 'type': 'Bot'},
                   triggering_actor={'id': ACTOR_ID, 'login': ACTOR, 'type': 'Bot'})
        return row

    def test_newer_exact_app_publisher_does_not_replace_candidate_in_initial_or_fresh_checks(self):
        row = self.publisher_row(); self.api.rows[41].append(row)
        result = self.invoke()
        self.assertEqual(result.summary()['run_id'], 7)
        with patch.object(candidate, 'clean_checkout', return_value=self.source_root):
            self.assertEqual(result.fresh(), result.summary())
        # Generic source-role selection retains its original all-run semantics.
        self.assertEqual(candidate.source.latest(self.api, 41, sources.SHA, {'workflow_dispatch'})['id'], 8)

    def test_newer_owner_pending_failed_and_unknown_actor_candidates_still_supersede(self):
        for state, actor in [('queued', candidate.source.OWNER), ('failure', candidate.source.OWNER), ('failure', 999)]:
            with self.subTest(state=state, actor=actor):
                row = copy.deepcopy(self.native['run']); row.update(id=9, run_number=9)
                row.update(status='queued' if state == 'queued' else 'completed', conclusion=None if state == 'queued' else 'failure')
                row['actor'] = {'id': actor}; self.api.rows[41] = [self.native['run'], row]
                with self.assertRaisesRegex(ValueError, 'newer'): self.invoke()
                self.assertEqual(self.signature_calls, [])

    def test_ambiguous_app_actor_trigger_or_workflow_cannot_be_silently_ignored(self):
        for field in ('login', 'type', 'trigger', 'path', 'workflow'):
            with self.subTest(field=field):
                row = self.publisher_row()
                if field in {'login', 'type'}: row['actor'][field] = 'foreign'
                elif field == 'trigger': row['triggering_actor']['id'] = 999
                elif field == 'path': row['path'] = '.github/workflows/foreign.yml'
                else: row['workflow_id'] = 999
                self.api.rows[41] = [self.native['run'], row]
                with self.assertRaisesRegex(ValueError, 'ambiguous'): self.invoke()
                self.assertEqual(self.signature_calls, [])

    def test_excluded_app_rows_still_require_complete_unique_native_run_identity(self):
        for field in ('id', 'run_number', 'duplicate'):
            with self.subTest(field=field):
                row = self.publisher_row()
                if field != 'duplicate': row[field] = None
                self.api.rows[41] = [self.native['run'], row]
                if field == 'duplicate': self.api.rows[41].append(copy.deepcopy(row))
                with self.assertRaisesRegex(ValueError, 'Unique current'): self.invoke()
