from __future__ import annotations

import copy
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from scripts.execution import publication
from tests.publication.fixtures import workflow_directory_fixture
from scripts.github import publication as live_publication
from scripts.inventory.publication import publisher_declarations, validate_request, validate_publisher, workflow_policy
from scripts.inventory.repositories import ROOT, load_inventory


class PublicationBoundaryTests(unittest.TestCase):
    def test_non_string_workflow_refuses_before_capability_io(self):
        from scripts.inventory import publication as declarations
        with patch.object(declarations, 'publisher_declarations', side_effect=AssertionError('unvalidated capability IO')):
            for value in (None, [], {}, 1):
                with self.subTest(value=value), self.assertRaises(ValueError):
                    declarations.validate_request({}, 'bijux-std', value, 'a' * 40, 'v0.1.0')

    def test_typed_foundation_capability_does_not_enter_generic_product_dispatch(self):
        from scripts.inventory import publication as declarations
        original = json.loads((ROOT / '.github/standards/repo-config.manifest.json').read_text())
        policy = workflow_policy()
        for invalid in (None, 'product', 'unbound', 'policy'):
            manifest = copy.deepcopy(original)
            name = 'bijux-core' if invalid == 'product' else 'bijux-std'
            entry = next(row for row in manifest['repositories'] if row['name'] == name)
            if 'release-foundation-image' not in entry['workflow_allowlist']:
                entry['workflow_allowlist'].append('release-foundation-image')
            declared = entry['workflow_execution_policy']['publication_entrypoints']
            declared['release-foundation-image'] = {'mode': 'manual-only', 'controller': 'iac'}
            if invalid == 'unbound': entry['workflow_allowlist'].remove('release-foundation-image')
            if invalid == 'policy': declared['release-foundation-image'] = {'mode': 'automatic'}
            with self.subTest(invalid=invalid), patch.object(declarations, 'workflow_policy', return_value=policy), \
                    patch.object(declarations, 'ROOT') as root:
                root.__truediv__.return_value.read_text.return_value = json.dumps(manifest)
                if invalid:
                    with self.assertRaisesRegex(ValueError, 'foundation image capability'):
                        declarations.publisher_declarations(load_inventory())
                else:
                    result = declarations.publisher_declarations(load_inventory())
                    self.assertNotIn('release-foundation-image', result['bijux-std'])
                    with self.assertRaisesRegex(ValueError, 'separate source-owned'):
                        declarations.validate_request(load_inventory(), 'bijux-std', 'release-foundation-image',
                            'a' * 40, 'v0.1.0', require_published=False)

    def test_capabilities_come_from_the_accepted_standard_and_delivery_inventory(self):
        inventory = load_inventory()
        declarations = publisher_declarations(inventory)
        self.assertEqual(len(declarations), 13)
        self.assertEqual(declarations["bijux-iac"]["deploy-docs"]["destination"],
                         {"repository": "bijux.github.io", "path": "/infrastructure/"})
        self.assertEqual(declarations["bijux-std"]["deploy-docs"]["destination"],
                         {"repository": "bijux.github.io", "path": "/standards/"})
        validate_request(inventory, "bijux-core", "release-pypi", "a" * 40, "v1.2.3")
        validate_request(inventory, "bijux.github.io", "deploy-docs", "a" * 40, "")
        validate_request(inventory, "bijux-genomics", "deploy-docs", "a" * 40, "", require_published=False)
        validate_request(inventory, "bijux-iac", "deploy-docs", "a" * 40, "")
        validate_request(inventory, "bijux-genomics", "deploy-docs", "a" * 40, "")
        for repository, workflow, commit, tag in [
            ("outside-family", "deploy-docs", "a" * 40, ""),
            ("bijux-iac", "release-github", "a" * 40, "v1.2.3"),
            ("bijux-genomics", "release-ghcr", "a" * 40, "v1.2.3"),
            ("bijux.github.io", "release-pypi", "a" * 40, "v1.2.3"),
            ("bijux-canon", "release-crates", "a" * 40, "v1.2.3"),
            ("bijux-canon", "release-pypi", "main", "v1.2.3"),
            ("bijux-canon", "release-pypi", "a" * 40, ""),
            ("bijux.github.io", "deploy-docs", "a" * 40, "v1.2.3"),
        ]:
            with self.subTest(repository=repository, workflow=workflow), self.assertRaises(ValueError):
                validate_request(inventory, repository, workflow, commit, tag)

    def test_unaccepted_controller_code_stops_before_target_or_app_reads(self):
        with patch.object(publication, "require_accepted_main", side_effect=ValueError("unaccepted controller")), \
                patch.object(publication, "gh_api_json") as api:
            with self.assertRaisesRegex(ValueError, "unaccepted controller"):
                publication.request("bijux.github.io", "deploy-docs", "a" * 40, "")
        api.assert_not_called()

    def test_inventory_rejects_a_publisher_without_the_controller_policy(self):
        from scripts.inventory.validate import validate_inventory
        from scripts.inventory import publication as declarations
        manifest = json.loads((ROOT / ".github/standards/repo-config.manifest.json").read_text())
        entry = next(value for value in manifest["repositories"] if value["name"] == "bijux-core")
        entry["workflow_execution_policy"]["publication_entrypoints"]["release-pypi"] = {"mode": "manual-only"}
        policy = workflow_policy()
        with patch.object(declarations, "workflow_policy", return_value=policy), \
                patch.object(declarations, "ROOT") as root:
            root.__truediv__.return_value.read_text.return_value = json.dumps(manifest)
            with self.assertRaisesRegex(SystemExit, "manual IaC control"):
                validate_inventory(load_inventory())

    def test_inventory_requires_explicit_foundation_documentation_routes(self):
        from scripts.inventory import publication as declarations
        manifest = json.loads((ROOT / ".github/standards/repo-config.manifest.json").read_text())
        policy = workflow_policy()
        for name in ("bijux-iac", "bijux-std"):
            for missing in ("publication_entrypoints", "workflow_execution_policy"):
                changed = copy.deepcopy(manifest)
                entry = next(value for value in changed["repositories"] if value["name"] == name)
                if missing == "workflow_execution_policy":
                    del entry[missing]
                else:
                    del entry["workflow_execution_policy"][missing]
                with self.subTest(repository=name, missing=missing), \
                        patch.object(declarations, "workflow_policy", return_value=policy), \
                        patch.object(declarations, "ROOT") as root:
                    root.__truediv__.return_value.read_text.return_value = json.dumps(changed)
                    with self.assertRaisesRegex(ValueError, "explicit publication capability"):
                        declarations.publisher_declarations(load_inventory())

    def test_app_with_additional_permissions_is_rejected_before_consumer_reads(self):
        app = {"id": 12, "owner": {"login": "bijux"}, "permissions": {**publication.APP_PERMISSIONS, "administration": "write"}}
        with patch.object(publication, "require_accepted_main"), \
                patch.dict(os.environ, {"PUBLICATION_CONTROLLER_ACTOR": "bijux-publication[bot]", "PUBLICATION_APP_ID": "12"}), \
                patch.object(publication, "gh_api_json", return_value=app) as api:
            with self.assertRaisesRegex(ValueError, "exactly"):
                publication.request("bijux.github.io", "deploy-docs", "a" * 40, "")
        api.assert_called_once_with("apps/bijux-publication")

    def test_valid_personal_account_app_request_uses_consumer_trust_and_shared_admission(self):
        policy = workflow_policy()
        document = {"on": {"workflow_dispatch": {"inputs": {"accepted_commit": {"required": True}}}},
                    "jobs": {"publication_admission": policy.publication.controller_admission_job("deploy-docs")}}
        app = {"id": 12, "owner": {"login": "bijux", "type": "User"}, "permissions": publication.APP_PERMISSIONS}
        sources = workflow_directory_fixture(document)
        from unittest.mock import Mock
        admit = Mock(return_value={"commit": "a" * 40})
        with patch.object(publication, "require_accepted_main"), \
                patch.object(publication, "workflow_policy", return_value=policy), \
                patch.object(policy, "parse_workflow", return_value=document), \
                patch.object(publication.runpy, "run_path", return_value={"admit": admit, "POLICY": policy}), \
                patch.dict(os.environ, {"PUBLICATION_CONTROLLER_ACTOR": "bijux-publication[bot]",
                                       "PUBLICATION_APP_ID": "12", "PUBLICATION_CONTROLLER_ACTOR_ID": "123"}), \
                patch.object(publication, "gh_api_json", side_effect=[app, {"value": "123"}, *sources.values(),
                                                                      {"sha": "a" * 40}]):
            receipt = publication.request("bijux.github.io", "deploy-docs", "a" * 40, "")
            self.assertEqual(receipt["commit"], "a" * 40)
            self.assertEqual(receipt["destination"], {"repository": "bijux.github.io", "commit": "a" * 40, "path": "/"})
        environment = admit.call_args.args[0]
        self.assertEqual(environment["PUBLICATION_CONTROLLER_ACTOR_ID"], "123")
        self.assertEqual(environment["PUBLICATION_ACTOR_ID"], "123")
        self.assertEqual(environment["PUBLICATION_TRIGGERING_ACTOR"], "bijux-publication[bot]")
        self.assertEqual(environment["PUBLICATION_RUN_SHA"], "a" * 40)

    def test_dispatch_sends_only_immutable_inputs_and_retains_failed_dispatch(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "artifacts") as directory, \
                patch.object(publication, "ROOT", Path(directory)), \
                patch.object(publication, "request", return_value={"commit": "a" * 40, "workflow_file": "release-pypi.yml"}), \
                patch.dict(os.environ, {"GITHUB_SHA": "b" * 40, "GITHUB_RUN_ID": "12"}), \
                patch.object(publication.subprocess, "run") as run:
            receipt = publication.dispatch("bijux-canon", "release-pypi", "a" * 40, "v1.2.3")
            self.assertEqual(receipt["status"], "dispatched")
            self.assertEqual(json.loads(run.call_args.kwargs["input"]),
                             {"ref": "main", "inputs": {"accepted_commit": "a" * 40, "release_tag": "v1.2.3"}})
            self.assertEqual(receipt["controller_commit"], "b" * 40)
            run.side_effect = subprocess.CalledProcessError(1, ["gh", "api"])
            with self.assertRaises(subprocess.CalledProcessError):
                publication.dispatch("bijux-canon", "release-pypi", "a" * 40, "v1.2.3")
            stored = json.loads((Path(directory) / "artifacts/publication/request.json").read_text())
            self.assertEqual(stored["status"], "dispatch-failed")
            self.assertIsNone(stored["remote_writes"])
            self.assertIs(stored["remote_write_attempted"], True)

    def test_preflight_retains_complete_admission_without_dispatch(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "artifacts") as directory, \
                patch.object(publication, "ROOT", Path(directory)), \
                patch.object(publication, "request", return_value={"commit": "a" * 40, "required_commit_checks": ["verification-ready"]}), \
                patch.dict(os.environ, {"GITHUB_SHA": "b" * 40, "GITHUB_RUN_ID": "12"}), \
                patch.object(publication.subprocess, "run") as write:
            receipt = publication.preflight("bijux.github.io", "deploy-docs", "a" * 40, "")
            self.assertEqual(receipt["status"], "admitted")
            self.assertIs(receipt["remote_writes"], False)
            self.assertEqual(json.loads((Path(directory) / "artifacts/publication/request.json").read_text()), receipt)
        write.assert_not_called()

    def test_initial_receipt_survives_a_credential_creation_failure(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "artifacts") as directory, \
                patch.object(publication, "ROOT", Path(directory)), \
                patch.object(publication, "require_accepted_main"), \
                patch("sys.argv", ["publication", "validate"]), \
                patch.dict(os.environ, {"GITHUB_SHA": "b" * 40, "GITHUB_RUN_ID": "12",
                                       "PUBLICATION_OPERATION": "verify-credential",
                                       "PUBLICATION_TARGET_REPOSITORY": "bijux.github.io",
                                       "PUBLICATION_TARGET_WORKFLOW": "deploy-docs",
                                       "PUBLICATION_TARGET_COMMIT": "a" * 40, "PUBLICATION_TARGET_TAG": ""}), \
                patch.object(publication, "gh_api_json") as api:
            publication.main()
            saved = json.loads((Path(directory) / "artifacts/publication/request.json").read_text())
            self.assertEqual(saved["status"], "operation-not-completed")
            self.assertEqual(saved["controller_commit"], "b" * 40)
            self.assertIs(saved["remote_writes"], False)
        api.assert_not_called()
        workflow = (ROOT / ".github/workflows/publication-control.yml").read_text()
        self.assertLess(workflow.index('scripts.publication.github.admission'),
                        workflow.index('secrets.BIJUX_PUBLICATION_APP_PRIVATE_KEY'))

    def test_credential_verification_observes_scoped_reads_without_requiring_publisher_trust(self):
        responses = [{"id": 12, "owner": {"login": "bijux"}, "permissions": publication.APP_PERMISSIONS},
                     {"id": 123, "type": "Bot"}, {"full_name": "bijux/bijux.github.io", "default_branch": "main"},
                     {"sha": "a" * 40}, {"check_runs": []}, {"workflows": []}, {"variables": []}]
        with tempfile.TemporaryDirectory(dir=ROOT / "artifacts") as directory, \
                patch.object(publication, "ROOT", Path(directory)), \
                patch.object(publication, "require_accepted_main"), \
                patch.dict(os.environ, {"GITHUB_SHA": "b" * 40, "GITHUB_RUN_ID": "12",
                                       "PUBLICATION_CONTROLLER_ACTOR": "bijux-publication[bot]",
                                       "PUBLICATION_CONTROLLER_ACTOR_ID": "123", "PUBLICATION_APP_ID": "12"}), \
                patch.object(publication, "gh_api_json") as api, \
                patch.object(publication.subprocess, "run") as write:
            api.side_effect = copy.deepcopy(responses)
            receipt = publication.verify_credential("bijux.github.io", "deploy-docs", "a" * 40, "")
            self.assertEqual(receipt["status"], "credential-verified")
            self.assertIs(receipt["remote_writes"], False)
            self.assertIs(receipt["dispatch_write_permission_tested"], False)
            self.assertEqual(api.call_args_list[-1].args, ("repos/bijux/bijux.github.io/actions/variables?per_page=1",))
            for changed in [dict(responses[1], id=999), dict(responses[3], sha="c" * 40), {"variables": None}]:
                denied = copy.deepcopy(responses)
                index = 1 if "id" in changed else 3 if "sha" in changed else 6
                denied[index] = changed
                api.side_effect = denied
                with self.subTest(response=changed), self.assertRaises(ValueError):
                    publication.verify_credential("bijux.github.io", "deploy-docs", "a" * 40, "")
                saved = json.loads((Path(directory) / "artifacts/publication/request.json").read_text())
                self.assertEqual(saved["status"], "credential-verification-failed")
                self.assertIs(saved["remote_writes"], False)
        write.assert_not_called()

    def test_credential_verification_accepts_opaque_tokens_without_recording_secrets(self):
        responses = [{"id": 12, "owner": {"login": "bijux"}, "permissions": publication.APP_PERMISSIONS},
                     {"id": 123, "type": "Bot"}, {"full_name": "bijux/bijux.github.io", "default_branch": "main"},
                     {"sha": "a" * 40}, {"check_runs": []}, {"workflows": []}, {"variables": []}]
        tokens = [("ghs_" + "a" * 36, "opaque"),
                  ("ghs_12_" + "a" * 170 + "." + "b" * 170 + "." + "c" * 171, "stateless"),
                  ("ghs_12_" + "a" * 1000 + "." + "b" * 1000 + ".signature", "stateless"),
                  ("unclassified_opaque_token", "opaque")]
        for token, observed in tokens:
            with self.subTest(characters=len(token)), \
                    tempfile.TemporaryDirectory(dir=ROOT / "artifacts") as directory, \
                    patch.object(publication, "ROOT", Path(directory)), \
                    patch.object(publication, "require_accepted_main"), \
                    patch.dict(os.environ, {"GITHUB_SHA": "b" * 40, "GITHUB_RUN_ID": "12",
                                           "PUBLICATION_CONTROLLER_ACTOR": "bijux-publication[bot]",
                                           "PUBLICATION_CONTROLLER_ACTOR_ID": "123", "PUBLICATION_APP_ID": "12",
                                           "GH_TOKEN": token}), \
                    patch.object(publication, "gh_api_json", side_effect=copy.deepcopy(responses)), \
                    patch.object(publication.subprocess, "run") as write:
                receipt = publication.verify_credential("bijux.github.io", "deploy-docs", "a" * 40, "")
                self.assertEqual(receipt["status"], "credential-verified")
                self.assertEqual(receipt["credential_transport"], {"characters": len(token), "observed_format": observed})
                self.assertEqual(os.environ["GH_TOKEN"], token)
                serialized = (Path(directory) / "artifacts/publication/request.json").read_text()
                self.assertNotIn(token, serialized)
                self.assertIs(receipt["remote_writes"], False)
                write.assert_not_called()

    def test_denied_admission_cannot_dispatch(self):
        with patch.object(publication, "request", side_effect=ValueError("unhealthy checks")), \
                patch.object(publication.subprocess, "run") as write:
            with self.assertRaisesRegex(ValueError, "unhealthy checks"):
                publication.dispatch("bijux-canon", "release-pypi", "a" * 40, "v1.2.3")
        write.assert_not_called()

    def test_canonical_admission_controls_every_publisher_job(self):
        policy = workflow_policy()
        document = {"on": {"workflow_dispatch": {"inputs": {"accepted_commit": {"required": True}}}},
                    "jobs": {"publication_admission": policy.publication.controller_admission_job("deploy-docs"),
                             "publish": {"needs": ["publication_admission"], "if": "${{ needs.publication_admission.result == 'success' && (success()) }}"}}}
        validate_publisher(policy, "deploy-docs", document)
        for change in [lambda value: value["on"].update(push={}),
                       lambda value: value["jobs"]["publication_admission"].update(permissions={"contents": "write"}),
                       lambda value: value["jobs"]["publish"].update(needs=[]),
                       lambda value: value["jobs"]["publish"].update(**{"if": "always()"}),
                       lambda value: value["jobs"]["publish"].update(**{"if": "${{ always() || needs.publication_admission.result == 'success' }}"}),
                       lambda value: value.update(jobs=None),
                       lambda value: value["on"]["workflow_dispatch"]["inputs"].update(accepted_commit=True)]:
            changed = copy.deepcopy(document)
            change(changed)
            with self.assertRaises(ValueError):
                validate_publisher(policy, "deploy-docs", changed)

    def test_audit_rejects_renamed_publishers_and_automatic_reusable_callers(self):
        policy = workflow_policy()
        for document in [
            {"on": {"push": {}}, "jobs": {"ship": {"steps": [{"run": "cargo publish"}]}}},
            {"on": {"push": {}}, "jobs": {"ship": {"uses": "bijux/bijux-canon/.github/workflows/release-pypi.yml@main"}}},
        ]:
            self.assertTrue(live_publication.publication_mismatches(policy, {}, {"renamed.yml": document}))
        ordinary_ci = {"on": {"push": {}}, "jobs": {"test": {"steps": [{"uses": "actions/upload-artifact@" + "a" * 40}]}}}
        self.assertEqual(live_publication.publication_mismatches(policy, {}, {"ci.yml": ordinary_ci}), [])

    def test_audit_records_complete_family_when_live_reads_are_denied(self):
        with patch.object(live_publication, "gh_api_json", side_effect=ValueError("read denied")):
            receipt = live_publication.audit(load_inventory(), "123")
        self.assertEqual(len(receipt["repositories"]), 13)
        self.assertEqual(receipt["status"], "drift")
        self.assertIs(receipt["remote_writes"], False)
        self.assertTrue(all(entry["mismatches"] for entry in receipt["repositories"]))

    def test_publication_workflow_is_manual_and_secrets_follow_admission(self):
        from tests.publication.test_pipeline import documents
        workflow = documents(ROOT / '.github/workflows/publication-control.yml')[0]
        self.assertEqual(set(workflow['on']), {'workflow_dispatch'})
        operation = workflow['on']['workflow_dispatch']['inputs']['operation']
        self.assertEqual(operation['default'], 'preflight')
        self.assertEqual(operation['options'], ['verify-credential', 'preflight', 'dispatch'])
        admission = workflow['jobs']['admission'];execution = workflow['jobs']['execution']
        self.assertEqual(execution['needs'], 'admission')
        self.assertEqual(execution['environment'], 'publication-control')
        self.assertIn('scripts.publication.github.admission', admission['steps'][-1]['run'])
        self.assertNotIn('secrets.', json.dumps(admission))
        control = [step for step in execution['steps'] if step.get('id') == 'control']
        self.assertEqual(len(control), 1)
        self.assertEqual(control[0]['run'], 'python3 -B -m scripts.publication.github.credentials')
        signer = [step for step in execution['steps'] if step.get('id') == 'attest']
        self.assertEqual(len(signer), 1)
        self.assertLess(execution['steps'].index(control[0]), execution['steps'].index(signer[0]))
        self.assertEqual(signer[0]['with']['subject-path'], '${{ steps.control.outputs.claim_directory }}/claim.json')
        self.assertIn('secrets.BIJUX_PUBLICATION_APP_PRIVATE_KEY', json.dumps(execution))

    def test_retired_controller_refuses_before_reading_or_minting_credentials(self):
        with patch.object(publication, 'gh_api_json') as api, patch.object(publication.subprocess, 'run') as post:
            with self.assertRaisesRegex(ValueError, 'Retired publication controller'):
                publication.admit_controller('bijux.github.io', 'deploy-docs', 'a' * 40, '')
        api.assert_not_called();post.assert_not_called()


if __name__ == "__main__":
    unittest.main()
