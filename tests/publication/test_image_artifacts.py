"""Real maintained fixed-origin download and ZIP parsing with controlled HTTP bytes."""
import copy
import hashlib
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from scripts.governance.transition.providers import InvocationBudget
from scripts.publication.images.artifacts import CandidateArtifacts
from tests.publication.fixtures import zip_files
from tests.validation.fixtures import modules

ROOT = Path(__file__).resolve().parents[2]


class CandidateArtifactTests(unittest.TestCase):
    def setUp(self):
        base = ROOT / 'artifacts/tests/image-artifact'; base.mkdir(parents=True, exist_ok=True)
        temporary = tempfile.TemporaryDirectory(dir=base); self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name); self.clock = [0.0]; self.reads = []
        self.budget = InvocationBudget(clock=lambda: self.clock[0])
        self.reader = CandidateArtifacts('bijux/bijux-std', 'represented explicit read token',
            native_class=modules()[-1].NativeAPI, budget=self.budget)
        self.raw = zip_files({'candidate.json': b'{"candidate":"represented"}', 'context.tar': b'binary context'})
        self.metadata = {'id': 91, 'name': 'foundation-image-evidence-71-1', 'expired': False,
            'workflow_run': {'id': 71, 'repository_id': 1212849789, 'head_sha': 'a' * 40},
            'digest': 'sha256:' + hashlib.sha256(self.raw).hexdigest()}
        self.run = {'id': 71, 'run_attempt': 1, 'repository': {'id': 1212849789}, 'head_sha': 'a' * 40}
        owner = self
        class Response:
            status = 200
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def read(self, maximum): return owner.raw[:maximum]
        def open_request(request, timeout):
            self.reads.append((request.full_url, timeout))
            return Response()
        self.reader.api.opener = SimpleNamespace(open=open_request)

    def invoke(self, **changes):
        values = {'metadata': self.metadata, 'run': self.run, 'name': self.metadata['name'],
                  'names': {'candidate.json', 'context.tar'}, 'output': self.root / 'read'}
        values.update(changes)
        return self.reader.read(**values)

    def test_exact_candidate_binary_domain_does_not_expand_source_proof_limits(self):
        files = self.invoke()
        self.assertEqual(files['context.tar'], b'binary context')
        self.assertEqual((self.root / 'read/context.tar').read_bytes(), files['context.tar'])
        self.assertEqual(self.budget.bytes, 0)
        self.assertEqual(self.reader.observation()['source_proof_limits_changed'], False)
        self.assertEqual(self.reads[0][0], 'https://api.github.com/repos/bijux/bijux-std/actions/artifacts/91/zip')
        self.assertEqual(self.reader.api.request_limit, 20)
        self.assertEqual(self.reader.observation()['provider_writes'], 0)

    def test_foreign_namespace_expired_owner_digest_and_omitted_member_refuse(self):
        for corruption in ('expired', 'owner', 'digest', 'members'):
            with self.subTest(corruption=corruption):
                meta = copy.deepcopy(self.metadata)
                if corruption == 'expired': meta['expired'] = True
                elif corruption == 'owner': meta['workflow_run']['repository_id'] = 1223469411
                elif corruption == 'digest': meta['digest'] = 'sha256:' + 'f' * 64
                with self.assertRaises(ValueError):
                    self.invoke(metadata=meta, names={'candidate.json'} if corruption == 'members'
                        else {'candidate.json', 'context.tar'}, output=self.root / corruption)
        with self.assertRaises(ValueError):
            CandidateArtifacts('bijux/other/bijux-std', 'token', native_class=modules()[-1].NativeAPI, budget=self.budget)

    def test_shared_deadline_and_aggregate_requests_refuse_before_http(self):
        for exhausted in ('clock', 'calls'):
            with self.subTest(exhausted=exhausted):
                self.clock[0] = 300 if exhausted == 'clock' else 0
                self.budget.calls = 512 if exhausted == 'calls' else 0
                with self.assertRaises(ValueError): self.invoke()
        self.assertEqual(self.reads, [])

    def test_same_deadline_clamps_transport_and_expansion_is_accounted(self):
        self.clock[0] = 298
        result = self.invoke()
        self.assertTrue(0 < self.reads[0][1] <= 2)
        self.assertEqual(self.reader.bytes, len(self.raw) + sum(map(len, result.values())))
        with patch('scripts.publication.images.artifacts.MAX_BYTES', len(self.raw)):
            with self.assertRaisesRegex(ValueError, 'expanded binary evidence'):
                self.invoke(output=self.root / 'too-large')
