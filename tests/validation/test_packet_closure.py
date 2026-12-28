"""Real extracted producer packets import their complete source selector closure."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from scripts.inventory.repositories import ROOT
from scripts.validation.github import origin
from scripts.validation.github.common import workflow as common
from scripts.validation.github.review import workflow as review
from tests.validation.fixtures import modules


class ProducerPacketClosureTests(unittest.TestCase):
    def test_all_three_extracted_collectors_have_same_complete_input_selector(self):
        accepted = modules()
        expected = {'makes/bijux-std.mk': True, '.github/standards/repo-config.manifest.json': True,
                    '.bijux/shared/bijux-checks/check-bijux-std.sh': True,
                    'scripts/.terraform/owned.py': True, 'tests/.terraform/test_owned.py': True,
                    'scripts/__pycache__/unexpected.py': True, 'scripts/__pycache__/owned.cpython-314.pyc': False,
                    'infra/github/repository-rulesets/.terraform/provider-cache': False, 'docs/unrelated.md': False}
        parent = ROOT / 'artifacts/tests/producer-packet-closure'
        parent.mkdir(parents=True, exist_ok=True)
        for name, producer, module in [('infrastructure', origin, 'scripts.validation.github.collector'),
                                       ('common', common, 'scripts.validation.github.common.collector'),
                                       ('review', review, 'scripts.validation.github.review.collector')]:
            with self.subTest(role=name), tempfile.TemporaryDirectory(dir=parent) as directory:
                with patch('scripts.standards.ci.load_ci', return_value=accepted), \
                        patch('scripts.validation.github.configuration.load_ci', return_value=accepted):
                    packet = producer.packet(root=ROOT)
                    workflow = json.loads(producer.render(packet)) if name == 'infrastructure' else producer.render_origin(packet)
                value = json.loads(packet)
                verified = False
                verifiers = {'Verify reviewed compressed and individual source identities',
                             'Verify complete producer source transport before execution'}
                for step in workflow['jobs']['origin']['steps']:
                    if not step['name'].startswith('Retain reviewed') and step['name'] not in verifiers:
                        break
                    result = subprocess.run(['/bin/bash', '-e', '-o', 'pipefail', '-c', step['run']],
                                            cwd=directory, capture_output=True)
                    self.assertEqual(result.returncode, 0, result.stderr.decode())
                    verified |= step['name'] in verifiers
                self.assertTrue(verified)
                owner = origin.OWNER if name == 'infrastructure' else 'artifacts/native-producers/' + name + '/origin'
                source = Path(directory) / owner / 'source'
                for path, digest in value['sha256'].items():
                    self.assertEqual(hashlib.sha256((source / path).read_bytes()).hexdigest(), digest)
                code = ('import importlib,json,sys;sys.path.insert(0,sys.argv[1]);'
                        'importlib.import_module(sys.argv[2]);'
                        'from scripts.execution.inputs import selected;'
                        'print(json.dumps({name:selected(name) for name in json.loads(sys.argv[3])}))')
                result = subprocess.run([sys.executable, '-I', '-B', '-c', code, str(source), module,
                                         json.dumps(list(expected))], cwd=directory, capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout), expected)
                self.assertEqual((source / 'scripts/io/source.py').read_bytes(), (ROOT / 'scripts/io/source.py').read_bytes())
