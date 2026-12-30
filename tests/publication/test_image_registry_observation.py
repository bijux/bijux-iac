"""A mapping repair reads only its recorded original image, without a writer."""
import copy
import hashlib
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from scripts.inventory.repositories import ROOT
from scripts.publication.images import registry


def accepted_fixture():
    shared = ROOT / '.bijux/shared'
    loader = shared / 'bijux-gh/scripts/foundation_image/source.py'
    namespace = {'__file__': str(loader), '__name__': 'image_registry_test_source'}
    exec(compile(loader.read_bytes(), str(loader), 'exec'), namespace)
    names = (['bijux-checks/consumer/' + name for name in namespace['CONSUMER_MODULES']]
             + ['bijux-gh/scripts/foundation_image/' + name
                for name in (*namespace['API_MODULES'], 'source.py', *namespace['RESOURCE_FILES'])]
             + list(namespace['EXTERNAL_FILES']))
    files = {name: hashlib.sha256((shared / name).read_bytes()).hexdigest() for name in names}
    return namespace['load_api'](shared, expected_source_files=files)


class RegistryObservationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.api = accepted_fixture()
        known = cls.api.mapping_recovery
        raw = {'operation': 'repair-mapping', 'accepted_commit': known.IMAGE_SOURCE,
               'release_tag': 'v0.1.0', 'candidate_run': '52480822619', 'candidate_attempt': '1',
               'image_digest': known.IMAGE_DIGEST,
               'platform_manifests_json': json.dumps(known.PLATFORM_MANIFESTS, sort_keys=True),
               'candidate_evidence_sha256': known.CANDIDATE_SHA256}
        cls.subject = cls.api.contracts.inputs(raw, 'bijux/bijux-std', signer_revision='f' * 40)

    def test_recorded_repair_uses_original_promotion_only_for_the_reader(self):
        subject = copy.deepcopy(self.subject)
        read_only = SimpleNamespace(read=Mock(), public_pull=Mock())
        bridge = SimpleNamespace(install_tool=Mock(return_value='/represented/oras'), open=Mock(return_value=read_only))
        capability = SimpleNamespace(contracts=self.api.contracts, mapping_recovery=self.api.mapping_recovery,
                                     registry_reader=bridge)
        broker = SimpleNamespace(execute=SimpleNamespace(seconds=300, started=0, clock=lambda: 0))
        result = registry.open_reader(capability, subject, broker=broker,
                                      output=ROOT / 'artifacts/tests/registry-observation', token=None, actor=None)
        expected = self.api.mapping_recovery.recorded(subject)['original_request']
        self.assertEqual(bridge.open.call_args.args[0], expected)
        self.assertEqual(expected['operation'], 'promote')
        self.assertNotIn('signer_revision', expected)
        self.assertEqual(subject, self.subject)
        self.assertIs(result, read_only)
        self.assertEqual(set(vars(result)), {'read', 'public_pull'})
        self.api.contracts.request_identity(expected)

    def test_unknown_or_changed_repair_refuses_before_tool_installation(self):
        for key, value in [('image_digest', 'sha256:' + 'a' * 64), ('source_revision', 'a' * 40),
                           ('signer_revision', 'main'), ('unexpected', True)]:
            changed = {**self.subject, key: value}
            bridge = SimpleNamespace(install_tool=Mock(), open=Mock())
            capability = SimpleNamespace(contracts=self.api.contracts, mapping_recovery=self.api.mapping_recovery,
                                         registry_reader=bridge)
            broker = SimpleNamespace(execute=SimpleNamespace(seconds=300, started=0, clock=lambda: 0))
            with self.subTest(key=key), self.assertRaises(ValueError):
                registry.open_reader(capability, changed, broker=broker,
                                     output=ROOT / 'artifacts/tests/registry-observation', token=None, actor=None)
            bridge.install_tool.assert_not_called()
            bridge.open.assert_not_called()

    def test_recorded_repair_opens_the_actual_source_owned_read_only_registry(self):
        folder = ROOT / 'artifacts/tests/registry-observation'
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=folder) as directory:
            bridge = SimpleNamespace(install_tool=Mock(return_value='/represented/oras'),
                                     open=self.api.registry_reader.open)
            capability = SimpleNamespace(contracts=self.api.contracts, mapping_recovery=self.api.mapping_recovery,
                                         registry_reader=bridge)
            broker = SimpleNamespace(execute=SimpleNamespace(seconds=300, started=0, clock=lambda: 0))
            result = registry.open_reader(capability, copy.deepcopy(self.subject), broker=broker,
                                          output=Path(directory), token=None, actor=None)
            self.assertEqual(set(vars(result)), {'read', 'public_pull'})
            self.assertEqual(json.loads((Path(directory) / 'registry-anonymous/registry-config.json').read_bytes()),
                             {'auths': {}})

    def test_existing_promotion_subject_is_not_rewritten(self):
        original = self.api.mapping_recovery.recorded(self.subject)['original_request']
        self.assertIs(registry.observation_subject(self.api, original), original)
