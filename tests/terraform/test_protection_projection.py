"""One reviewed protection policy reaches API, audit and native Terraform JSON."""
from __future__ import annotations

from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts.github import audit, protection, ruleset_transport
from scripts.inventory.repositories import ROOT
from scripts.terraform import render
from scripts.terraform.protection import module_configuration
from tests.github.test_ruleset_transport import before_image, inventory


class ProtectionProjectionTests(unittest.TestCase):
    def test_fixture_integration_and_review_policy_reach_every_projection(self):
        value = inventory(); branch = value['repositories'][0]['governance']['branch_protection']
        branch['required_approving_review_count'] = 1
        image = before_image()
        image['rules'][2]['parameters']['required_approving_review_count'] = 1
        image['rules'][-1]['parameters']['required_status_checks'][0]['integration_id'] = 42
        with patch.object(protection, 'STATUS_APP_ID', 42):
            module = module_configuration()['resource']['github_repository_ruleset']['main']
            rules = module['rules'][0]
            self.assertEqual(rules['required_status_checks'][0]['dynamic']['required_check']['content']['integration_id'], 42)
            self.assertEqual(rules['pull_request'][0]['required_approving_review_count'],
                             '${var.ruleset_required_approving_review_count[each.value]}')
            self.assertEqual(render.render_payload(value)['ruleset_required_approving_review_count'], {'bijux-canon': 1})
            self.assertEqual(audit.ruleset_mismatches('bijux-canon', ['example'], image, review_count=1), [])
            operation = ruleset_transport.api_plan(value, {'bijux-canon': image})[0]
            checks = operation['body']['rules'][-1]['parameters']['required_status_checks']
            self.assertTrue(all(row['integration_id'] == 42 for row in checks))
            self.assertEqual(operation['body']['rules'][2]['parameters']['required_approving_review_count'], 1)

    def test_real_render_check_refuses_hand_edited_module_and_unowned_hcl(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'artifacts') as directory:
            folder = Path(directory); variables = folder / 'terraform.auto.tfvars.json'
            variables.write_text(json.dumps(render.render_payload(), indent=2) + '\n')
            module = folder / 'main.tf.json'; expected = module_configuration()
            module.write_text(json.dumps(expected, indent=2) + '\n')
            with patch.object(render, 'TFVARS_PATH', variables), patch('sys.argv', ['render', '--check']), redirect_stdout(io.StringIO()):
                render.main()
                changed = module_configuration()
                changed['resource']['github_repository_ruleset']['main']['enforcement'] = 'disabled'
                module.write_text(json.dumps(changed, indent=2) + '\n')
                with self.assertRaisesRegex(ValueError, 'policy drift'): render.main()
                module.write_text(json.dumps(expected, indent=2) + '\n')
                (folder / 'main.tf').write_text('resource "github_repository_ruleset" "unowned" {}\n')
                with self.assertRaisesRegex(ValueError, 'Unowned main.tf'): render.main()

    def test_invalid_review_counts_and_integration_types_refuse(self):
        for count in (True, -1, 7, '0', 0.0):
            with self.subTest(count=count), self.assertRaises(ValueError): protection.configuration(count)
        with patch.object(protection, 'STATUS_APP_ID', True), self.assertRaises(ValueError):
            protection.configuration()
