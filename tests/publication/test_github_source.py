"""Publication uses owning proof APIs and never promotes unavailable production trust."""
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from tests.publication.fixtures import zip_files

from scripts.inventory.repositories import ROOT
from scripts.publication.github import source as github_source


class GitHubSourceConsumerTests(unittest.TestCase):
    def test_actual_production_profiles_remain_unavailable(self):
        for name in ('bijux-std', 'bijux-iac'):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, 'policy is unavailable'):
                github_source.trusted_policy(ROOT, name)

    def test_qualification_namespace_cannot_supply_production_policy(self):
        folder = ROOT / 'artifacts/publication-handover/tests';folder.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=folder) as directory:
            root = Path(directory);(root / 'inventory').mkdir()
            profile = {'admission': 'independently-qualified-production', 'policy': {
                'repository': 'bijux/bijux-iac-qualification', 'repository_id': 1513781654,
                'owner_id': 222414480, 'role': 'existing-main', 'source_ref': 'refs/heads/main'}}
            (root / 'inventory/publication-source-proofs.json').write_text(json.dumps(
                {'schema': 1, 'profiles': {'bijux-std': profile, 'bijux-iac': None}}))
            with self.assertRaisesRegex(ValueError, 'isolated'):
                github_source.trusted_policy(root, 'bijux-std')

    def test_adopted_owning_module_apis_load_in_an_isolated_namespace(self):
        with patch('scripts.standards.ci.acquire_std_source', return_value=ROOT / '.bijux'):
            _, attestation, family, artifacts, native = github_source.owning_modules(ROOT)
        self.assertEqual(attestation.VERIFIER_VERSION, '2.107.0')
        self.assertTrue(callable(attestation.verify) and callable(family.completed)
                        and callable(artifacts.archive_members) and callable(native.NativeAPI))
        self.assertTrue(attestation.__name__.startswith('bijux_accepted_ci_'))

    def test_wrong_attempt_stale_source_and_superseding_role_stop_before_verification(self):
        policy = {'repository': 'bijux/bijux-std', 'repository_id': 1212849789, 'owner_id': 222414480,
                  'role': 'existing-main', 'source_ref': 'refs/heads/main', 'workflow_id': 7}
        for failure in ('attempt', 'main', 'newer-role'):
            run = {'id': 9, 'run_attempt': 2 if failure == 'attempt' else 1, 'head_sha': 'a' * 40,
                   'head_branch': 'main', 'event': 'push'}
            api = Mock();api.snapshot.return_value = {'run': run}
            api.request.return_value = {'sha': 'b' * 40 if failure == 'main' else 'a' * 40}
            api.pages.return_value = {'workflow_runs': [{'id': 10, 'run_number': 10,
                'head_sha': 'a' * 40, 'head_branch': 'main', 'event': 'push'}]}
            verifier = Mock();modules = (ROOT, SimpleNamespace(verify=verifier), Mock(), Mock(), Mock())
            with self.subTest(failure=failure), self.assertRaises(ValueError):
                github_source.verify_family(ROOT, 'bijux-std', 'a' * 40, 9, 1, {'policy': policy},
                    api=api, source_bytes=Mock(), metadata=Mock(), modules=modules)
            verifier.assert_not_called()

    def test_iac_evidence_cannot_be_interpreted_as_the_std_job_family(self):
        with self.assertRaisesRegex(ValueError, 'separately qualified'):
            github_source.verify_family(ROOT, 'bijux-iac', 'a' * 40, 9, 1, {},
                api=Mock(), source_bytes=Mock(), metadata=Mock())

    def consume_standard(self, owners):
        """Represent signature success; retain real ZIP parsing and source routing."""
        folder = ROOT / 'artifacts/publication-handover/tests';folder.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=folder) as directory:
            root = Path(directory);(root / 'trust.json').write_text('{}')
            with patch('scripts.standards.ci.acquire_std_source', return_value=ROOT / '.bijux'):
                actual = github_source.owning_modules(ROOT)
            origin = {'status': 'represented-maintained-verification'}
            attestation = SimpleNamespace(verify=Mock(return_value=origin))
            family = SimpleNamespace(native_owners=Mock(return_value=owners),
                                     completed=Mock(return_value={'status': 'represented-completion'}))
            modules = (actual[0], attestation, family, actual[3], actual[4])
            policy = {'repository': 'bijux/bijux-std', 'repository_id': 1212849789,
                      'owner_id': 222414480, 'role': 'existing-main',
                      'source_ref': 'refs/heads/main', 'workflow_id': 7}
            run = {'id': 9, 'run_attempt': 1, 'head_sha': 'a' * 40,
                   'head_branch': 'main', 'event': 'workflow_dispatch', 'run_number': 9}
            api = Mock();api.snapshot.return_value = {'run': run, 'jobs': {}, 'checks': {}}
            api.request.return_value = {'sha': 'a' * 40}
            api.pages.side_effect = [{'workflow_runs': [run]}, {'artifacts': [
                {'id': 1, 'name': 'native-origin-9-1'}]}]
            api.artifact.return_value = ({'id': 1}, zip_files({'subject.json': {},
                'attestation.sigstore.json': {}, 'source-inputs.json': {}}))
            with patch('scripts.publication.github.source.acquire_std_source', return_value=ROOT / '.bijux'):
                result = github_source.verify_family(root, 'bijux-std', 'a' * 40, 9, 1,
                    {'policy': policy, 'trusted_root': 'trust.json'}, api=api,
                    source_bytes=Mock(), metadata=Mock(), modules=modules)
            family.native_owners.assert_called_once_with(ROOT / '.bijux', include_github_policy=True)
            family.completed.assert_called_once_with(b'{}', owners, api.snapshot.return_value,
                                                     verified_origin=origin)
            return result

    @staticmethod
    def owners(count):
        roles = {'policy / github': 'github-policy', 'std / contract discovery': 'discovery',
                 'std / input plan': 'plan', 'std / standard': 'standard',
                 'std / contracts': 'contracts', 'std / report': 'report'}
        result = {name: {'operation': operation, 'frontend': False} for name, operation in roles.items()}
        result.update({f'std / represented {index}': {'operation': 'contracts', 'frontend': False}
                       for index in range(count - len(roles))})
        return result

    def test_source_owned_current_and_historical_populations_use_full_family_verifier(self):
        for count in (11, 85):
            with self.subTest(count=count):
                self.assertEqual(self.consume_standard(self.owners(count))['status'], 'admitted')

    def test_accepted_standard_native_graph_supplies_required_owners(self):
        with patch('scripts.standards.ci.acquire_std_source', return_value=ROOT / '.bijux'):
            _, _, family, _, _ = github_source.owning_modules(ROOT)
        owners = family.native_owners(ROOT / '.bijux', include_github_policy=True)
        self.assertGreaterEqual(len(owners), 6)
        self.assertIs(github_source.production_owners(owners), owners)

    def test_historical_or_missing_policy_populations_cannot_qualify_production(self):
        missing_policy = self.owners(11); del missing_policy['policy / github']
        missing_discovery = self.owners(11); del missing_discovery['std / contract discovery']
        wrong_role = self.owners(11); wrong_role['std / contracts']['operation'] = 'report'
        ui_job = self.owners(11); ui_job['std / represented 0']['frontend'] = True
        cases = [missing_policy, missing_discovery, wrong_role, ui_job, self.owners(513)]
        for owners in cases:
            with self.subTest(owners=list(owners)), self.assertRaisesRegex(ValueError, 'production Std'):
                self.consume_standard(owners)

    def test_corrupt_trust_bytes_reach_the_actual_owning_verifier_and_cannot_qualify(self):
        folder = ROOT / 'artifacts/publication-handover/tests';folder.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=folder) as directory:
            root = Path(directory);(root / 'trust.json').write_text('{}')
            with patch('scripts.standards.ci.acquire_std_source', return_value=ROOT / '.bijux'):
                modules = github_source.owning_modules(ROOT)
            policy = {'repository': 'bijux/bijux-std', 'repository_id': 1212849789, 'owner_id': 222414480,
                'signer_repository': 'bijux/bijux-std', 'signer_repository_id': 1212849789,
                'signer_owner_id': 222414480, 'role': 'existing-main', 'source_ref': 'refs/heads/main',
                'workflow_id': 7, 'root_path': '.github/workflows/bijux-std.yml',
                'signer_path': '.github/workflows/producer-signing.yml', 'trusted_root_sha256': 'f' * 64}
            run = {'id': 9, 'run_attempt': 1, 'head_sha': 'a' * 40, 'head_branch': 'main', 'event': 'push', 'run_number': 9}
            api = Mock();api.snapshot.return_value = {'run': run, 'jobs': {}, 'checks': {}}
            api.request.return_value = {'sha': 'a' * 40}
            api.pages.side_effect = [{'workflow_runs': [run]}, {'artifacts': [
                {'id': 1, 'name': 'native-origin-9-1'}]}]
            api.artifact.return_value = ({'id': 1}, zip_files({'subject.json': {},
                'attestation.sigstore.json': {}, 'source-inputs.json': {}}))
            with self.assertRaisesRegex(ValueError, 'trust-root bytes differ'):
                github_source.verify_family(root, 'bijux-std', 'a' * 40, 9, 1,
                    {'policy': policy, 'trusted_root': 'trust.json'}, api=api,
                    source_bytes=Mock(), metadata=Mock(), modules=modules)
