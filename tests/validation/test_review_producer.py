"""Current review input decisions and source-bound producer transport remain explicit."""
import base64
import copy
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
import unittest
from unittest.mock import patch
from types import SimpleNamespace
import zipfile

from scripts.inventory.repositories import ROOT
from scripts.validation.github.review import collector, completion, verification, workflow
from scripts.validation.github.producers import source
from tests.validation.fixtures import modules
from tests.validation.test_producer_execution import ProducerFixture


class ReviewProducerTests(unittest.TestCase):
    def setUp(self):
        self.fixture = ProducerFixture('review', event='pull_request_target')
        self.fixture.pull.update(draft=False, user={'id': 42, 'login': 'contributor', 'type': 'User'}, labels=[])
        self.fixture.pull['head']['ref'] = 'topic'
        self.fixture.event['pull_request'] = copy.deepcopy(self.fixture.pull)
        self.family = modules()[2].population
        self.module = verification.maintained(ROOT / '.bijux')
        self.rows = [{'id': 3, 'node_id': 'review-3', 'user': {'id': 222414480, 'login': 'bijux', 'type': 'User'},
                      'state': 'APPROVED', 'commit_id': 'b' * 40, 'submitted_at': '2026-12-01T00:00:00Z'}]

    def collect(self):
        fixture = self.fixture; rows = self.rows
        base = self.module.API
        class Inputs(base):
            def rest(self, path): return copy.deepcopy(fixture.pull)
            def pages(self, path): return copy.deepcopy(rows)
            def census(self, number, field='reviews'):
                return [{'id': row['id'], 'node_id': row['node_id']} for row in rows]
        with patch.object(self.module, 'API', Inputs):
            return collector.collect(fixture, fixture.environment, fixture.config,
                event=fixture.event, population=self.family, reviews_module=self.module)

    def origin(self, body, value):
        return {'status': 'verified', 'closure': {'status': 'verified'},
            'subject_sha256': hashlib.sha256(body).hexdigest(), 'repository_id': 1223469411, 'owner_id': 222414480,
            'execution': {'run_id': 9, 'attempt': 1, 'native_head_sha': 'b' * 40},
            'context_source': {'revision': 'c' * 40},
            'signer': {key: value['signer'][key] for key in ('job_id', 'check_run_url')}}

    def test_actual_maintained_review_evaluator_and_final_signer_are_both_required(self):
        value = self.collect(); self.assertEqual(value['decision']['decision']['review_id'], 3)
        body = json.dumps(value).encode()
        result = completion.completed(body, self.fixture.completed(), self.origin(body, value),
                                      self.fixture.config, population=self.family)
        self.assertEqual(len(result['native_owners']), 2); self.assertFalse(result['writer_grants'])
        self.assertIsNone(result['tested_source'])

    def test_stale_revoked_missing_or_bot_review_cannot_be_credited(self):
        for mutation in ('stale', 'revoked', 'missing', 'bot'):
            self.setUp()
            if mutation == 'stale': self.rows[0]['commit_id'] = 'd' * 40
            elif mutation == 'revoked': self.rows[0]['state'] = 'CHANGES_REQUESTED'
            elif mutation == 'missing': self.rows.clear()
            else: self.rows[0]['user']['type'] = 'Bot'
            with self.subTest(mutation=mutation), self.assertRaises(ValueError): self.collect()

    def test_review_namespace_context_source_and_candidate_checkout_substitution_refuse(self):
        for key, value in [('GITHUB_REPOSITORY', 'bijux/bijux-iac-qualification'), ('GITHUB_SHA', 'd' * 40),
                           ('TESTED_SOURCE_REVISION', 'b' * 40), ('GITHUB_RUN_ATTEMPT', '2')]:
            self.setUp(); self.fixture.environment[key] = value
            with self.subTest(key=key), self.assertRaises(ValueError): self.collect()

    def test_review_root_and_callee_are_checkout_free_and_exactly_pinned(self):
        with patch.object(workflow, 'load_ci', return_value=modules()):
            rendered = workflow.render('a' * 40)
        self.assertEqual(set(rendered['jobs']), {'approval', 'origin'})
        self.assertEqual(rendered['jobs']['origin']['uses'],
                         'bijux/bijux-iac/.github/workflows/review-origin.yml@' + 'a' * 40)
        self.assertFalse(any('checkout@' in step.get('uses', '') for job in rendered['jobs'].values()
                             for step in job.get('steps', [])))
        self.assertNotIn('environment', rendered['jobs']['approval'])
        for job in rendered['jobs'].values(): self.assertNotIn('secrets', job)
        script = rendered['jobs']['approval']['steps'][0]['run']
        namespace = script.split("<<'BIJUX_NAMESPACE'\n", 1)[1].split('\nBIJUX_NAMESPACE', 1)[0]
        maintained = script.split("<<'BIJUX_REVIEW'\n", 1)[1].split('\nBIJUX_REVIEW', 1)[0]
        compile(namespace, '<actual-namespace>', 'exec')
        compile(maintained, '<unchanged-maintained-review>', 'exec')
        with patch('os.defpath', str(ROOT / 'artifacts/unavailable-command-search')):
            result = subprocess.run([sys.executable, '-B', '-c', namespace], capture_output=True,
                                    env={'GITHUB_REPOSITORY': 'unadmitted/namespace'})
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stderr.strip(), b'Actual review namespace differs')


class ReviewVerificationEntryTests(unittest.TestCase):
    collect = ReviewProducerTests.collect
    origin = ReviewProducerTests.origin

    def setUp(self):
        ReviewProducerTests.setUp(self)
        value = self.collect(); self.sidecar = b'{"accepted-contract.json":"' + b'a' * 64 + b'"}\n'
        value.update(source_inputs=json.loads(self.sidecar), source_inputs_sha256=hashlib.sha256(self.sidecar).hexdigest())
        self.body = json.dumps(value).encode(); self.authenticated = self.origin(self.body, value)
        self.fixture.frame = self.fixture.completed(); self.calls = []
        self.metadata = {'id': 99, 'name': 'iac-review-origin-9-1'}
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, 'w') as archive:
            archive.writestr('subject.json', self.body); archive.writestr('source-inputs.json', self.sidecar)
            archive.writestr('attestation.sigstore.json', b'{"controlled":"bundle"}')
        self.archive = stream.getvalue()
        def pages(path, member):
            if member == 'workflow_runs': return {'workflow_runs': [copy.deepcopy(self.fixture.frame['run'])]}
            if member == 'artifacts': return {'artifacts': [self.metadata]}
            raise AssertionError(path)
        self.fixture.pages = pages
        self.fixture.artifact = lambda *args, **kwargs: (self.metadata, self.archive)
        directory = ROOT / 'artifacts/protected-rehearsal/producer-verification'; directory.mkdir(parents=True, exist_ok=True)
        self.directory = tempfile.TemporaryDirectory(dir=directory); self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name); trust = self.root / 'trusted-root.json'; trust.write_text('{"fixture":true}')
        from scripts.validation.github.review import contracts
        self.profile = {'admission': 'production-qualification-only', 'pull_request': 1,
            'trusted_root': str(trust), 'policy': {'root_path': contracts.ROOT_PATH,
            'repository': 'bijux/bijux-iac', 'repository_id': 1223469411, 'owner_id': 222414480,
            'signer_job_name': contracts.SIGNER, 'signer_repository': 'bijux/bijux-iac',
            'signer_path': contracts.CALLEE_PATH, 'signer_revision': 'f' * 40, 'role': 'review-decision',
            'workflow_id': 7, 'source_ref': 'refs/heads/main', 'context_source_revision': 'c' * 40}}
        real = modules(); self.modules = (real[0], SimpleNamespace(verify=self.maintained), real[2], real[3], real[4])

    def maintained(self, *args, **kwargs):
        self.calls.append((args, kwargs)); expected = {key: self.fixture.frame[key] for key in ('run', 'jobs', 'checks')}
        self.assertEqual(kwargs['reobserve'](), expected); self.assertEqual(kwargs['reobserve'](), expected)
        return self.authenticated

    def observe(self):
        fixture = self.fixture; rows = self.rows; base = self.module.API
        class Inputs(base):
            def rest(self, path): return copy.deepcopy(fixture.pull)
            def pages(self, path): return copy.deepcopy(rows)
            def census(self, number, field='reviews'):
                return [{'id': row['id'], 'node_id': row['node_id']} for row in rows]
        with patch.object(self.module, 'API', Inputs):
            return verification.observe(self.root, self.profile, 9, 1, api=self.fixture,
                source_bytes=lambda *args: b'independently admitted controlled source', metadata=lambda name: {},
                config=self.fixture.config, modules=self.modules, reviews_module=self.module)

    def test_real_maintained_review_is_reobserved_after_origin_and_final_signer_verification(self):
        value = self.observe(); self.assertEqual(value['status'], 'verified'); self.assertEqual(len(self.calls), 1)
        self.assertEqual(value['decision']['decision']['review_id'], 3); self.assertFalse(value['writer_grants'])

    def test_revoked_current_review_cannot_reuse_a_previously_signed_green_decision(self):
        self.rows[0]['state'] = 'CHANGES_REQUESTED'
        with self.assertRaises(ValueError): self.observe()
        self.assertEqual(len(self.calls), 1)


class ProducerSourceTransportTests(unittest.TestCase):
    def packet(self, role):
        values = {'scripts/validation/github/' + role + '/collector.py': b'controlled source\n',
                  'scripts/validation/github/execution.py': b'controlled identity\n',
                  'accepted-contract.json': b'{"controlled":true}\n'}
        return {'files': {name: base64.b64encode(body).decode() for name, body in values.items()},
                'sha256': {name: hashlib.sha256(body).hexdigest() for name, body in values.items()}}

    def extract(self, role, value):
        directory = ROOT / 'artifacts/protected-rehearsal/producer-transport'; directory.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=directory) as folder:
            for step in value['jobs']['origin']['steps']:
                if step['name'].startswith('Independently collect'): break
                result = subprocess.run(['/bin/bash', '-e', '-o', 'pipefail', '-c', step['run']],
                                        cwd=folder, capture_output=True)
                if result.returncode: return result.returncode
            retained = Path(folder) / ('artifacts/native-producers/' + role + '/origin/source')
            self.assertTrue((retained / 'accepted-contract.json').is_file())
            return 0

    def test_real_transport_extracts_only_the_verified_source_before_collector_execution(self):
        for role in ('common', 'review'):
            value = source.render_origin(json.dumps(self.packet(role)).encode(), role=role)
            self.assertEqual(self.extract(role, value), 0)
            self.assertFalse(any('checkout@' in step.get('uses', '') for step in value['jobs']['origin']['steps']))
            self.assertTrue(all(len(step.get('run', '')) <= 18000 for step in value['jobs']['origin']['steps']))

    def test_corrupt_source_hash_path_or_compressed_body_refuses_before_execution(self):
        for mutation in ('hash', 'path'):
            value = self.packet('common')
            if mutation == 'hash': value['sha256']['accepted-contract.json'] = '0' * 64
            else:
                value['files']['../outside'] = value['files'].pop('accepted-contract.json')
                value['sha256']['../outside'] = value['sha256'].pop('accepted-contract.json')
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                source.render_origin(json.dumps(value).encode(), role='common')
        value = source.render_origin(json.dumps(self.packet('common')).encode(), role='common')
        step = value['jobs']['origin']['steps'][0]; marker = "BIJUX_SOURCE'\n"
        index = step['run'].index(marker) + len(marker)
        step['run'] = step['run'][:index] + ('B' if step['run'][index] == 'A' else 'A') + step['run'][index + 1:]
        self.assertNotEqual(self.extract('common', value), 0)

    def test_full_real_producer_packets_extract_with_all_import_dependencies(self):
        from scripts.validation.github.common import workflow as common_workflow
        directory = ROOT / 'artifacts/protected-rehearsal/producer-packet-imports'; directory.mkdir(parents=True, exist_ok=True)
        for role, domain in (('common', common_workflow), ('review', workflow)):
            with patch('scripts.standards.ci.acquire_std_source', return_value=ROOT / '.bijux'):
                packet = domain.packet()
            value = domain.render_origin(packet)
            with tempfile.TemporaryDirectory(dir=directory) as folder:
                for step in value['jobs']['origin']['steps']:
                    if step['name'].startswith('Independently collect'): break
                    subprocess.run(['/bin/bash', '-e', '-o', 'pipefail', '-c', step['run']],
                                   cwd=folder, capture_output=True, check=True)
                import os
                source_root = Path(folder) / ('artifacts/native-producers/' + role + '/origin/source')
                result = subprocess.run([sys.executable, '-B', '-c', 'import scripts.validation.github.' + role + '.collector'],
                    cwd=folder, env={**os.environ, 'PYTHONPATH': str(source_root)}, capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_atomic_subject_publish_retains_interruption_and_cannot_replace_prior_receipt(self):
        directory = ROOT / 'artifacts/protected-rehearsal/producer-publication'; directory.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=directory) as folder:
            output = Path(folder)
            with patch('os.link', side_effect=KeyboardInterrupt('controlled interruption')):
                with self.assertRaises(KeyboardInterrupt): source.publish(output, b'{"complete":true}')
            self.assertFalse((output / 'subject.json').exists())
            self.assertTrue(list(output.glob('subject-pending-*')))
            def publish(body):
                try: source.publish(output, body); return True
                except FileExistsError: return False
            bodies = [b'{"winner":1}', b'{"winner":2}']
            with ThreadPoolExecutor(max_workers=2) as pool: outcomes = list(pool.map(publish, bodies))
            self.assertEqual(outcomes.count(True), 1); self.assertIn((output / 'subject.json').read_bytes(), bodies)
            previous = (output / 'subject.json').read_bytes()
            with self.assertRaises(FileExistsError): source.publish(output, b'{"replace":true}')
            self.assertEqual((output / 'subject.json').read_bytes(), previous)
