"""Editable capability facts never replace fixed membership or numeric identity."""
import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from scripts.inventory import repositories
from scripts.inventory.authority import GITHUB_IDENTITIES, load_authority
from scripts.inventory.validate import validate_inventory


class FamilyFactsTests(unittest.TestCase):
    def setUp(self):
        owner = repositories.ROOT / 'artifacts/tests/family-settings'
        owner.mkdir(parents=True, exist_ok=True)
        self.directory = tempfile.TemporaryDirectory(dir=owner)
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.inventory = repositories.load_inventory()

    def test_delivery_edit_in_one_inventory_file_updates_the_compatible_tuple_view(self):
        path = self.root / 'repositories.json'
        changed = copy.deepcopy(self.inventory)
        row = next(row for row in changed['repositories'] if row['name'] == 'bijux-genomics')
        row['delivery']['packages'] = 'published'
        path.write_text(json.dumps(changed))
        with patch.object(repositories, 'INVENTORY_PATH', path):
            value = repositories.load_inventory()
            self.assertEqual(value, changed)
            validate_inventory(value)
            self.assertEqual(repositories.FAMILY_REPOSITORIES['bijux-genomics'],
                             ('rust', 'rust', 'planned', 'published'))
        self.assertEqual(repositories.FAMILY_REPOSITORIES['bijux-genomics'], ('rust', 'rust', 'planned', 'planned'))

    def test_fixed_membership_is_independent_of_editable_capability_facts(self):
        for name in ('outside-family', 'bijux-unapproved'):
            changed = copy.deepcopy(self.inventory)
            changed['repositories'][0]['name'] = name
            with self.subTest(name=name), self.assertRaises(SystemExit):
                validate_inventory(changed)
        changed = copy.deepcopy(self.inventory)
        changed['repositories'].append(copy.deepcopy(changed['repositories'][0]))
        with self.assertRaises(SystemExit):
            validate_inventory(changed)

    def test_changed_immutable_authority_identity_is_rejected_without_regenerating_membership(self):
        # Load the real dependent validators before substituting the isolated read.
        validate_inventory(copy.deepcopy(self.inventory))
        authority = load_authority()
        for row in authority['repositories']:
            if row['name'] == 'bijux-canon':
                row['authority']['current']['id'] = GITHUB_IDENTITIES['bijux-canon'] + 1
        with patch('scripts.inventory.authority.load_authority', return_value=authority), self.assertRaisesRegex(SystemExit, 'identity/provider'):
            validate_inventory(copy.deepcopy(self.inventory))

    def test_current_inventory_roundtrip_preserves_every_effective_setting(self):
        before = {row['name']: repositories.merged_repository_settings(self.inventory, row)
                  for row in self.inventory['repositories']}
        roundtrip = json.loads(repositories.canonical_inventory(self.inventory))
        validate_inventory(roundtrip)
        self.assertEqual(len(before), 13)
        self.assertEqual({row['name']: repositories.merged_repository_settings(roundtrip, row)
                          for row in roundtrip['repositories']}, before)
        for row in roundtrip['repositories']:
            self.assertEqual(row['settings'], {})
            self.assertEqual(repositories.FAMILY_REPOSITORIES[row['name']],
                             (row['class'], row['stack'], row['delivery']['documentation'], row['delivery']['packages']))

    def test_equal_or_different_settings_overrides_have_the_same_precise_policy_refusal(self):
        for settings in ({'has_issues': True}, {'has_issues': False}, {'unsupported': 'value'}):
            changed = copy.deepcopy(self.inventory)
            changed['repositories'][0]['settings'] = settings
            with self.subTest(settings=settings), self.assertRaisesRegex(SystemExit, 'overrides are unsupported'):
                validate_inventory(changed)
            with self.assertRaisesRegex(ValueError, 'overrides are unsupported'):
                repositories.merged_repository_settings(changed, changed['repositories'][0])

    def test_checkout_free_root_and_fixed_membership_import_needs_no_inventory_file(self):
        source = self.root / 'source/scripts/inventory'
        source.mkdir(parents=True)
        (source / 'repositories.py').write_bytes(Path(repositories.__file__).read_bytes())
        (source.parent / '__init__.py').write_text('')
        (source / '__init__.py').write_text('')
        result = subprocess.run([sys.executable, '-B', '-c',
            'import sys;sys.path.insert(0,sys.argv[1]);from scripts.inventory.repositories import ROOT,FAMILY_REPOSITORIES;'
            'assert not (ROOT/"inventory").exists();assert len(FAMILY_REPOSITORIES)==13;'
            'assert "bijux-iac" in FAMILY_REPOSITORIES;assert "outside-family" not in FAMILY_REPOSITORIES;'
            'assert len(list(FAMILY_REPOSITORIES))==13;print("checkout-free root import: OK")', str(source.parents[1])],
            cwd=source.parents[1], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('checkout-free root import: OK', result.stdout)
