"""Exercise the public offline interface with independently written observations."""
from __future__ import annotations

import hashlib
import copy
import json
import os
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile
import tarfile
import unittest

ROOT = Path(__file__).resolve().parents[2]


class ConsumerTests(unittest.TestCase):
    def setUp(self):
        output = ROOT / "artifacts/contracts/consumer"
        output.mkdir(parents=True, exist_ok=True)
        self.directory = tempfile.TemporaryDirectory(dir=output)
        self.addCleanup(self.directory.cleanup)
        self.work = Path(self.directory.name)
        self.profile = {
            "schema_version": 1, "name": "github-main", "max_age_seconds": 3600,
            "repository": {"id": 42, "full_name": "example/product", "default_branch": "main"},
            "settings": {"allow_squash_merge": False},
            "required_status_checks": ["tests / complete"], "required_approving_review_count": 0,
        }
        self.profile_path = self.work / "profile.json"
        self.profile_path.write_text(json.dumps(self.profile))
        self.snapshot = {
            "schema_version": 1, "repository": self.profile["repository"].copy(),
            "profile_sha256": hashlib.sha256(self.profile_path.read_bytes()).hexdigest(),
            "observed_revision": "a" * 40, "observed_at": "2026-12-27T10:00:00Z",
            "complete": True, "settings": {"allow_squash_merge": False},
            "ruleset": {
                "name": "main-branch-protection", "target": "branch", "enforcement": "active",
                "bypass_actors": [],
                "conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}},
                "rules": [
                    {"type": "deletion"}, {"type": "non_fast_forward"},
                    {"type": "pull_request", "parameters": {
                        "allowed_merge_methods": ["merge"], "required_approving_review_count": 0,
                        "dismiss_stale_reviews_on_push": True, "required_review_thread_resolution": True,
                        "require_code_owner_review": False, "require_last_push_approval": False,
                    }},
                    {"type": "required_status_checks", "parameters": {
                        "strict_required_status_checks_policy": True, "do_not_enforce_on_create": False,
                        "required_status_checks": [{"context": "tests / complete", "integration_id": 15368}],
                    }},
                ],
            },
        }
        self.snapshot_path = self.work / "snapshot.json"

    def invoke(self, *arguments, module_root=ROOT):
        env = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "HOME": str(self.work),
               "PYTHONDONTWRITEBYTECODE": "1"}
        env["PYTHONPATH"] = str(module_root)
        env["PYTHONPYCACHEPREFIX"] = str(ROOT / "artifacts/python/pycache")
        return subprocess.run([sys.executable, "-B", "-m", "scripts.consumer", *arguments],
                              cwd=self.work, env=env, text=True, capture_output=True)

    def compare(self):
        self.snapshot_path.write_text(json.dumps(self.snapshot))
        result = self.invoke("compare", "--profile", str(self.profile_path),
                             "--snapshot", str(self.snapshot_path), "--revision", "a" * 40,
                             "--at", "2026-12-27T10:15:00Z")
        return result, json.loads(result.stdout) if result.stdout else None

    def test_matched_snapshot_binds_every_input(self):
        result, report = self.compare()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(report["status"], "matched")
        self.assertEqual(report["repository"]["id"], 42)
        self.assertEqual(report["inputs"]["profile_sha256"], self.snapshot["profile_sha256"])
        self.assertEqual(report["inputs"]["snapshot_sha256"], hashlib.sha256(self.snapshot_path.read_bytes()).hexdigest())
        self.assertRegex(report["tool"]["content_sha256"], r"^[0-9a-f]{64}$")

    def test_renamed_external_repository_needs_no_operator_inventory(self):
        self.profile['repository']['full_name'] = 'independent/renamed-product'
        self.profile['repository']['id'] = 97531
        self.profile_path.write_text(json.dumps(self.profile))
        self.snapshot['repository'] = self.profile['repository'].copy()
        self.snapshot['profile_sha256'] = hashlib.sha256(self.profile_path.read_bytes()).hexdigest()
        result, report = self.compare()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(report['repository']['full_name'], 'independent/renamed-product')
        self.snapshot['repository']['full_name'] = 'independent/previous-name'
        self.assertEqual(self.compare()[0].returncode, 64)

    def test_live_and_offline_policy_comparison_share_the_exact_source(self):
        from scripts.github import audit, protection
        from scripts.consumer import policy
        self.assertIs(policy.ruleset_mismatches, protection.ruleset_mismatches)
        self.assertIs(audit.ruleset_mismatches, policy.ruleset_mismatches)
        self.assertIs(audit.compare_settings, policy.compare_settings)
        self.profile['required_approving_review_count'] = 2
        self.profile_path.write_text(json.dumps(self.profile))
        self.snapshot['profile_sha256'] = hashlib.sha256(self.profile_path.read_bytes()).hexdigest()
        for count, expected in ((0, 2), (2, 0)):
            self.snapshot['ruleset']['rules'][2]['parameters']['required_approving_review_count'] = count
            result, report = self.compare()
            live = audit.ruleset_mismatches(self.profile['repository']['full_name'],
                self.profile['required_status_checks'], self.snapshot['ruleset'], review_count=2)
            self.assertEqual(result.returncode, expected, result.stderr)
            self.assertEqual(report['differences'], live)
        for invalid in (True, -1, 7, 2.0):
            self.profile['required_approving_review_count'] = invalid
            self.profile_path.write_text(json.dumps(self.profile))
            self.assertEqual(self.invoke('validate', '--profile', str(self.profile_path)).returncode, 64)

    def test_drift_and_verified_absence_are_nonpassing(self):
        for mutate in (lambda: self.snapshot["settings"].update(allow_squash_merge=True),
                       lambda: self.snapshot.update(ruleset=None)):
            with self.subTest(mutate=mutate):
                mutate()
                result, report = self.compare()
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertEqual(report["status"], "drifted")
                self.assertTrue(report["differences"])

    def test_missing_visibility_stale_and_wrong_revision_are_unknown(self):
        for field, value in (("complete", False), ("observed_at", "2026-12-26T10:00:00Z"),
                             ("observed_revision", "b" * 40), ("settings", {})):
            with self.subTest(field=field):
                original = self.snapshot[field]
                self.snapshot[field] = value
                result, report = self.compare()
                self.assertEqual(result.returncode, 3, result.stderr)
                self.assertEqual(report["status"], "unavailable")
                self.assertTrue(report["unavailable"])
                self.snapshot[field] = original
        del self.snapshot["ruleset"]["bypass_actors"]
        result, report = self.compare()
        self.assertEqual(result.returncode, 3, result.stderr)

    def test_snapshot_cannot_change_repository_identity_or_profile(self):
        for field, value in (("repository", {**self.profile["repository"], "id": 43}),
                             ("profile_sha256", "0" * 64)):
            with self.subTest(field=field):
                original = self.snapshot[field]
                self.snapshot[field] = value
                result, _ = self.compare()
                self.assertEqual(result.returncode, 64)
                invalid = json.loads(result.stderr)
                self.assertEqual(invalid['repository'], self.profile['repository'])
                self.assertEqual(invalid['inputs']['snapshot_sha256'], hashlib.sha256(self.snapshot_path.read_bytes()).hexdigest())
                self.assertRegex(invalid['tool']['content_sha256'], r'^[a-f0-9]{64}$')
                self.snapshot[field] = original

    def test_partial_snapshot_preserves_known_settings_and_ruleset_drift(self):
        self.snapshot["settings"]["allow_squash_merge"] = True
        self.snapshot["ruleset"]["enforcement"] = "disabled"
        del self.snapshot["ruleset"]["bypass_actors"]
        result, report = self.compare()
        self.assertEqual(result.returncode, 3, result.stderr)
        self.assertTrue(any("allow_squash_merge" in item for item in report["differences"]))
        self.assertTrue(any("enforcement" in item for item in report["differences"]))
        self.assertTrue(report["unavailable"])

    def test_malformed_and_unsanitized_rulesets_are_invalid(self):
        for mutate in (lambda: self.snapshot["ruleset"].update(conditions=42),
                       lambda: self.snapshot["ruleset"].update(access_token="not-a-credential")):
            with self.subTest(mutate=mutate):
                mutate()
                result, _ = self.compare()
                self.assertEqual(result.returncode, 64)

    def test_explicit_unbound_check_producer_is_observable_drift(self):
        self.snapshot["ruleset"]["rules"][-1]["parameters"]["required_status_checks"][0]["integration_id"] = None
        result, report = self.compare()
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertTrue(any("bound" in item for item in report["differences"]))

    def test_hidden_binding_is_unknown_without_invented_drift(self):
        del self.snapshot["ruleset"]["rules"][-1]["parameters"]["required_status_checks"][0]["integration_id"]
        result, report = self.compare()
        self.assertEqual(result.returncode, 3, result.stderr)
        self.assertEqual(report["differences"], [])

    def test_partial_visibility_does_not_make_check_order_semantic(self):
        self.profile["required_status_checks"].append("policy / github")
        self.profile_path.write_text(json.dumps(self.profile))
        self.snapshot["profile_sha256"] = hashlib.sha256(self.profile_path.read_bytes()).hexdigest()
        checks = self.snapshot["ruleset"]["rules"][-1]["parameters"]["required_status_checks"]
        checks.insert(0, {"context": "policy / github", "integration_id": 15368})
        del self.snapshot["ruleset"]["bypass_actors"]
        result, report = self.compare()
        self.assertEqual(result.returncode, 3, result.stderr)
        self.assertEqual(report["differences"], [])

    def test_malformed_nested_values_never_escape_the_invalid_input_contract(self):
        pristine = copy.deepcopy(self.snapshot)
        paths = [
            ("conditions",), ("conditions", "ref_name"), ("bypass_actors",),
            ("rules",), ("rules", 2, "parameters"),
            ("rules", 2, "parameters", "allowed_merge_methods"),
            ("rules", 3, "parameters", "required_status_checks"),
        ]
        for path in paths:
            for value in (None, True, 42, "invalid", [], {}):
                with self.subTest(path=path, value=value):
                    self.snapshot = copy.deepcopy(pristine)
                    parent = self.snapshot["ruleset"]
                    for part in path[:-1]:
                        parent = parent[part]
                    parent[path[-1]] = value
                    result, _ = self.compare()
                    expected = 64
                    if value == {} and type(value) is dict and path in {
                            ('conditions',), ('conditions', 'ref_name'), ('rules', 2, 'parameters')}:
                        expected = 3
                    elif value == [] and type(value) is list:
                        expected = 0 if path == ('bypass_actors',) else 2 if path in {
                            ('rules',), ('rules', 2, 'parameters', 'allowed_merge_methods'),
                            ('rules', 3, 'parameters', 'required_status_checks')} else 64
                    self.assertEqual(result.returncode, expected, result.stderr)
                    self.assertNotIn("Traceback", result.stderr)

    def test_strict_json_refuses_duplicate_keys_nonfinite_and_oversized_input(self):
        for content in ('{"schema_version":1,"schema_version":1}', '{"schema_version":NaN}',
                        '{"schema_version":1e999}', '{"schema_version":true}', ' ' * (1024 * 1024 + 1)):
            with self.subTest(content=content[:50]):
                self.profile_path.write_text(content)
                result = self.invoke("validate", "--profile", str(self.profile_path))
                self.assertEqual(result.returncode, 64)

    def test_duplicate_contexts_unknown_fields_and_unsafe_names_are_invalid(self):
        for key, value in (("required_status_checks", ["check", "check"]),
                           ("apply", True), ("name", "../../private")):
            with self.subTest(key=key):
                profile = {**self.profile, key: value}
                self.profile_path.write_text(json.dumps(profile))
                result = self.invoke("validate", "--profile", str(self.profile_path))
                self.assertEqual(result.returncode, 64)

    def test_cli_has_no_privileged_operation_and_version_runs_from_empty_directory(self):
        result = self.invoke("version")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["version"], "0.1.0")
        for command in ("apply", "dispatch", "publish"):
            self.assertEqual(self.invoke(command).returncode, 64)

    def test_packaged_schema_and_source_manifest_are_required_and_verified(self):
        isolated = self.work / "isolated"
        (isolated / "scripts").mkdir(parents=True)
        shutil.copyfile(ROOT / "scripts/__init__.py", isolated / "scripts/__init__.py")
        shutil.copytree(ROOT / "scripts/consumer", isolated / "scripts/consumer")
        (isolated / "scripts/github").mkdir()
        for name in ("__init__.py", "protection.py"):
            shutil.copyfile(ROOT / "scripts/github" / name, isolated / "scripts/github" / name)
        original = self.invoke("version", module_root=isolated)
        self.assertEqual(original.returncode, 0, original.stderr)
        resource = isolated / "scripts/consumer/resources/profile.schema.json"
        resource.write_text('{"invalid":"resource substitution"}')
        changed = self.invoke("version", module_root=isolated)
        self.assertEqual(changed.returncode, 64)
        resource.unlink()
        missing = self.invoke("version", module_root=isolated)
        self.assertEqual(missing.returncode, 64)

    def test_image_archive_excludes_inventory_and_refuses_unmanifested_package_content(self):
        isolated = self.work / "archive-source"
        (isolated / "scripts").mkdir(parents=True)
        shutil.copyfile(ROOT / "scripts/__init__.py", isolated / "scripts/__init__.py")
        for name in ("consumer", "images", "standards"):
            shutil.copytree(ROOT / "scripts" / name, isolated / "scripts" / name)
        (isolated / "scripts/github").mkdir()
        for name in ("__init__.py", "protection.py"):
            shutil.copyfile(ROOT / "scripts/github" / name, isolated / "scripts/github" / name)
        shutil.copytree(ROOT / "images", isolated / "images")
        lock_path = isolated / "images/consumer/runtime.lock.json"
        lock = json.loads(lock_path.read_text())
        for platform, row in lock["platforms"].items():
            cache = isolated / "artifacts/consumer-image/apks" / platform
            cache.mkdir(parents=True, exist_ok=True)
            for package in row["packages"]:
                body = package["filename"].encode()
                package["size"] = len(body)
                package["sha256"] = hashlib.sha256(body).hexdigest()
                (cache / package["filename"]).write_bytes(body)
        lock_path.write_text(json.dumps(lock, indent=2) + "\n")
        shutil.copyfile(ROOT / "LICENSE", isolated / "LICENSE")
        (isolated / "inventory").mkdir()
        (isolated / "inventory/private.json").write_text('{"restricted":"excluded fixture"}')
        (isolated / ".gitattributes").write_text('scripts/consumer/*.py export-ignore\n')
        from scripts.standards.source import git as source_git
        def git(*args):
            return source_git(isolated, "-c", "user.name=Bijux", "-c", "user.email=fixture@example.invalid", *args)
        git("init", "--initial-branch=main")
        git("add", "scripts", "images", "inventory", ".gitattributes", "LICENSE")
        git("commit", "-m", "test: record image archive fixture")
        output = isolated / "artifacts/context.tar"
        environment = {**os.environ, "PYTHONPATH": str(isolated), "PYTHONPYCACHEPREFIX": str(ROOT / "artifacts/python/pycache")}
        def archive():
            return subprocess.run([sys.executable, "-B", "-m", "scripts.images.consumer_manifest", "--archive", str(output)],
                                  cwd=isolated, env=environment, text=True, capture_output=True)
        result = archive()
        self.assertEqual(result.returncode, 0, result.stderr)
        with tarfile.open(output) as bundle:
            names = {item.name for item in bundle.getmembers() if item.isfile()}
            dockerfile = bundle.extractfile('Dockerfile').read().decode()
        self.assertIn('org.opencontainers.image.revision="' + git('rev-parse', 'HEAD') + '"', dockerfile)
        self.assertIn('io.bijux.interface="1"', dockerfile)
        self.assertNotIn("inventory/private.json", names)
        self.assertIn("scripts/consumer/resources/manifest.json", names)
        self.assertIn("Dockerfile", names)
        manifest = json.loads((isolated / "scripts/consumer/resources/manifest.json").read_text())
        self.assertEqual(names, {"scripts/" + name for name in manifest["files"]}
                         | {"scripts/consumer/resources/manifest.json", "scripts/__init__.py", "Dockerfile",
                            "runtime.lock.json", "verify_runtime.py", "LICENSE"}
                         | {"apks/" + platform + "/" + package["filename"]
                            for platform, row in lock["platforms"].items() for package in row["packages"]})
        output.unlink()
        cached = isolated / 'artifacts/consumer-image/apks/amd64' / lock['platforms']['amd64']['packages'][0]['filename']
        cached.write_bytes(b'poisoned')
        refused_cache = archive()
        self.assertNotEqual(refused_cache.returncode, 0)
        self.assertFalse(output.exists())
        cached.write_bytes(cached.name.encode())
        (isolated / "scripts/consumer/private.json").write_text('{"restricted":"excluded fixture"}')
        git("add", "scripts/consumer/private.json")
        git("commit", "-m", "test: add unmanifested package fixture")
        refused = archive()
        self.assertNotEqual(refused.returncode, 0)
        self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
