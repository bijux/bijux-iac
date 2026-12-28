"""Saved-plan failures cross the real preflight CLI without provider writes."""
import copy
from contextlib import ExitStack, redirect_stdout
import io
import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch

from scripts.execution import application
from scripts.inventory.repositories import load_inventory
from tests.terraform.plan_fixtures import plan, operation


class SavedPlanPreflightTests(unittest.TestCase):
    def test_real_preflight_refuses_each_contradiction_and_accepts_complete_controls(self):
        for privileged in (False, True):
            for case in ('valid', 'authorized-update', 'noop-drift', 'incomplete', 'errored', 'unknown', 'bypass', 'scalar'):
                with self.subTest(privileged=privileged, case=case), tempfile.TemporaryDirectory(dir=application.ROOT / 'artifacts') as directory, ExitStack() as stack:
                    root = Path(directory);inventory = load_inventory();body = plan(inventory)
                    change = operation(body, ('update',) if case in {'authorized-update', 'unknown', 'bypass'} else ('no-op',))
                    if case == 'noop-drift':change['after']['enforcement'] = 'disabled'
                    elif case == 'incomplete':body['complete'] = False
                    elif case == 'errored':body['errored'] = True
                    elif case == 'unknown':change['after_unknown'] = {'enforcement': True}
                    elif case == 'bypass':change['after']['bypass_actors'] = [{'actor_type': 'Integration', 'actor_id': 42, 'bypass_mode': 'always'}]
                    elif case == 'scalar':change['after']['rules'][0]['pull_request'][0]['require_last_push_approval'] = 0
                    elif case == 'authorized-update':
                        name = change['after']['repository'];row = next(row for row in inventory['repositories'] if row['name'] == name)
                        row['governance']['branch_protection']['required_approving_review_count'] = 1
                        change['after']['rules'][0]['pull_request'][0]['required_approving_review_count'] = 1
                    body['planned_values']['root_module']['resources'][0]['values'] = copy.deepcopy(change['after'])
                    binary = root / 'plan.bin';binary.write_bytes(b'isolated plan')
                    workspace = SimpleNamespace(plan=binary, record=lambda: {'schema': 1, 'input_digests': {'main.tf.json': 'fixture'}})
                    for name, result in [('validated_inventory', inventory), ('require_governance_main', None),
                                         ('require_producers', {'status': 'fixture'}), ('git_head', 'a' * 40),
                                         ('input_digests', {'fixture': 'b' * 64}), ('settings_plan', {}),
                                         ('ruleset_snapshot', {}), ('require_ruleset_snapshot', None),
                                         ('prepare_workspace', workspace), ('require_representable_rulesets', None), ('import_rulesets', None)]:
                        stack.enter_context(patch.object(application, name, return_value=result))
                    stack.enter_context(patch.object(application.subprocess, 'check_output', return_value=json.dumps({'terraform_version': application.TERRAFORM_VERSION})))
                    stack.enter_context(patch.object(application.subprocess, 'run'))
                    actual_tools = {'terraform_version': application.TERRAFORM_VERSION,
                                    'provider_selections': {'registry.terraform.io/integrations/github': '6.13.0'}}
                    calls = stack.enter_context(patch.object(application, 'terraform', side_effect=lambda *args, **kwargs:
                        json.dumps(body if args[0] == 'show' else actual_tools if args[0] == 'version' else {})))
                    stack.enter_context(patch.object(application, 'RECEIPT', root / 'receipt.json'))
                    stack.enter_context(patch.object(application, 'API_PLAN', root / 'api-plan.json'))
                    writes = stack.enter_context(patch.object(application, 'apply_api_operation'))
                    settings = stack.enter_context(patch.object(application, 'apply_settings'))
                    stack.enter_context(patch('sys.argv', ['application', 'preflight' if privileged else 'plan']))
                    with redirect_stdout(io.StringIO()):
                        if case in {'valid', 'authorized-update'}:
                            application.main()
                            self.assertEqual(json.loads(application.RECEIPT.read_bytes())['status'], 'planned')
                            self.assertIs(json.loads(application.RECEIPT.read_bytes())['remote_writes'], False)
                        else:
                            with self.assertRaises((ValueError, SystemExit)):
                                application.main()
                            self.assertEqual(json.loads(application.RECEIPT.read_bytes())['status'], 'preflight-failed')
                    writes.assert_not_called();settings.assert_not_called()
                    self.assertNotIn('apply', [call.args[0] for call in calls.call_args_list])
