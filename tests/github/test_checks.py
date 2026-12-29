"""Select source roles after mocked qualification; REST admission is tested separately."""
from __future__ import annotations

import copy
import subprocess
import unittest
from unittest.mock import call, patch

from scripts.github import api, checks
from scripts.inventory.repositories import load_inventory
from scripts.inventory.workflows import merged_workflow_execution
from tests.github.workflow_fixtures import manifest_response, producer_source, workflow_directory

MAIN = "a" * 40
PR = "b" * 40
REPOSITORY = {"id": 1200062971, "full_name": "bijux/bijux-canon", "default_branch": "main"}


def run(context: str, commit: str = MAIN, *, identity: int = 1, conclusion: str = "success", app: int = 15368) -> dict:
    return {"id": identity, "name": context, "head_sha": commit, "app": {"id": app},
            "status": "completed", "conclusion": conclusion,
            "producer": producer_source(context, commit, main=MAIN)}


class AcceptedProducerTests(unittest.TestCase):
    def setUp(self):
        self.inventory = load_inventory()
        self.inventory["repositories"] = [repo for repo in self.inventory["repositories"] if repo["name"] == "bijux-canon"]
        self.contexts = self.inventory["repositories"][0]["governance"]["branch_protection"]["required_status_checks"]
        self.inventory["repositories"] = self.inventory["repositories"][:1]
        self.inventory["repositories"][0]["governance"]["workflow_execution"] = {"main_verification": "existing-events"}

    def evidence(self, main_runs, pr_runs=(), prs=None):
        if prs is None:
            prs = [{"number": 1, "merged_at": "2026-10-10T12:00:00Z", "head": {"sha": PR, "ref": "feature", "repo": dict(REPOSITORY)}, "merge_commit_sha": MAIN, "base": {"ref": "main", "sha": "d" * 40, "repo": dict(REPOSITORY)}, "state": "closed", "user": {"login": "bijux"}}]
        policy = merged_workflow_execution(self.inventory, self.inventory['repositories'][0])
        self.pr_fixture = next((pr for pr in prs if pr.get('merge_commit_sha') == MAIN), None)
        with patch.object(checks, "gh_api_json", side_effect=[dict(REPOSITORY), {"sha": MAIN, "parents": [{"sha": "d" * 40}, {"sha": PR}]}, prs,
                          manifest_response(policy), workflow_directory(), {"sha": MAIN}, dict(REPOSITORY)]), \
                patch.object(checks, "check_runs", side_effect=[main_runs, pr_runs if isinstance(pr_runs, Exception) else list(pr_runs)]) as sources:
            result = checks.producer_evidence(self.inventory)
            self.source_calls = sources.call_args_list
            return result

    def test_healthy_main_and_accepted_pr_only_checks_retain_source_bindings(self):
        receipt = self.evidence([run(context) for context in self.contexts], [run("policy / pr approval", PR)])
        self.assertEqual(receipt["status"], "producers-verified")
        self.assertIs(receipt["remote_writes"], False)
        observed = {item["context"]: item for item in receipt["repositories"][0]["checks"]}
        self.assertEqual(observed["policy / pr approval"]["commit"], PR)
        self.assertEqual(observed["std / report"]["commit"], MAIN)
        self.assertTrue(all(item["app_id"] == 15368 for item in observed.values()))

    def test_failed_latest_main_attempt_cannot_borrow_older_or_pr_success(self):
        for conclusion in ("failure", "cancelled", "skipped", None):
            with self.subTest(conclusion=conclusion):
                runs = [run(context) for context in self.contexts]
                retry = run("std / report", identity=2, conclusion=conclusion)
                if conclusion is None:
                    retry["status"] = "in_progress"
                receipt = self.evidence(runs + [retry], [run(context, PR) for context in self.contexts])
                self.assertEqual(len(receipt["errors"]), 1)
                self.assertIn("std / report", receipt["errors"][0])

    def test_missing_main_result_cannot_borrow_green_pr_result(self):
        receipt = self.evidence([run(context) for context in self.contexts if context != "std / report"],
                                [run(context, PR) for context in self.contexts])
        self.assertEqual(len(receipt["errors"]), 1)
        self.assertIn("std / report", receipt["errors"][0])
        observed = {item["context"]: item for item in receipt["repositories"][0]["checks"]}
        self.assertNotIn("std / report", observed)
        self.assertEqual(observed["policy / pr approval"]["commit"], PR)

    def test_existing_events_qualifies_only_the_declared_source_role_contexts(self):
        main = [run(context, conclusion='failure' if context == 'policy / pr approval' else 'success')
                for context in self.contexts]
        pr = [run('policy / pr approval', PR), run('std / report', PR, conclusion='failure')]
        receipt = self.evidence(main, pr)
        self.assertEqual(receipt['status'], 'producers-verified')
        self.assertEqual(self.source_calls, [
            call('bijux-canon', MAIN, required_contexts=set(self.contexts) - {'policy / pr approval'}),
            call('bijux-canon', PR, required_contexts={'policy / pr approval'}, accepted_pr=self.pr_fixture)])

    def test_unavailable_pr_source_preserves_both_populations_as_diagnostics(self):
        main = [run(context) for context in self.contexts]
        unavailable = checks.CheckObservationUnavailable('immutable executed pull request workflow revision is unavailable',
                                                       [run('policy / pr approval', PR, identity=999)])
        receipt = self.evidence(main, unavailable)
        self.assertEqual(receipt['status'], 'producers-unverified')
        self.assertEqual(receipt['repositories'][0]['checks'], [])
        observed = receipt['repositories'][0]['observed_checks']
        self.assertEqual(len(observed), len(self.contexts) + 1)
        self.assertEqual({row['head_sha'] for row in observed}, {MAIN, PR})

    def test_wrong_event_ref_or_workflow_source_cannot_establish_main_evidence(self):
        for change in ({'event': 'pull_request'}, {'event': 'pull_request_target'},
                       {'head_branch': 'other'}, {'workflow_path': '.github/workflows/untrusted.yml'},
                       {'workflow_blob_sha': 'f' * 40}, {'workflow_name': 'wrong owner'}):
            with self.subTest(change=change):
                runs = [run(context) for context in self.contexts]
                target = next(row for row in runs if row['name'] == 'verification-ready')
                target['producer'].update(change)
                receipt = self.evidence(runs, [run('policy / pr approval', PR)])
                self.assertEqual(len(receipt['errors']), 1)
                self.assertIn('verification-ready', receipt['errors'][0])

    def test_successful_retry_supersedes_an_older_failure(self):
        runs = [run(context) for context in self.contexts]
        runs.extend([run("std / report", identity=2, conclusion="failure"), run("std / report", identity=3)])
        receipt = self.evidence(runs, [run("policy / pr approval", PR)])
        self.assertFalse(receipt["errors"])

    def test_wrong_commit_or_app_cannot_establish_a_producer(self):
        for commit, app in (("c" * 40, 15368), (MAIN, 999)):
            with self.subTest(commit=commit, app=app):
                runs = [run(context, commit, app=app) for context in self.contexts]
                receipt = self.evidence(runs)
                self.assertEqual(len(receipt["errors"]), len(self.contexts))

    def test_unrelated_merge_cannot_replace_the_current_main_pr(self):
        older = {"number": 1, "merged_at": "2026-10-09T12:00:00Z", "head": {"sha": "c" * 40}, "merge_commit_sha": "e" * 40}
        newer = {"number": 2, "merged_at": "2026-10-10T12:00:00Z", "head": {"sha": PR, "ref": "feature", "repo": dict(REPOSITORY)}, "merge_commit_sha": MAIN, "base": {"ref": "main", "sha": "d" * 40, "repo": dict(REPOSITORY)}, "state": "closed", "user": {"login": "bijux"}}
        approval = run("policy / pr approval", PR)
        approval['producer']['pull_requests'] = [2]
        approval['producer']['pull_request_sources'][0]['number'] = 2
        receipt = self.evidence([run(context) for context in self.contexts], [approval], [older, newer])
        self.assertEqual(receipt["repositories"][0]["accepted_pr"]["number"], 2)
        self.assertFalse(receipt["errors"])

    def test_malformed_check_pages_and_runs_fail_closed(self):
        valid = run("std / report")
        malformed = copy.deepcopy(valid)
        malformed["id"] = True
        suite = {"total_count": 1, "check_suites": [
            {"id": 11, "head_sha": MAIN, "app": {"id": 15368}}]}
        responses = ([{}], [suite, {"total_count": 1, "check_runs": {}}],
                     [suite, {"total_count": 1, "check_runs": [malformed]}],
                     [suite, {"total_count": 1, "check_runs": [None]}])
        for pages in responses:
            with self.subTest(pages=pages), patch.object(checks, "gh_api_json", side_effect=pages) as read, \
                    patch.object(api, "public_api_json", side_effect=AssertionError("fixture reached anonymous transport")), \
                    patch.object(api.subprocess, "check_output", side_effect=AssertionError("fixture reached CLI transport")):
                with self.assertRaisesRegex(ValueError, "malformed"):
                    checks.check_runs("bijux-canon", MAIN)
                self.assertEqual(read.call_count, len(pages))
                self.assertIn("/check-suites?", read.call_args_list[0].args[0])
                if len(pages) == 2:
                    self.assertIn("/check-suites/11/check-runs?", read.call_args_list[1].args[0])

    def test_failed_discovery_records_all_repositories_without_any_write(self):
        self.inventory = load_inventory()
        with patch.object(checks, "gh_api_json", side_effect=subprocess.CalledProcessError(1, ["gh", "api"])):
            receipt = checks.producer_evidence(self.inventory)
        self.assertEqual(len(receipt["repositories"]), 11)
        self.assertEqual(len(receipt["errors"]), 11)
        self.assertEqual(receipt["status"], "producers-unverified")
        self.assertIs(receipt["remote_writes"], False)
