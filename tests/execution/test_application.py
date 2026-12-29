from __future__ import annotations

import unittest

from scripts.inventory.repositories import ROOT, load_inventory, merged_repository_settings
from scripts.inventory.authority import GITHUB_IDENTITIES


class ApplicationBoundaryTests(unittest.TestCase):
    def test_inventory_validation_exits_retain_terminal_evidence(self):
        import copy
        import json
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from scripts.execution import application
        from scripts.inventory import repositories
        for invalid in ('class', 'owner'):
            inventory = copy.deepcopy(load_inventory())
            inventory['repositories'][0]['class'] = 'unsupported'
            with self.subTest(invalid=invalid), tempfile.TemporaryDirectory(dir=ROOT / 'artifacts') as directory:
                receipt = Path(directory) / 'receipt.json'
                with patch('sys.argv', ['application', 'plan']), \
                        patch.object(application, 'RECEIPT', receipt), \
                        patch.object(application, 'API_PLAN', Path(directory) / 'rulesets.json'), \
                        patch.object(application, 'git_head', return_value='a' * 40), \
                        patch.object(application, 'input_digests', return_value={'inventory': 'observed'}), \
                        patch.object(repositories, 'load_inventory', return_value=inventory), \
                        patch.dict('os.environ', {'TF_VAR_github_owner': 'other' if invalid == 'owner' else 'bijux'}), \
                        patch.object(application.subprocess, 'run') as process:
                    with self.assertRaises(SystemExit):
                        application.main()
                final = json.loads(receipt.read_bytes())
                self.assertEqual(final['status'], 'preflight-failed')
                self.assertTrue(final['error'])
                self.assertIs(final['remote_writes'], False)
                process.assert_not_called()

    def test_stopped_preflight_retains_attempted_commit_and_digests_without_writes(self):
        import copy
        import json
        from unittest.mock import patch
        from scripts.execution import application
        receipts = []
        def retain(receipt):
            receipts.append(copy.deepcopy(receipt))
        with patch("sys.argv", ["application", "preflight"]), \
                patch.object(application, "git_head", return_value="a" * 40), \
                patch.object(application, "input_digests", return_value={"inventory": "input-digest"}), \
                patch.object(application, "write_receipt", side_effect=retain), \
                patch.object(application, "API_PLAN") as plan, \
                patch.object(application, "RECEIPT") as receipt, \
                patch.object(application, "preflight", side_effect=ValueError("missing accepted producer")), \
                patch.object(application, "apply_settings") as settings_write, \
                patch.object(application, "terraform") as terraform:
            plan.exists.return_value = False
            receipt.read_text.side_effect = lambda: json.dumps(receipts[-1])
            with self.assertRaisesRegex(ValueError, "missing accepted producer"):
                application.main()
        self.assertEqual(receipts[-1]["status"], "preflight-failed")
        self.assertEqual(receipts[-1]["commit"], "a" * 40)
        self.assertEqual(receipts[-1]["input_digests"], {"inventory": "input-digest"})
        self.assertIs(receipts[-1]["remote_writes"], False)
        settings_write.assert_not_called()
        terraform.assert_not_called()

    def test_interrupted_preflight_persists_terminal_state_and_reraises(self):
        import copy
        import json
        from unittest.mock import patch
        from scripts.execution import application
        records = []
        with patch('sys.argv', ['application', 'plan']), \
                patch.object(application, 'git_head', return_value='a' * 40), \
                patch.object(application, 'input_digests', return_value={}), \
                patch.object(application, 'write_receipt', side_effect=lambda value: records.append(copy.deepcopy(value))), \
                patch.object(application, 'RECEIPT') as path, \
                patch.object(application, 'API_PLAN') as plan, \
                patch.object(application, 'preflight', side_effect=KeyboardInterrupt('operator interrupted')):
            path.read_text.side_effect = lambda: json.dumps(records[-1])
            plan.exists.return_value = False
            with self.assertRaises(KeyboardInterrupt):
                application.main()
        self.assertEqual(records[-1]['status'], 'interrupted')
        self.assertEqual(records[-1]['error'], 'operator interrupted')

    def test_credential_verification_reads_the_family_and_never_writes(self):
        from unittest.mock import patch
        from scripts.execution import application
        def api(path):
            if "/rulesets/" in path:
                return {"bypass_actors": []}
            return [] if "/pulls?" in path else {"check_runs": []}
        with patch.object(application, "require_governance_main"), \
                patch.object(application, "settings_plan"), \
                patch.object(application, "list_rulesets", return_value=[{"name": "main-branch-protection", "id": 1}]), \
                patch.object(application, "gh_api_json", side_effect=api), \
                patch.object(application, "git_head", return_value="a" * 40), \
                patch.object(application, "input_digests", return_value={}), \
                patch.object(application, "write_receipt"), \
                patch.object(application, "apply_settings") as settings_write, \
                patch.object(application, "terraform") as terraform:
            receipt = application.verify_credential()
        self.assertEqual(len(receipt["credential_access"]), 11)
        self.assertEqual(receipt["status"], "credential-verified")
        self.assertIs(receipt["remote_writes"], False)
        settings_write.assert_not_called()
        terraform.assert_not_called()
        with self.assertRaisesRegex(ValueError, "privileged preflight"):
            application.verify_receipt(receipt)

    def test_missing_administrator_visibility_reports_every_repository(self):
        from unittest.mock import patch
        from scripts.execution import application
        with patch.object(application, "require_governance_main"), \
                patch.object(application, "settings_plan"), \
                patch.object(application, "list_rulesets", return_value=[{"name": "main-branch-protection", "id": 1}]), \
                patch.object(application, "gh_api_json", return_value={}) as api, \
                patch.object(application, "git_head", return_value="a" * 40), \
                patch.object(application, "input_digests", return_value={}), \
                patch.object(application, "write_receipt"):
            with self.assertRaisesRegex(ValueError, "administration visibility"):
                application.verify_credential()
        self.assertEqual(api.call_count, 11)

    def test_workflow_defaults_to_preflight_and_requires_explicit_application(self):
        workflow = (ROOT / ".github/workflows/github-governance-apply.yml").read_text()
        self.assertIn("default: preflight", workflow)
        self.assertIn("if: ${{ inputs.operation == 'apply' }}", workflow)
        self.assertIn('case "$APPLY_OPERATION" in', workflow)
        self.assertIn("verify-credential|preflight|apply)", workflow)
        self.assertLess(workflow.index('case "$APPLY_OPERATION" in'), workflow.index("environment: governance-apply"))

    def test_unaccepted_dispatches_fail_before_api_reads(self):
        from unittest.mock import patch
        from scripts.execution.application import require_main
        for repository, event, ref in [("other/repository", "workflow_dispatch", "refs/heads/main"),
                                       ("bijux/bijux-iac", "pull_request", "refs/heads/main"),
                                       ("bijux/bijux-iac", "workflow_dispatch", "refs/heads/feature")]:
            with self.subTest(ref=ref), patch("scripts.execution.application.gh_api_json") as api:
                with self.assertRaises(ValueError):
                    require_main(repository, event, ref, "commit")
                api.assert_not_called()

    def test_accepted_dispatch_must_match_remote_main_and_checked_out_commit(self):
        from unittest.mock import patch
        from scripts.execution.application import require_main
        with patch("scripts.execution.application.gh_api_json", return_value={"sha": "accepted"}), \
                patch("scripts.execution.application.git_head", return_value="accepted"):
            require_main("bijux/bijux-iac", "workflow_dispatch", "refs/heads/main", "accepted")
            with self.assertRaises(ValueError):
                require_main("bijux/bijux-iac", "workflow_dispatch", "refs/heads/main", "outdated")

    def test_pr_planning_does_not_reference_administration_secrets(self):
        from scripts.inventory.publication import workflow_policy
        workflow = (ROOT / ".github/workflows/github-governance-plan.yml").read_text()
        self.assertNotIn("secrets.", workflow)
        document = workflow_policy().parse_workflow(workflow.encode(), "github-governance-plan.yml")
        self.assertEqual(document["on"], {"pull_request": {"branches": ["main"]},"workflow_dispatch":{}})
        self.assertNotIn("contents: write", workflow)
        self.assertFalse(any(name.startswith('TF_VAR_') for name in document['jobs']['plan']['env']))
        from scripts.execution.gitlab_plan import anonymous_environment
        environment=anonymous_environment({'TF_VAR_github_token':'must-be-discarded'},'http://127.0.0.1',ROOT/'artifacts/native-infrastructure/environment-contract')
        self.assertEqual(environment['TF_VAR_github_token'],'')
        self.assertNotIn('GH_TOKEN',environment)

    def test_owned_aggregate_rejects_failure_cancellation_and_skips(self):
        import json
        from scripts.validation.github.contracts import DUTIES
        from scripts.validation.github.governance import prerequisites
        for dependency in DUTIES:
            for result in ["success", "failure", "cancelled", "skipped"]:
                with self.subTest(dependency=dependency, result=result):
                    needs={key:{'result':result if key==dependency else 'success'} for key in DUTIES}
                    environment={'BIJUX_VALIDATION_NEEDS':json.dumps(needs)}
                    if result=='success':self.assertEqual(prerequisites(environment),needs)
                    else:
                        with self.assertRaises(ValueError):prerequisites(environment)

    def test_changed_inputs_and_nonprivileged_plans_are_rejected_before_writes(self):
        from unittest.mock import patch
        from scripts.execution.application import verify_receipt
        with patch("scripts.execution.application.input_digests", return_value={"inventory": "current"}), \
                patch("scripts.execution.application.git_head", return_value="accepted"):
            for receipt in [{"status": "planned", "privileged": False},
                            {"status": "planned", "privileged": True, "commit": "accepted", "input_digests": {"inventory": "old"}}]:
                with self.assertRaises(ValueError):
                    verify_receipt(receipt)

    def test_provider_preservation_refusal_precedes_import_and_plan(self):
        import json
        from unittest.mock import patch
        from scripts.execution import application
        inventory = {"repositories": [{"name": "bijux-canon"}]}
        with patch.object(application, "validated_inventory", return_value=inventory), \
                patch.object(application, "require_governance_main"), \
                patch.object(application, "require_producers", return_value=[]), \
                patch.object(application.subprocess, "check_output", return_value=json.dumps({"terraform_version": application.TERRAFORM_VERSION})), \
                patch.object(application.subprocess, "run"), \
                patch.object(application, "git_head", return_value="accepted"), \
                patch.object(application, "input_digests", return_value={}), \
                patch.object(application, "settings_plan", return_value={}), \
                patch.object(application, "ruleset_snapshot", return_value={"bijux-canon": None}), \
                patch.object(application, "write_receipt"), \
                patch.object(application, "prepare_workspace") as prepare, \
                patch.object(application, "terraform", side_effect=lambda *args, **kwargs: json.dumps(
                    {'terraform_version': application.TERRAFORM_VERSION,
                     'provider_selections': {'registry.terraform.io/integrations/github': '6.13.0'}}
                    if args[0] == 'version' else {})) as terraform, \
                patch.object(application, "require_representable_rulesets", side_effect=ValueError("cannot preserve API protections")), \
                patch.object(application, "import_rulesets") as imports, \
                patch.object(application, "apply_settings") as writes:
            with self.assertRaisesRegex(ValueError, "cannot preserve API protections"):
                application.preflight(True)
        self.assertEqual([call.args[0] for call in terraform.call_args_list], ["init", "version", "validate", "providers"])
        self.assertEqual(terraform.call_args.kwargs, {"capture": True, "workspace": prepare.return_value})
        imports.assert_not_called()
        writes.assert_not_called()

    def test_public_plan_does_not_claim_privileged_preservation(self):
        import json
        from unittest.mock import patch
        from scripts.execution import application
        from tests.terraform.plan_fixtures import EXPORT, values as plan_values
        repository = {'name': 'bijux-canon', 'governance': {'branch_protection': {
            'required_approving_review_count': 0, 'required_status_checks': ['example']}}}
        def terraform(*arguments, **kwargs):
            if arguments[0] == 'version':
                return json.dumps({'terraform_version': application.TERRAFORM_VERSION,
                                   'provider_selections': {'registry.terraform.io/integrations/github': '6.13.0'}})
            values = {"root_module": {"resources": [{"address": 'github_repository_ruleset.main["bijux-canon"]',
                "mode": "managed", "type": "github_repository_ruleset", "name": "main",
                "values": plan_values(repository)}]}}
            return json.dumps({**EXPORT, "resource_changes": [], "planned_values": values,
                               "prior_state": {"values": values}}) if arguments[0] == "show" else ""
        with patch.object(application, "validated_inventory", return_value={"repositories": [repository]}), \
                patch.object(application.subprocess, "check_output", return_value=json.dumps({"terraform_version": application.TERRAFORM_VERSION})), \
                patch.object(application.subprocess, "run"), \
                patch.object(application, "git_head", return_value="accepted"), \
                patch.object(application, "input_digests", return_value={}), \
                patch.object(application, "settings_plan", return_value={}), \
                patch.object(application, "write_receipt"), \
                patch.object(application, "prepare_workspace") as prepare, \
                patch.object(application, "terraform", side_effect=terraform) as calls, \
                patch.object(application, "require_governance_main") as accepted, \
                patch.object(application, "ruleset_snapshot") as snapshots, \
                patch.object(application, "require_representable_rulesets") as preservation, \
                patch.object(application, "import_rulesets"), \
                patch.object(application, "apply_settings") as writes:
            prepare.return_value.plan.read_bytes.return_value = b"read-only plan"
            prepare.return_value.record.return_value = {"schema": 1, "input_digests": {"main.tf.json": "reviewed"}}
            receipt = application.preflight(False)
        self.assertEqual(receipt["status"], "planned")
        self.assertIs(receipt["privileged"], False)
        self.assertIs(receipt["remote_writes"], False)
        self.assertNotIn("ruleset_before_images", receipt)
        self.assertNotIn("provider_schema_digest", receipt)
        self.assertEqual([call.args[0] for call in calls.call_args_list], ["init", "version", "validate", "plan", "show"])
        self.assertTrue(all(call.kwargs["workspace"] is prepare.return_value for call in calls.call_args_list))
        self.assertEqual(receipt["terraform_workspace"]["input_digests"], {"main.tf.json": "reviewed"})
        accepted.assert_not_called()
        snapshots.assert_not_called()
        preservation.assert_not_called()
        writes.assert_not_called()

    def test_bound_saved_plan_bytes_cannot_be_replaced_on_replay(self):
        import hashlib
        from unittest.mock import patch
        from scripts.execution import application
        receipt = {"status": "planned", "privileged": True, "commit": "accepted", "input_digests": {},
                   "plan_digest": hashlib.sha256(b"reviewed plan").hexdigest()}
        with patch.object(application, "git_head", return_value="accepted"), \
                patch.object(application, "input_digests", return_value={}), \
                patch.object(application, "workspace_from_record") as context:
            context.return_value.plan.read_bytes.return_value = b"reviewed plan"
            application.verify_receipt(receipt)
            context.return_value.plan.read_bytes.return_value = b"replacement plan"
            with self.assertRaisesRegex(ValueError, "saved plan changed"):
                application.verify_receipt(receipt)

    def test_settings_discovery_failure_never_patches_an_earlier_repository(self):
        from unittest.mock import patch
        from scripts.execution.application import settings_plan
        inventory = load_inventory()
        responses = []
        for repository in inventory["repositories"]:
            if repository["name"] in {"bijux-iac", "bijux-std"}:
                continue
            responses.append({**merged_repository_settings(inventory, repository),
                              "id": GITHUB_IDENTITIES[repository["name"]],
                              "full_name": "bijux/" + repository["name"], "default_branch": "main"})
        responses[-1] = {"message": "denied"}
        with patch("scripts.execution.application.gh_api_json", side_effect=responses), \
                patch("scripts.execution.application.apply_settings") as patch_settings:
            with self.assertRaises(ValueError):
                settings_plan(inventory)
            patch_settings.assert_not_called()

    def test_reader_hidden_settings_are_explicit_and_never_apply_ready(self):
        from unittest.mock import patch
        from scripts.execution.application import settings_plan
        inventory = load_inventory()
        def response(path):
            name = path.rsplit("/", 1)[1]
            return {"id": GITHUB_IDENTITIES[name], "full_name": "bijux/" + name, "default_branch": "main", "visibility": "public"}
        with patch("scripts.execution.application.gh_api_json", side_effect=response):
            plan = settings_plan(inventory, require_complete=False)
            self.assertIn("allow_merge_commit", plan["bijux-canon"]["unavailable_to_reader"])
            self.assertNotIn("allow_merge_commit", plan["bijux-canon"]["before"])
            with self.assertRaises(ValueError):
                settings_plan(inventory)

    def test_terraform_batch_refusal_precedes_settings_or_transport_writes(self):
        from unittest.mock import patch
        from scripts.execution import application
        from scripts.execution.decision_binding import canonical_digest, create_review
        from tests.execution.test_decision_binding import planned, SOURCE
        receipt = {**planned(), "transport": "terraform", "settings": {}, "ruleset_before_images": {},
                   "ruleset_plan": [], "completed": []}
        prior = create_review(receipt, SOURCE)
        with patch.object(application, "require_governance_main"), patch.object(application, "verify_receipt"), \
                patch.object(application, "read_review_artifact", return_value=(prior, {"source": SOURCE})), \
                patch.object(application, "write_receipt"), patch.object(application, "apply_settings") as settings_write, \
                patch.object(application, "terraform") as terraform, patch.object(application, "audit") as live_audit:
            with self.assertRaisesRegex(ValueError, "per-target freshness"):
                application.apply(receipt, reviewed_run="101", reviewed_attempt="1", reviewed_digest=canonical_digest(prior))
        settings_write.assert_not_called()
        terraform.assert_not_called()
        live_audit.assert_not_called()
        self.assertEqual(receipt["status"], "review-refused")
        self.assertNotIn("completed", receipt.get("operations", {}))

    def test_ruleset_drift_refuses_before_any_settings_or_terraform_write(self):
        from unittest.mock import patch
        from scripts.execution import application
        from scripts.execution.decision_binding import canonical_digest, create_review
        from tests.execution.test_decision_binding import planned, SOURCE
        receipt = {**planned(), "settings": {}, "ruleset_before_images": {}, "ruleset_plan": [], "completed": []}
        prior = create_review(receipt, SOURCE)
        with patch.object(application, "require_governance_main"), patch.object(application, "verify_receipt"), \
                patch.object(application, "read_review_artifact", return_value=(prior, {"source": SOURCE})), \
                patch.object(application, "settings_plan", return_value={}), \
                patch.object(application, "require_ruleset_snapshot", side_effect=ValueError("live rulesets changed")), \
                patch.object(application, "apply_settings") as settings_write, \
                patch.object(application, "terraform") as terraform:
            with self.assertRaisesRegex(ValueError, "live rulesets changed"):
                application.apply(receipt, reviewed_run="101", reviewed_attempt="1", reviewed_digest=canonical_digest(prior))
        settings_write.assert_not_called()
        terraform.assert_not_called()

    def test_api_transport_refuses_repository_settings_writes_before_rulesets(self):
        from unittest.mock import patch
        from scripts.execution import application
        from scripts.execution.decision_binding import canonical_digest, create_review
        from tests.execution.test_decision_binding import planned, SOURCE
        settings = {"bijux-canon": {"before": {"has_wiki": False}, "after": {"has_wiki": True}}}
        receipt = {**planned(), "settings": settings, "ruleset_before_images": {}, "ruleset_plan": [], "completed": []}
        prior = create_review(receipt, SOURCE)
        with patch.object(application, "require_governance_main"), patch.object(application, "verify_receipt"), \
                patch.object(application, "read_review_artifact", return_value=(prior, {"source": SOURCE})), \
                patch.object(application, "settings_plan", return_value=settings), \
                patch.object(application, "require_ruleset_snapshot") as read, \
                patch.object(application, "apply_settings") as settings_write, \
                patch.object(application, "apply_api_operation") as ruleset_write, \
                patch.object(application, "terraform") as terraform:
            with self.assertRaisesRegex(ValueError, "refuses repository settings writes"):
                application.apply(receipt, reviewed_run="101", reviewed_attempt="1", reviewed_digest=canonical_digest(prior))
        read.assert_not_called()
        settings_write.assert_not_called()
        ruleset_write.assert_not_called()
        terraform.assert_not_called()

    def test_standalone_settings_reject_arbitrary_scope_before_patch(self):
        from unittest.mock import patch
        from scripts.github.settings import apply_settings
        with patch("scripts.github.settings.subprocess.run") as run:
            with self.assertRaises(SystemExit):
                apply_settings("other", "bijux-iac", {})
            with self.assertRaises(ValueError):
                apply_settings("bijux", "outside-family", {})
            run.assert_not_called()


class AuthorityPreparationAdmissionTests(unittest.TestCase):
    def test_preparing_control_planes_stop_before_github_admission_and_writes(self):
        from unittest.mock import patch
        from scripts.execution import application
        with patch.dict('os.environ', {'BIJUX_GITHUB_READ_URL': ''}), \
                patch.object(application, 'validated_inventory', return_value=load_inventory()), \
                patch.object(application, 'require_accepted_main') as admitted, \
                patch.object(application, 'apply_settings') as writes, \
                patch.object(application, 'terraform') as terraform:
            with self.assertRaisesRegex(ValueError, 'GitLab-owned mirrors: bijux-iac, bijux-std'):
                application.require_governance_main()
        admitted.assert_not_called()
        writes.assert_not_called()
        terraform.assert_not_called()

    def test_anonymous_transport_cannot_supply_any_privileged_governance_path(self):
        from unittest.mock import patch
        from scripts.execution import application
        for operation in (application.verify_credential, application.api_preflight,
                          lambda: application.preflight(True), lambda: application.apply({})):
            with self.subTest(operation=operation), \
                    patch.dict('os.environ', {'BIJUX_GITHUB_READ_URL': 'http://127.0.0.1:1234/api/v3'}), \
                    patch.object(application, 'require_accepted_main', side_effect=AssertionError('privileged admission attempted')), \
                    patch.object(application, 'gh_api_json', side_effect=AssertionError('privileged API attempted')), \
                    patch.object(application, 'apply_settings', side_effect=AssertionError('write attempted')), \
                    patch.object(application, 'terraform', side_effect=AssertionError('Terraform attempted')):
                with self.assertRaisesRegex(ValueError, 'anonymous transport cannot authorize privileged governance'):
                    operation()

    def test_all_privileged_governance_entrypoints_require_the_preparation_guard(self):
        from unittest.mock import patch
        from scripts.execution import application
        for operation in (application.verify_credential, application.api_preflight,
                          lambda: application.preflight(True), lambda: application.apply({})):
            with self.subTest(operation=operation), \
                    patch.object(application, 'validated_inventory', return_value=load_inventory()), \
                    patch.object(application, 'require_governance_main', side_effect=ValueError('authority preparation')) as guard, \
                    patch.object(application, 'gh_api_json') as api, \
                    patch.object(application, 'apply_settings') as writes, \
                    patch.object(application, 'terraform') as terraform:
                with self.assertRaisesRegex(ValueError, 'authority preparation'):
                    operation()
                guard.assert_called_once_with()
                api.assert_not_called()
                writes.assert_not_called()
                terraform.assert_not_called()

    def test_accepted_plan_inputs_bind_the_independent_authority_inventory(self):
        import hashlib
        from scripts.execution import application
        expected=hashlib.sha256((ROOT/'inventory/repository-authority.json').read_bytes()).hexdigest()
        self.assertEqual(application.input_digests()['inventory/repository-authority.json'],expected)


if __name__ == "__main__":
    unittest.main()
