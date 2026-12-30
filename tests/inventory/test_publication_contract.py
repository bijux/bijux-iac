"""Managed publication choices stay independent of private standards code."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts.inventory import publication, publication_contract as contract, standard_snapshot
from scripts.inventory.repositories import ROOT, load_inventory


class PublicationContractTests(unittest.TestCase):
    def setUp(self):
        self.contract = json.loads(contract.CONTRACT.read_bytes())
        self.targets = json.loads(contract.TARGETS.read_bytes())

    def capture(self, document, targets):
        def read(path, **kwargs):
            return copy.deepcopy(document if path == contract.CONTRACT else targets)
        return patch.object(contract, 'read_json', side_effect=read)

    def test_initial_target_projection_matches_the_previous_accepted_standard(self):
        previous = json.loads((ROOT / '.github/standards/repo-config.manifest.json').read_bytes())
        expected = {}
        for row in previous['repositories']:
            entries = row['workflow_execution_policy']['publication_entrypoints']
            expected[row['name']] = {name: controls for name, controls in entries.items()
                                     if name != 'release-foundation-image'}
        self.assertEqual(publication.publisher_declarations(load_inventory()), expected)
        for row in previous['repositories']:
            enabled = any(item.get('key') == 'BIJUX_NPM_ENABLED' and item.get('type') == 'bool'
                          and item.get('value') is True for item in row.get('release_env', []))
            self.assertEqual(publication.npm_enabled(row['name']), enabled)

    def test_inventory_does_not_execute_private_standard_policy_or_family_projection(self):
        with patch.object(publication, 'workflow_policy', side_effect=AssertionError('private policy used')), \
                patch.object(standard_snapshot, 'current', side_effect=AssertionError('family projection used')):
            self.assertEqual(len(publication.publisher_declarations(load_inventory())), 13)

    def test_unknown_contract_version_and_duplicate_identities_refuse(self):
        for change in ('schema', 'inventory', 'duplicate', 'publication'):
            value = copy.deepcopy(self.contract)
            if change == 'schema': value['schema'] = 2
            if change == 'inventory': value['workflow_inventory']['version'] = 2
            if change == 'duplicate': value['workflow_inventory']['managed_workflows'].append(
                copy.deepcopy(value['workflow_inventory']['managed_workflows'][0]))
            if change == 'publication': value['publication_rules']['controllers'].append('other')
            with self.subTest(change=change), self.capture(value, self.targets), self.assertRaises(ValueError):
                contract.load()

    def test_unmanaged_identity_and_changed_destination_refuse(self):
        for change in ('outside', 'duplicate', 'route', 'publisher', 'ontology', 'unrelated-workflow'):
            targets = copy.deepcopy(self.targets)
            core = next(row for row in targets['repositories'] if row['name'] == 'bijux-core')
            if change == 'outside': core['name'] = 'outside'
            if change == 'duplicate': targets['repositories'].append(copy.deepcopy(core))
            if change == 'route': core['publication_entrypoints']['deploy-docs']['destination']['path'] = '/other/'
            if change == 'publisher': core['publication_entrypoints']['release-pypi']['controller'] = 'other'
            if change == 'unrelated-workflow': core['workflow_allowlist'].append('github-policy')
            if change == 'ontology':
                row = next(row for row in targets['repositories'] if row['name'] == 'bijux-ontology')
                row['workflow_allowlist'].append('deploy-docs')
                row['publication_entrypoints']['deploy-docs'] = copy.deepcopy(core['publication_entrypoints']['deploy-docs'])
            with self.subTest(change=change), self.capture(self.contract, targets), self.assertRaises(ValueError):
                contract.load()

    def test_target_change_during_capture_refuses(self):
        with patch.object(contract, 'identity', side_effect=[1, 2, 1, 3]), \
                self.assertRaisesRegex(ValueError, 'changed during snapshot'):
            contract.load()

    def test_ambiguous_or_aliased_target_input_refuses(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'artifacts') as directory:
            path = Path(directory) / 'targets.json'
            path.write_text('{"schema":1,"schema":1,"repositories":[]}')
            with patch.object(contract, 'TARGETS', path), self.assertRaisesRegex(ValueError, 'duplicate'):
                contract.load()
            path.write_text(json.dumps(self.targets))
            alias = Path(directory) / 'alias.json'
            alias.symlink_to(path)
            with patch.object(contract, 'TARGETS', alias), self.assertRaisesRegex(ValueError, 'unaliased'):
                contract.load()
