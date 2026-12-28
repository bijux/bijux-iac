"""Historical intent structure and complete controller drain remain independent."""
import copy
import hashlib
import importlib
import importlib.util
import sys
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from scripts.publication import history as adapters, requests
from tests.publication import test_history as history_fixtures
from tests.publication.fixtures import ROOT, zip_files
from scripts.publication.controller import Request

RECORD = Path(__file__).with_name("records") / "historical-preflight.json"


def sealed(intent):
    body = json.dumps(intent, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    return dict(schema_version=1, intent=intent, sha256=hashlib.sha256(body).hexdigest())


def malformed_intents(original):
    yield {}
    yield {"operation": "preflight"}
    for key in original:
        value = copy.deepcopy(original); del value[key]; yield value
    for key, value in (("unexpected", "ignored"), ("operation", "apply"),
                       ("source_repository", True), ("source_commit", "a" * 39),
                       ("source_commit", "A" * 40), ("workflow", []),
                       ("release_tag", None), ("candidate_run", 1)):
        yield {**copy.deepcopy(original), key: value}
    for destination in ({}, {"repository": "bijux.github.io"},
                        {**original["destination"], "unexpected": "ignored"},
                        {**original["destination"], "repository": False},
                        {**original["destination"], "commit": "bad"},
                        {**original["destination"], "path": 0}):
        yield {**copy.deepcopy(original), "destination": destination}


class HistoricalIntentTests(unittest.TestCase):
    def setUp(self):
        self.identity = json.loads(RECORD.read_text())

    def history(self, identity=None, *, count=1):
        return dict(complete=True, executions=[dict(execution="gitlab:1:" + str(index + 1), receipt=dict(
            operation_identity=copy.deepcopy(identity or self.identity), status="blocked",
            failed_stage="publisher-admission", remote_write_attempted=False, remote_writes=False))
            for index in range(count)])

    def test_correctly_digested_malformed_intents_refuse_before_replay_or_drain(self):
        for intent in malformed_intents(self.identity["intent"]):
            invalid = sealed(intent)
            with self.subTest(intent=intent):
                with self.assertRaises(ValueError): requests.require_identity(invalid)
                with self.assertRaises(ValueError): requests.reconcile(invalid, self.history())
                with self.assertRaises(ValueError): requests.require_drained(self.history(invalid))

    def test_genuine_historical_intent_and_constructor_bytes_stay_unchanged(self):
        fields = self.identity["intent"]
        request = Request(fields["operation"], fields["source_repository"], fields["workflow"],
                          fields["source_commit"], fields["release_tag"], fields["candidate_run"])
        self.assertEqual(requests.operation_identity(request, fields["destination"]), self.identity)
        requests.require_identity(self.identity)
        self.assertEqual(requests.reconcile(self.identity, self.history()),
                         dict(status="not-dispatched", dispatch_allowed=True))
        requests.require_drained(self.history())
        for operation in ("verify-credential", "preflight", "dispatch"):
            request = Request(operation, "bijux-iac-qualification", "inert-receiver", "c" * 40)
            identity = requests.operation_identity(request, dict(repository="bijux-std-qualification", commit="d" * 40, path=None))
            requests.require_identity(identity)

    def test_drain_validates_each_physical_record_once_at_both_admitted_sizes(self):
        for count in (20, 1000):
            history = self.history(count=count)
            original = requests.require_identity; calls = 0
            def counted(value):
                nonlocal calls
                calls += 1
                return original(value)
            with self.subTest(count=count), patch.object(requests, "require_identity", new=counted):
                requests.require_drained(history)
                self.assertEqual(calls, count)

    def test_distinct_groups_preserve_conflict_uncertainty_and_physical_ownership_refusals(self):
        history = self.history(count=2)
        other = copy.deepcopy(self.identity["intent"]); other["source_commit"] = "e" * 40
        history["executions"][1]["receipt"]["operation_identity"] = sealed(other)
        requests.require_drained(history)
        history["executions"][1]["receipt"].update(remote_write_attempted=True, remote_writes=None)
        with self.assertRaisesRegex(ValueError, "uncertain"): requests.require_drained(history)
        history = self.history(count=2)
        for index, row in enumerate(history["executions"]):
            row["receipt"].update(status="dispatched", remote_write_attempted=True, remote_writes=True,
                                  dispatch=dict(workflow_run_id=index + 10))
        with self.assertRaisesRegex(ValueError, "Multiple"): requests.require_drained(history)
        history = self.history(count=2); history["executions"][1]["execution"] = history["executions"][0]["execution"]
        with self.assertRaises(ValueError): requests.require_drained(history)


class HistoricalAdapterIntentTests(unittest.TestCase):
    def setUp(self):
        self.base = history_fixtures.ControllerHistoryTests()
        self.base.setUp()
        self.addCleanup(self.base.doCleanups)
        self.identity = json.loads(RECORD.read_text())
        package = ROOT / ".bijux/shared/bijux-ci/bijux_ci"
        namespace = "bijux_history_fixture_" + hashlib.sha256(str(package).encode()).hexdigest()[:12]
        if namespace not in sys.modules:
            spec = importlib.util.spec_from_file_location(namespace, package / "__init__.py",
                                                        submodule_search_locations=[str(package)])
            module = importlib.util.module_from_spec(spec); sys.modules[namespace] = module
            spec.loader.exec_module(module)
        self.artifacts = importlib.import_module(namespace + ".reporting.artifacts")

    def observe(self, provider, identity, *, legacy=False):
        fields = identity["intent"]
        data = (dict(operation=fields["operation"], requested_repository=fields["source_repository"],
                     requested_commit=fields["source_commit"], workflow=fields["workflow"],
                     release_tag=fields["release_tag"], destination=fields["destination"])
                if legacy else dict(operation_identity=identity))
        receipt = dict(status="blocked", failed_stage="publisher-admission", remote_writes=False,
                       remote_write_attempted=False, **data)
        if provider == "gitlab":
            receipt["controller"] = dict(commit_sha=self.base.fixture.sha, pipeline_id=301, job_id=901)
            self.base.receipt = receipt
            return self.base.observe()
        commit = self.base.fixture.sha
        receipt["controller"] = dict(provider="github", commit_sha=commit, run_id=40, attempt=1, job_id=52)
        class API:
            def pages(self, path, collection):
                if collection == "workflow_runs":
                    return {collection: [dict(id=40, run_attempt=1, head_sha=commit,
                        event="workflow_dispatch", head_branch="main")]}
                if collection == "jobs":
                    return {collection: [dict(id=52, name="publication / control", run_id=40,
                        run_attempt=1, head_sha=commit, started_at="2026-01-01T00:00:00Z", status="completed")]}
                if collection == "artifacts":
                    return {collection: [dict(id=9, name="publication-control-40-1")]}
                raise AssertionError(path)
            def request(self, path):
                return dict(id=40, run_attempt=1, head_sha=commit)
            def artifact(self, identity, **arguments):
                return {}, zip_files({"github-40-1.json": receipt})
            def reserve_expansion(self, size):
                pass
        # Only the policy selector is controlled. Both maintained archive readers
        # still enforce the physical frame and decode real bounded ZIP bytes.
        with patch("scripts.publication.authority.require_controller",
                   return_value=dict(github_policy=dict(workflow_id=7))):
            return adapters.github_history(self.base.fixture.root, self.base.controller,
                                           api=API(), artifacts=self.artifacts)

    def test_literal_canonical_and_legacy_records_reconcile_unchanged_in_both_adapters(self):
        for provider in ("gitlab", "github"):
            for legacy in (False, True):
                with self.subTest(provider=provider, legacy=legacy):
                    observed = self.observe(provider, copy.deepcopy(self.identity), legacy=legacy)
                    self.assertEqual(len(observed["executions"]), 1)
                    self.assertEqual(observed["executions"][0]["receipt"]["operation_identity"], self.identity)
                    self.assertEqual(requests.reconcile(self.identity, observed),
                                     dict(status="not-dispatched", dispatch_allowed=True))
                    requests.require_drained(observed)

    def test_each_adapter_refuses_correctly_digested_malformed_canonical_records(self):
        for provider in ("gitlab", "github"):
            for intent in malformed_intents(self.identity["intent"]):
                with self.subTest(provider=provider, intent=intent), self.assertRaises(ValueError):
                    self.observe(provider, sealed(intent))
