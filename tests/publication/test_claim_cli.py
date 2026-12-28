"""Exercise source-owned claim orchestration with represented provider/signature boundaries."""
from contextlib import ExitStack, nullcontext, redirect_stdout
import copy
import hashlib
import io
import json
from pathlib import Path
import unittest
import subprocess
from unittest.mock import patch
from types import SimpleNamespace

from scripts.governance.transition.providers import InvocationBudget
from scripts.publication.github import claims
from scripts.publication.images.request import canonical
from tests.publication.fixtures import zip_files
from tests.publication import test_image_claim_verification as origin_fixtures
from tests.publication import test_image_publisher as publisher_fixtures
from tests.validation.fixtures import modules


class ClaimCLIIntegrationTests(unittest.TestCase):
    def setUp(self):
        fixture = origin_fixtures.ImageClaimVerificationTests(); fixture.setUp()
        self.fixture = fixture; self.addCleanup(fixture.doCleanups)
        target = publisher_fixtures.PublisherClaimStageTests(); target.setUp(); self.target = target
        self.root = fixture.directory / 'controller'; self.root.mkdir()
        path = self.root / '.github/workflows/publication-control.yml'; path.parent.mkdir(parents=True)
        path.write_bytes(b'controlled independently installed root\n')
        self.graph = {'nodes': [{'kind': 'root', 'repository': 'bijux/bijux-iac', 'revision': 'c' * 40,
            'path': '.github/workflows/publication-control.yml', 'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}], 'edges': []}
        self.archive = zip_files({name: path.read_bytes() for name, path in fixture.paths.items()})
        self.metadata = {'id': 121, 'name': 'foundation-image-claim-' + fixture.claim['request_sha256'],
            'expired': False, 'digest': 'sha256:' + hashlib.sha256(self.archive).hexdigest(),
            'workflow_run': {'id': 51, 'repository_id': 1223469411, 'head_sha': 'c' * 40}}
        self.trust = fixture.directory / 'trust.json'; self.trust.write_bytes(b'represented pinned public root')
        self.api = SimpleNamespace(contracts=fixture.contract,
            trust=SimpleNamespace(ROOT_SHA256=hashlib.sha256(self.trust.read_bytes()).hexdigest()))
        self.clock = fixture.now + 1
        self.environment = {'GITHUB_REPOSITORY': 'bijux/bijux-std', 'GITHUB_REPOSITORY_ID': '1212849789',
            'GITHUB_REPOSITORY_OWNER_ID': '222414480', 'GITHUB_EVENT_NAME': 'workflow_dispatch',
            'GITHUB_REF': 'refs/heads/main', 'GITHUB_SHA': 'a' * 40,
            'GITHUB_RUN_ID': '71', 'GITHUB_RUN_ATTEMPT': '1', 'GITHUB_JOB': 'promote'}
        self.controller = self.reader('bijux/bijux-iac'); self.publisher = self.reader('bijux/bijux-std')

    def reader(self, repository):
        owner = self
        class Reader:
            def request(self, route):
                if route == '/commits/main':
                    return {'sha': 'c' * 40 if repository == 'bijux/bijux-iac' else 'a' * 40, 'parents': [{}, {}]}
                if route == '/branches/main': return {'protected': True}
                if route.startswith('/actions/artifacts?name='):
                    return {'total_count': 1, 'artifacts': [copy.deepcopy(owner.metadata)]}
                if route == '/actions/workflows/publication-control.yml':
                    return {'id': 41, 'path': '.github/workflows/publication-control.yml', 'state': 'active'}
                if route == '/actions/workflows/release-foundation-image.yml':
                    return {'id': 81, 'path': '.github/workflows/release-foundation-image.yml', 'state': 'active'}
                if route == '/actions/runs/51': return copy.deepcopy(owner.fixture.native['run'])
                if route == '/actions/runs/71': return copy.deepcopy(owner.target.frame['run'])
                raise AssertionError('unexpected fixed source read: ' + route)
            def snapshot(self, run):
                return copy.deepcopy(owner.fixture.native if repository == 'bijux/bijux-iac' else owner.target.frame)
            def artifact(self, identifier, **kwargs):
                if identifier == 122: return owner.promotion_metadata, owner.promotion_archive
                return owner.metadata, owner.archive
            def pages(self, route, collection):
                if route == '/actions/runs/71/artifacts' and collection == 'artifacts':
                    return {'total_count': 1, 'artifacts': [copy.deepcopy(owner.promotion_metadata)]}
                raise AssertionError('unexpected fixed collection: ' + route)
            def reserve_expansion(self, size): pass
            def metadata(self, name): return {}
            def observation(self): return {'remote_writes': False}
        return Reader()

    def invoke(self, **changes):
        owner = self
        class Processes:
            calls = {'maintained-verifier': 1, 'structural-parser': 0}
            def __init__(self, broker): pass
            def maintained(self, module, *args, **kwargs): return owner.fixture.origin(*args, **kwargs)
        broker = SimpleNamespace(execute=getattr(self, 'budget', None) or InvocationBudget(), check_environment=lambda: None,
                                 check_binary=lambda provider: None)
        values = dict(controller_revision='c' * 40, publisher_run_id=71, publisher_attempt=1,
            token='represented explicit read token', standard_source=self.fixture.directory / 'standard',
            artifacts_root=self.fixture.directory / ('output-' + str(len(list(self.fixture.directory.glob('output-*'))))),
            gh_path=self.fixture.directory / 'gh', trusted_root=self.trust, parser=lambda body: {}, purpose='copy')
        values.update(changes)
        def readers(repository, **kwargs):
            return self.controller if repository == 'bijux/bijux-iac' else self.publisher
        with ExitStack() as stack:
            stack.enter_context(patch.object(claims, 'ROOT', self.root))
            stack.enter_context(patch.object(claims, 'clean_checkout', return_value=self.root))
            stack.enter_context(patch.object(claims, 'git', return_value='https://github.com/bijux/bijux-iac.git'))
            stack.enter_context(patch.object(claims.images, 'load_api', return_value=(values['standard_source'], self.api)))
            stack.enter_context(patch.object(claims.ci, 'load_ci', return_value=modules()))
            stack.enter_context(patch.object(claims.claim_reads, 'accepted_inputs', return_value=self.fixture.inputs))
            stack.enter_context(patch.object(claims.claim_reads, 'Broker', return_value=broker))
            stack.enter_context(patch.object(claims.claim_reads, 'Reader', side_effect=readers))
            stack.enter_context(patch.object(claims.claim_reads, 'source_closure', return_value=(self.graph, lambda *args: b'')))
            stack.enter_context(patch.object(claims, 'Processes', Processes))
            stack.enter_context(patch.object(claims.time, 'time', return_value=self.clock))
            stack.enter_context(patch.dict('os.environ', self.environment, clear=True))
            return claims.verify(self.fixture.image.subject(contract=self.fixture.contract), **values)

    def test_copy_route_calls_native_origin_core_and_returns_purpose_bound_verification(self):
        result = self.invoke()
        self.assertEqual(result['status'], 'verified')
        self.assertEqual(result['purpose'], 'copy')
        self.assertEqual(result['request_sha256'], self.fixture.claim['request_sha256'])
        self.assertEqual(result['controller_revision'], 'c' * 40)
        self.assertEqual((result['publisher_run_id'], result['publisher_attempt']), (71, 1))
        self.assertEqual(len(self.fixture.origins), 1)
        self.assertFalse(result['writer_grants'])
        self.assertNotIn('represented explicit read token', canonical(result).decode())

    def test_other_native_stage_source_or_attempt_cannot_relabel_copy_authority(self):
        for key, value in [('GITHUB_JOB', 'release_origin'), ('GITHUB_SHA', 'f' * 40),
                           ('GITHUB_RUN_ATTEMPT', '2'), ('GITHUB_REPOSITORY_ID', '1223469411')]:
            before = dict(self.environment); self.environment[key] = value
            with self.subTest(key=key), self.assertRaises(ValueError): self.invoke()
            self.environment = before
        self.assertEqual(self.fixture.origins, [])

    def test_wrong_artifact_owner_or_installed_root_bytes_refuse_before_signature(self):
        self.metadata['workflow_run']['head_sha'] = 'f' * 40
        with self.assertRaises(ValueError): self.invoke()
        self.metadata['workflow_run']['head_sha'] = 'c' * 40
        self.graph['nodes'][0]['sha256'] = 'f' * 64
        with self.assertRaisesRegex(ValueError, 'installed ordinary source'): self.invoke()
        self.assertEqual(self.fixture.origins, [])

    def test_controller_main_advance_during_signature_reobservation_refuses(self):
        original = self.controller.request; reads = 0
        def changed(route):
            nonlocal reads
            if route == '/commits/main':
                reads += 1
                if reads == 2: return {'sha': 'f' * 40, 'parents': [{}, {}]}
            return original(route)
        self.controller.request = changed
        with self.assertRaisesRegex(ValueError, 'current protected'): self.invoke()

    def test_live_session_reuses_signature_but_refreshes_native_frame_before_copy(self):
        session = self.invoke(_session=True)
        with patch.object(claims.time, 'time', return_value=self.clock), \
                patch.object(claims.claim_reads, 'accepted_inputs', return_value=self.fixture.inputs):
            self.assertEqual(session.observe('recheck')['freshness'], 'references-clock-current')
            self.assertEqual(session.observe('fresh')['freshness'], 'native-source-current')
            self.assertEqual(len(self.fixture.origins), 1)
            self.fixture.native['checks']['check_runs'][0]['conclusion'] = 'failure'
            with self.assertRaisesRegex(ValueError, 'frame changed'):
                session.observe('fresh')
        with patch.object(claims.time, 'time', return_value=self.fixture.now + 301), \
                patch.object(claims.claim_reads, 'accepted_inputs', return_value=self.fixture.inputs):
            with self.assertRaises(ValueError): session.observe('recheck')

    def test_receipt_purpose_never_falls_back_to_copy_or_a_missing_registry_capability(self):
        self.environment['GITHUB_JOB'] = 'release_origin'; self.target.frame = self.target.receipt()
        with self.assertRaisesRegex(ValueError, 'lacks live promotion receipt'):
            self.invoke(purpose='release-receipt')
        self.assertEqual(self.fixture.origins, [])

    def prepare_receipt(self):
        self.target.setUp()
        self.environment['GITHUB_JOB'] = 'release_origin'; self.target.frame = self.target.receipt()
        self.promotion_value = {'kind': 'represented owning promotion receipt',
            'request_sha256': self.fixture.claim['request_sha256'], 'image_digest': self.target.subject['image_digest'],
            'claim_sha256': claims.contract_claims.digest(self.fixture.claim), 'publisher': self.fixture.publisher}
        raw = canonical(self.promotion_value) + b'\n'
        self.promotion_archive = zip_files({'promotion.json': raw})
        self.promotion_metadata = {'id': 122, 'name': 'foundation-image-promotion-71-1', 'expired': False,
            'digest': 'sha256:' + hashlib.sha256(self.promotion_archive).hexdigest(),
            'workflow_run': {'id': 71, 'repository_id': 1212849789, 'head_sha': 'a' * 40}}
        self.registry_reads = []; self.receipt_checks = []
        def registry_read(path):
            self.registry_reads.append(path)
            return {'state': 'present', 'digest': self.target.subject['image_digest'], 'complete': True}
        def verify_receipt(value, **expected):
            self.receipt_checks.append(copy.deepcopy(expected))
            if expected['claim_sha256'] != value['claim_sha256'] or expected['registry'].get('digest') != value['image_digest']:
                raise ValueError('represented owning receipt/current registry refusal')
            return copy.deepcopy(value)
        self.api.registry_reader = SimpleNamespace(install_tool=lambda path, **kwargs: path / 'oras',
            open=lambda *args, **kwargs: SimpleNamespace(read=registry_read))
        self.api.promotion = SimpleNamespace(verify_receipt=verify_receipt)

    def test_expired_receipt_route_checks_live_native_effect_and_registry_twice_without_copy_rights(self):
        self.prepare_receipt(); self.clock += 1500
        result = self.invoke(purpose='release-receipt')
        self.assertEqual(result['purpose'], 'release-receipt')
        self.assertEqual(result['claim_sha256'], claims.contract_claims.digest(self.fixture.claim))
        self.assertEqual(len(self.registry_reads), 2)
        self.assertEqual(len(self.receipt_checks), 2)
        self.assertTrue(all(value['expected_publisher'] == self.fixture.publisher for value in self.receipt_checks))
        self.assertFalse(result['writer_grants'])
        self.assertEqual(result['claim']['expires_at'], self.fixture.now + 300)

    def test_live_receipt_refuses_stale_registry_and_nonvalidating_owning_api(self):
        self.prepare_receipt()
        self.api.registry_reader.open = lambda *args, **kwargs: SimpleNamespace(read=lambda path: {'digest': 'sha256:' + 'f' * 64})
        with self.assertRaisesRegex(ValueError, 'owning receipt/current registry'):
            self.invoke(purpose='release-receipt')
        self.prepare_receipt()
        self.api.promotion.verify_receipt = lambda *args, **kwargs: None
        with self.assertRaisesRegex(ValueError, 'Owning promotion API'):
            self.invoke(purpose='release-receipt')

    def test_registry_qualifier_commands_and_supply_fetch_share_remaining_deadline(self):
        self.prepare_receipt(); clock = [299.0]; calls = []
        def execute(argv, **options):
            calls.append((argv, options))
            clock[0] += 0.1
            return subprocess.CompletedProcess(argv, 0, 'Version: 1.2.3' if options.get('text') else b'{}',
                                                '' if options.get('text') else b'')
        self.budget = InvocationBudget(execute=execute, clock=lambda: clock[0]); self.budget.started = 0.0
        def install(path, *, fetch):
            self.assertEqual(fetch('https://github.com/oras-project/oras/releases/download/v1.2.3/oras_1.2.3_linux_amd64.tar.gz', 100), b'archive')
            return path / 'oras'
        def registry_open(request, executable, home, *, execute, run_command, **kwargs):
            execute([str(executable), 'version'], timeout=15, text=True, check=True,
                    capture_output=True, env={'PATH': '/usr/bin:/bin'})
            def read(path):
                run_command([str(executable), 'manifest', 'fetch'], cwd=path.parent,
                            env={'PATH': '/usr/bin:/bin'}, timeout=180)
                return {'digest': self.target.subject['image_digest']}
            return SimpleNamespace(read=read)
        self.api.registry_reader = SimpleNamespace(install_tool=install, open=registry_open)
        response = SimpleNamespace(status=200)
        content = [b'archive', b'']
        response.read = lambda limit: content.pop(0); response.read1 = response.read
        transport = SimpleNamespace(open=lambda *args, **kwargs: nullcontext(response))
        with patch.object(claims.registry_reads, 'build_opener', return_value=transport):
            result = self.invoke(purpose='release-receipt')
        self.assertEqual(result['status'], 'verified')
        self.assertTrue(calls)
        self.assertTrue(all(0 < options['timeout'] <= 1.0 for _, options in calls))
        self.assertGreaterEqual(self.budget.bytes, len(b'archive'))
        self.assertEqual(self.budget.mutations, 0)

    def test_cli_sanitizes_unavailable_results_and_rejects_noncanonical_native_ids(self):
        arguments = ['--controller-revision', 'c' * 40, '--publisher-run', '071', '--publisher-attempt', '1',
            '--standard-source', str(self.root), '--request-json', str(self.fixture.paths['claim.json']),
            '--artifacts', str(self.fixture.directory / 'never-created'), '--gh', '/unavailable',
            '--trusted-root', str(self.trust), '--purpose', 'copy']
        stream = io.StringIO()
        with redirect_stdout(stream), patch.object(claims, 'verify', side_effect=AssertionError('unexpected launch')):
            self.assertEqual(claims.main(arguments), 1)
        value = json.loads(stream.getvalue())
        self.assertEqual(value, {'status': 'unavailable', 'purpose': 'copy',
                                 'error_type': 'ValueError', 'writer_grants': False})


if __name__ == '__main__':
    unittest.main()
