"""Current source-policy controls; external signatures and API responses are represented."""
import base64
import copy
import hashlib
import importlib
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from scripts.inventory.repositories import ROOT
from scripts.publication.images import source
from scripts.validation.github import contracts, origin
from scripts.validation.github.common import contracts as common_contracts
from tests.validation.fixtures import modules

SHA = 'a' * 40
SIGNER = 'b' * 40
PIN = '222ff81f93f07912ace9690eea1207dd368572be'


def encode(value):
    return json.dumps(value, sort_keys=True).encode()


class Sources:
    """Immutable fixture bytes, using the actual accepted closure implementation."""
    def __init__(self, values):
        self.values = values; self.batches = []
        package = modules()[1].__package__
        self.reader = SimpleNamespace(closure=importlib.import_module(package + '.closure'))

    def __call__(self, repository, revision, path):
        return self.values[(repository, revision, path)]

    def many(self, items, **kwargs):
        values = list(items); self.batches.append(values)
        for value in values:
            self(*value)


class API:
    def __init__(self, name):
        self.repository = 'bijux/' + name
        self.repo = {'full_name': self.repository, 'id': source.REPOSITORIES[name],
            'owner': {'id': source.OWNER}, 'default_branch': 'main', 'private': False,
            'archived': False, 'disabled': False}
        self.head = SHA; self.protected = True; self.calls = 0
        roles = ['standards'] if name == 'bijux-std' else ['infrastructure', 'common']
        self.workflows = {}; self.frames = {}; self.rows = {}
        for offset, role in enumerate(roles):
            path = source.ROLES[role][0]; identifier = 100 + offset; run_id = 10 + offset
            self.workflows[path.rsplit('/', 1)[-1]] = {'id': identifier, 'path': path, 'state': 'active'}
            run = {'id': run_id, 'run_number': run_id, 'run_attempt': 1, 'head_sha': SHA,
                'head_branch': 'main', 'event': 'workflow_dispatch', 'workflow_id': identifier,
                'path': path, 'repository': self.repo, 'status': 'completed', 'conclusion': 'success',
                'actor': {'id': source.OWNER}, 'triggering_actor': {'id': source.OWNER}}
            self.frames[run_id] = {'run': run, 'repository': self.repo, 'jobs': {}, 'checks': {}}
            self.rows[identifier] = [run]

    def request(self, path):
        if path == '/commits/main':
            return {'sha': self.head, 'parents': [{'sha': 'c' * 40}, {'sha': 'd' * 40}]}
        if path == '/branches/main': return {'protected': self.protected}
        return copy.deepcopy(self.workflows[path.rsplit('/', 1)[-1]])

    def snapshot(self, run_id): return copy.deepcopy(self.frames[run_id])

    def pages(self, path, member):
        self.calls += 1
        return {'workflow_runs': copy.deepcopy(self.rows[int(path.split('/')[3])])}

    def observation(self): return {'requests': self.calls}


class SourceProofTests(unittest.TestCase):
    def setUp(self):
        folder = ROOT / 'artifacts/foundation-image-admission/source-proof-tests'; folder.mkdir(parents=True, exist_ok=True)
        temporary = tempfile.TemporaryDirectory(dir=folder); self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve(); self.trust = self.root / 'trusted-root.json'
        self.trust.write_bytes(b'{"represented-public-roots":true}')
        self.trust_sha = hashlib.sha256(self.trust.read_bytes()).hexdigest()
        self.invocations = []

    def fixture(self, name):
        api = API(name); repository = api.repository; values = {}
        config = {'schema': 2, 'standard': PIN, 'events': ['pull_request', 'workflow_dispatch'],
            'owners': contracts.OWNERS, 'source': contracts.SOURCE, 'signer': contracts.SIGNER,
            'plan_scope': [f'product-{index:02}' for index in range(12)], 'terraform': {'represented': True},
            'runtime_contract': {'represented': True}, 'required_contexts': [],
            'public_read_authentication': contracts.PUBLIC_READ_AUTHENTICATION}
        packet_files = {'scripts/validation/github/collector.py': b'represented-not-executed',
                        'accepted-contract.json': encode(config)}
        packet = encode({'files': {key: base64.b64encode(value).decode() for key, value in packet_files.items()},
            'sha256': {key: hashlib.sha256(value).hexdigest() for key, value in packet_files.items()}})
        common_config = common_contracts.configuration(PIN, mode='production-qualification-only')
        for role in (['standards'] if name == 'bijux-std' else ['infrastructure', 'common']):
            path, callee, _ = source.ROLES[role]
            root = {'jobs': {'origin': {'uses': repository + '/' + callee + '@' + SIGNER}}}
            if role == 'common':
                root['jobs']['standard'] = {'env': {'BIJUX_PRODUCER_CONFIG': encode(common_config).decode()},
                                            'steps': [{'run': 'represented command, never executed'}]}
            if role == 'infrastructure':
                signer = json.loads(origin.render(packet))
                # Keep transport scripts intact; remove external action dependencies in this fixture only.
                signer['jobs']['origin']['steps'] = [step for step in signer['jobs']['origin']['steps'] if 'uses' not in step]
            else:
                signer = {'jobs': {'origin': {'steps': [{'uses': 'actions/checkout@' + 'e' * 40}]}}}
            values[(repository, SHA, path)] = encode(root)
            values[(repository, SIGNER, callee)] = encode(signer)
        values[('actions/checkout', 'e' * 40, 'action.yml')] = encode({'runs': {'using': 'node24', 'main': 'dist/index.js'}})
        values[('actions/checkout', 'e' * 40, 'dist/index.js')] = b'represented JavaScript; never executed'
        values[(repository, SHA, '.github/standards/bijux-std.sha')] = (PIN + '\n').encode()
        return api, Sources(values)

    def invoke(self, name='bijux-iac', change=None, during=None):
        api, sources = self.fixture(name)
        if change: change(api, sources)
        def verified(*args, **kwargs):
            self.invocations.append((args, kwargs))
            if during: during(api, sources)
            return {'stable_subject_sha256': 'f' * 64, 'observation': {'requests': api.calls}}
        with patch.object(source.standard, 'verify_family', side_effect=verified), \
             patch.object(source.infrastructure, 'verify', side_effect=verified), \
             patch.object(source.common, 'observe', side_effect=verified):
            result = source.admit(self.root, name, SHA, 10, 1, api=api, source_bytes=sources,
                metadata=lambda name: {}, modules=('represented-installed-modules',), parser=json.loads,
                trusted_root=self.trust, trusted_root_sha256=self.trust_sha)
        return result, api, sources

    def test_iac_requires_both_current_manual_roles_and_actual_closed_configs(self):
        result, _, _ = self.invoke()
        self.assertEqual(result['status'], 'admitted')
        self.assertEqual(set(result['proof_roles']), {'infrastructure', 'common'})
        self.assertFalse(result['publication_authorization'])
        self.assertEqual([call[0][2:4] for call in self.invocations], [(10, 1), (11, 1)])
        self.assertEqual(self.invocations[0][1]['config']['standard'], PIN)
        self.assertEqual(self.invocations[1][1]['config']['execution']['mode'], 'production-qualification-only')
        self.assertTrue(all('observation' not in value for value in result['proof_roles'].values()))
        self.assertEqual(set(result['observation']['roles']), {'infrastructure', 'common'})

    def test_standard_uses_own_production_family_and_complete_node_action_bytes(self):
        result, _, sources = self.invoke('bijux-std')
        args, _ = self.invocations[0]; policy = args[5]['policy']
        self.assertEqual(result['repository'], 'bijux/bijux-std')
        self.assertEqual(policy['signer_revision'], SIGNER)
        nodes = policy['closure']['nodes']
        action = next(row for row in nodes if row['kind'] == 'action')
        self.assertEqual(action['implementation']['dist/index.js'], hashlib.sha256(
            sources('actions/checkout', 'e' * 40, 'dist/index.js')).hexdigest())
        self.assertIn(['$root', 'bijux/bijux-std@' + SIGNER + ':' + source.ROLES['standards'][1]],
                      policy['closure']['edges'])

    def test_main_unprotected_changed_or_wrong_repository_refuses_before_verification(self):
        changes = [lambda a, s: setattr(a, 'protected', False), lambda a, s: setattr(a, 'head', 'f' * 40),
                   lambda a, s: setattr(a, 'repository', 'bijux/bijux-iac-qualification')]
        for change in changes:
            with self.subTest(change=change), self.assertRaises(ValueError): self.invoke(change=change)
        self.assertEqual(self.invocations, [])

    def test_wrong_attempt_native_owner_event_path_or_failed_run_refuses(self):
        for key, value in [('run_attempt', 2), ('event', 'pull_request'), ('path', '.github/workflows/other.yml'),
                           ('conclusion', 'failure'), ('head_sha', 'f' * 40), ('workflow_id', 999)]:
            def change(api, sources): api.frames[10]['run'][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError): self.invoke(change=change)
        self.assertEqual(self.invocations, [])

    def test_newer_failed_run_cannot_fall_back_to_selected_green_infrastructure(self):
        def change(api, sources):
            api.rows[100].append({**api.rows[100][0], 'id': 50, 'run_number': 50, 'conclusion': 'failure'})
        with self.assertRaisesRegex(ValueError, 'newer'): self.invoke(change=change)
        self.assertEqual(self.invocations, [])

    def test_latest_common_failure_cannot_fall_back_to_older_green(self):
        def change(api, sources):
            row = {**api.rows[101][0], 'id': 50, 'run_number': 50, 'conclusion': 'failure'}
            api.rows[101].append(row); api.frames[50] = {**api.frames[11], 'run': row}
        with self.assertRaises(ValueError): self.invoke(change=change)
        self.assertEqual(self.invocations, [])

    def test_manual_actor_must_be_owner_and_numeric_repository_cannot_be_substituted(self):
        for target in ('actor', 'triggering_actor'):
            def change(api, sources): api.frames[10]['run'][target] = {'id': 999}
            with self.subTest(target=target), self.assertRaises(ValueError): self.invoke(change=change)
        def wrong_repo(api, sources): api.repo['id'] = 1513781654
        with self.assertRaises(ValueError): self.invoke(change=wrong_repo)
        self.assertEqual(self.invocations, [])

    def test_missing_common_execution_is_a_hold(self):
        def change(api, sources): api.rows[101] = []
        with self.assertRaises(ValueError): self.invoke(change=change)
        self.assertEqual(self.invocations, [])

    def test_literal_callee_must_be_same_owner_exact_path_and_full_sha(self):
        for callee in ('bijux/bijux-iac-qualification/.github/workflows/infrastructure-origin.yml@' + SIGNER,
                       'bijux/bijux-iac/.github/workflows/infrastructure-origin.yml@main',
                       'bijux/bijux-iac/.github/workflows/other.yml@' + SIGNER):
            def change(api, sources):
                sources.values[(api.repository, SHA, source.ROLES['infrastructure'][0])] = encode({'jobs': {'origin': {'uses': callee}}})
            with self.subTest(callee=callee), self.assertRaises(ValueError): self.invoke(change=change)
        self.assertEqual(self.invocations, [])

    def test_sealed_transport_corruption_refuses_before_verification(self):
        def change(api, sources):
            key = (api.repository, SIGNER, source.ROLES['infrastructure'][1])
            document = json.loads(sources.values[key]); step = document['jobs']['origin']['steps'][0]
            parts = step['run'].split('\n'); parts[3] = ('A' if parts[3][0] != 'A' else 'B') + parts[3][1:]
            step['run'] = '\n'.join(parts)
            sources.values[key] = encode(document)
        with self.assertRaises(ValueError): self.invoke(change=change)
        self.assertEqual(self.invocations, [])

    def test_common_contract_cannot_use_isolated_mode_or_another_standard(self):
        for field in ('mode', 'standard'):
            def change(api, sources):
                key = (api.repository, SHA, source.ROLES['common'][0]); document = json.loads(sources.values[key])
                config = json.loads(document['jobs']['standard']['env']['BIJUX_PRODUCER_CONFIG'])
                if field == 'mode': config['execution']['mode'] = 'isolated-qualification-only'
                else: config['standard'] = 'f' * 40
                document['jobs']['standard']['env']['BIJUX_PRODUCER_CONFIG'] = encode(config).decode()
                sources.values[key] = encode(document)
            with self.subTest(field=field), self.assertRaises(ValueError): self.invoke(change=change)
        self.assertEqual(self.invocations, [])

    def test_final_cross_role_recheck_catches_changed_main_frame_and_newer_failure(self):
        def main(api, sources): api.head = 'f' * 40
        def frame(api, sources): api.frames[10]['checks'] = {'changed': True}
        def newer(api, sources):
            if len(api.rows[100]) == 1:
                api.rows[100].append({**api.rows[100][0], 'id': 50, 'run_number': 50, 'conclusion': 'failure'})
        for during in (main, frame, newer):
            with self.subTest(during=during), self.assertRaises(ValueError): self.invoke(during=during)

    def test_trust_hash_or_changed_root_never_qualifies(self):
        self.trust.write_bytes(b'other public roots')
        with self.assertRaisesRegex(ValueError, 'trust'): self.invoke()
        self.assertEqual(self.invocations, [])

    def test_trust_changed_during_validation_refuses(self):
        def during(api, sources): self.trust.write_bytes(b'changed roots')
        with self.assertRaisesRegex(ValueError, 'trust'): self.invoke(during=during)

    def test_validator_signature_failure_never_falls_back_to_green_native(self):
        api, sources = self.fixture('bijux-iac')
        with patch.object(source.infrastructure, 'verify', side_effect=ValueError('maintained signature refusal')):
            with self.assertRaisesRegex(ValueError, 'signature'):
                source.admit(self.root, 'bijux-iac', SHA, 10, 1, api=api, source_bytes=sources,
                    metadata=lambda name: {}, modules=(), parser=json.loads,
                    trusted_root=self.trust, trusted_root_sha256=self.trust_sha)

    def test_boolean_run_identity_refuses(self):
        api, sources = self.fixture('bijux-iac')
        with self.assertRaises(ValueError):
            source.admit(self.root, 'bijux-iac', SHA, True, 1, api=api, source_bytes=sources,
                metadata=lambda name: {}, modules=(), parser=json.loads,
                trusted_root=self.trust, trusted_root_sha256=self.trust_sha)

    def prepared(self):
        api, sources = self.fixture('bijux-iac')
        def verified(*args, **kwargs):
            self.invocations.append((args, kwargs))
            return {'stable_subject_sha256': 'f' * 64, 'observation': {'requests': api.calls}}
        with patch.object(source.infrastructure, 'verify', side_effect=verified), \
             patch.object(source.common, 'observe', side_effect=verified):
            value = source.prepare(self.root, 'bijux-iac', SHA, 10, 1, api=api, source_bytes=sources,
                metadata=lambda name: {}, modules=(), parser=json.loads,
                trusted_root=self.trust, trusted_root_sha256=self.trust_sha)
        return value, api

    def test_initial_signature_verification_is_reused_only_with_fresh_complete_native_roles(self):
        value, api = self.prepared()
        self.assertEqual(len(self.invocations), 2)
        summary = value.summary()
        self.assertEqual(value.fresh(), summary)
        self.assertEqual(len(self.invocations), 2)
        self.assertEqual(set(summary['proof_roles']), {'infrastructure', 'common'})
        self.assertNotIn('observation', summary)
        self.assertTrue(all(set(row) == {'run_id', 'attempt', 'workflow_id', 'root_path', 'proof_sha256'}
                            for row in summary['proof_roles'].values()))
        api.frames[10]['checks'] = {'changed': True}
        with self.assertRaises(ValueError): value.fresh()

    def test_reused_source_proof_refuses_newer_role_or_changed_trust_and_saved_construction(self):
        value, api = self.prepared()
        api.rows[101].append({**api.rows[101][0], 'id': 50, 'run_number': 50, 'conclusion': 'failure'})
        with self.assertRaises(ValueError): value.fresh()
        value, api = self.prepared()
        self.trust.write_bytes(b'changed public roots')
        with self.assertRaises(ValueError): value.fresh()
        with self.assertRaisesRegex(ValueError, 'Saved source verdicts'):
            source.VerifiedSource({}, {}, {}, api=api, trust=self.trust, trust_sha=self.trust_sha, token=object())
