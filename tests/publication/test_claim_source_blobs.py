"""Immutable byte reuse keeps fresh source identity and actual transport bounds."""
import hashlib
import json
import subprocess
import time
from types import SimpleNamespace
import unittest

from scripts.governance.transition.github.proof_transport import Sources
from scripts.governance.transition.providers import InvocationBudget
from scripts.publication.github.claim_reads import Reader, SourceBlobs
from scripts.inventory.repositories import ROOT
from scripts.standards.ci import load_ci


REPOSITORY = 'bijux/bijux-iac'
REVISION = 'a' * 40
PATH = 'scripts/owned.js'


class Native:
    def __init__(self, repository, token, *, requests, seconds, bytes_limit):
        self.started = time.monotonic(); self.seconds = seconds; self.bytes_limit = bytes_limit
        self.bytes = 0; self.calls = 0; self.maximum = requests

    def reserve(self):
        if self.calls >= self.maximum: raise ValueError('Native request budget exhausted')
        self.calls += 1


class ClaimSourceBlobTests(unittest.TestCase):
    def setUp(self):
        self.body = b'owned immutable implementation\n'; self.graphs = 0; self.blobs = 0
        self.change = lambda row: row
        self.budget = InvocationBudget(execute=self.execute, clock=lambda: 0)
        self.broker = self.broker_for(self.budget)
        self.cache = SourceBlobs(self.broker)

    def broker_for(self, budget, *, token='explicit-read-token', executable='/owned/gh'):
        broker = SimpleNamespace(execute=budget, write_enabled=False,
            pins={'github': {'path': executable, 'sha256': 'b' * 64, 'version': '2.107.0'}},
            environment={'GH_TOKEN': token}, checks=0)
        def check(provider):
            self.assertEqual(provider, 'github'); broker.checks += 1
            if broker.write_enabled: raise ValueError('Writer is forbidden')
        broker.check_origin = check; broker.check_binary = check; broker.check_environment = lambda: check('github')
        return broker

    def reader(self, *, broker=None, cache=True):
        return Reader(REPOSITORY, broker=broker or self.broker, native_class=Native,
            closure=SimpleNamespace(identity=lambda *args: args), blob_cache=self.cache if cache else None)

    def oid(self, body=None):
        body = self.body if body is None else body
        return hashlib.sha1(b'blob ' + str(len(body)).encode() + b'\0' + body).hexdigest()

    def execute(self, argv, **kwargs):
        identity = {'databaseId': 1223469411, 'nameWithOwner': REPOSITORY, 'isPrivate': False,
                    'owner': {'databaseId': 222414480, 'login': 'bijux'}}
        if 'graphql' in argv:
            self.graphs += 1
            row = {**identity, 'commit': {'__typename': 'Commit', 'oid': REVISION},
                'blob': {'oid': self.oid(), 'byteSize': len(self.body), 'isBinary': False, 'isTruncated': True},
                'parent': {'entries': [{'name': 'owned.js', 'mode': 33188, 'type': 'blob', 'oid': self.oid()}]}}
            body = json.dumps({'data': {'r0': self.change(row)}}).encode()
        elif any('/git/blobs/' in arg for arg in argv):
            self.blobs += 1; body = self.body
        else:
            body = json.dumps(identity).encode()
        return subprocess.CompletedProcess(argv, 0, body, b'')

    def source(self, reader):
        return Sources(reader)(REPOSITORY, REVISION, PATH)

    def test_new_readers_and_source_graphs_refresh_metadata_but_reuse_verified_blob(self):
        self.assertEqual(self.source(self.reader()), self.body)
        first = self.budget.bytes; peer = self.broker_for(self.budget)
        self.assertEqual(self.source(self.reader(broker=peer)), self.body)
        self.assertEqual((self.graphs, self.blobs), (2, 1))
        self.assertGreater(self.budget.bytes, first)
        self.assertGreater(peer.checks, 0)
        self.change = lambda row: {**row, 'commit': {'__typename': 'Commit', 'oid': 'c' * 40}}
        with self.assertRaisesRegex(ValueError, 'exact commit'): self.source(self.reader())
        self.assertEqual(self.blobs, 1)

    def test_existing_byte_limit_refuses_duplicate_transport_but_cached_graph_fits(self):
        self.body = b'x' * (1024 * 1024)
        self.source(self.reader())
        self.budget.maximum_bytes = self.budget.bytes + 4096
        self.source(self.reader())
        self.assertEqual(self.blobs, 1)
        with self.assertRaisesRegex(ValueError, 'captured-byte'): self.source(self.reader(cache=False))
        self.assertEqual(self.blobs, 2)

    def test_default_64_mib_invocation_bound_still_blocks_repeated_uncached_payloads(self):
        self.body = b'x' * (12 * 1024 * 1024)
        for _ in range(6): self.source(self.reader())
        self.assertEqual((self.graphs, self.blobs), (6, 1))
        self.assertEqual(self.budget.maximum_bytes, 64 * 1024 * 1024)
        self.assertLess(self.budget.bytes, 13 * 1024 * 1024)
        for _ in range(4): self.source(self.reader(cache=False))
        with self.assertRaisesRegex(ValueError, 'captured-byte'): self.source(self.reader(cache=False))
        self.assertGreater(self.budget.bytes, 64 * 1024 * 1024)

    def test_corruption_wrong_oid_repository_and_unverified_response_cannot_populate_cache(self):
        reader = self.reader(); self.source(reader)
        self.cache.bodies[(REPOSITORY, self.oid())] = b'corrupted'
        with self.assertRaisesRegex(ValueError, 'immutable Git blob'): self.source(self.reader())
        with self.assertRaisesRegex(ValueError, 'immutable Git blob'): reader.raw_blob(REPOSITORY, 'f' * 40)
        with self.assertRaises(ValueError): reader.raw_blob('other/repository', self.oid())
        self.assertNotIn((REPOSITORY, 'f' * 40), self.cache.bodies)
        # Identical bytes in another admitted repository require that repository's own response.
        reader.raw_blob('bijux/bijux-std', self.oid())
        self.assertEqual(self.blobs, 3)

    def test_cache_cannot_cross_credential_executable_or_invocation(self):
        self.source(self.reader())
        for broker in (self.broker_for(self.budget, token='another-token'),
                       self.broker_for(self.budget, executable='/another/gh'),
                       self.broker_for(InvocationBudget(execute=self.execute, clock=lambda: 0))):
            with self.subTest(broker=broker.pins), self.assertRaisesRegex(ValueError, 'cannot cross'):
                self.source(self.reader(broker=broker))
        self.assertEqual(self.blobs, 1)

    def test_cache_hit_rechecks_writer_and_shared_and_reader_deadlines(self):
        reader = self.reader(); self.source(reader)
        self.broker.write_enabled = True
        with self.assertRaisesRegex(ValueError, 'Writer'): reader.raw_blob(REPOSITORY, self.oid())
        self.broker.write_enabled = False
        reader.native.started -= 301
        with self.assertRaisesRegex(ValueError, 'outlive'): reader.raw_blob(REPOSITORY, self.oid())
        reader.native.started = time.monotonic(); self.budget.clock = lambda: 300
        with self.assertRaisesRegex(ValueError, 'outlive'): reader.raw_blob(REPOSITORY, self.oid())
        self.assertEqual(self.blobs, 1)

    def test_all_owning_readers_share_one_aggregate_cap_and_standalone_keeps_default(self):
        native = load_ci(ROOT)[-1].NativeAPI
        def reader(repository=REPOSITORY, **kwargs):
            return Reader(repository, broker=self.broker, native_class=native,
                closure=SimpleNamespace(identity=lambda *args: args), **kwargs)
        controller = reader(shared_requests=True); publisher = reader(shared_requests=True)
        historical = reader(shared_requests=True); other = reader()
        self.assertEqual(controller.native.request_limit, self.budget.maximum_calls)
        self.assertEqual(publisher.native.request_limit, self.budget.maximum_calls)
        self.assertEqual(historical.native.request_limit, self.budget.maximum_calls)
        self.assertEqual(other.native.request_limit, 160)
        self.assertEqual((controller.native.seconds, controller.native.bytes_limit), (300, 64 * 1024 * 1024))
        for _ in range(161): publisher.metadata(REPOSITORY)
        self.assertGreater(publisher.native.requests, 160)
        for _ in range(100): controller.metadata(REPOSITORY)
        for _ in range(100): historical.metadata(REPOSITORY)
        while self.budget.calls < self.budget.maximum_calls: publisher.metadata(REPOSITORY)
        self.assertEqual(self.budget.calls, 512)
        with self.assertRaisesRegex(ValueError, 'API invocation budget'): historical.metadata(REPOSITORY)
        self.assertEqual(self.budget.calls, 512)
        self.assertEqual(self.budget.maximum_bytes, 64 * 1024 * 1024)
        self.assertEqual(self.budget.seconds, 300)
        with self.assertRaisesRegex(ValueError, 'owning foundation'):
            # Refusal happens before any additional provider response.
            reader('bijux/unrelated', shared_requests=True)

    def test_standalone_reader_still_refuses_its_161st_native_request(self):
        native = load_ci(ROOT)[-1].NativeAPI
        reader = Reader(REPOSITORY, broker=self.broker, native_class=native,
                        closure=SimpleNamespace(identity=lambda *args: args))
        while reader.native.requests < 160:
            reader.metadata(REPOSITORY)
        with self.assertRaisesRegex(ValueError, 'Native family observation budget'):
            reader.metadata(REPOSITORY)
        self.assertLess(self.budget.calls, self.budget.maximum_calls)


if __name__ == '__main__':
    unittest.main()
