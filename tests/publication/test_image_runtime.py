"""Qualify the narrow parser installation with harmless local supply bytes."""
from contextlib import ExitStack, redirect_stdout
import hashlib
import importlib
import io
import json
from pathlib import Path
import tarfile
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from scripts.publication.images import runtime
from tests.validation.fixtures import modules

ROOT = Path(__file__).resolve().parents[2]


class FoundationProofRuntimeTests(unittest.TestCase):
    def setUp(self):
        folder = ROOT / 'artifacts/tests/image-parser'; folder.mkdir(parents=True, exist_ok=True)
        temporary = tempfile.TemporaryDirectory(dir=folder); self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name); self.archive = self.root / 'ruby.tar'
        self.body = b'#!/bin/sh\nprintf "ruby 3.3.12 controlled runtime\\n"\n'
        with tarfile.open(self.archive, 'w') as archive:
            directory = tarfile.TarInfo('bin'); directory.type = tarfile.DIRTYPE; archive.addfile(directory)
            info = tarfile.TarInfo('bin/ruby'); info.size = len(self.body); info.mode = 0o755
            archive.addfile(info, io.BytesIO(self.body))
        bootstrap = importlib.import_module(modules()[1].__package__.removesuffix('.provenance') + '.runtime.bootstrap')
        expected = self.root / 'expected'; expected.mkdir()
        with tarfile.open(self.archive) as archive: archive.extractall(expected, filter='data')
        self.row = {'file': 'ruby.tar', 'sha256': hashlib.sha256(self.archive.read_bytes()).hexdigest(),
            'executable': 'bin/ruby', 'executable_sha256': hashlib.sha256(self.body).hexdigest(),
            'tree_sha256': bootstrap.tool_tree_digest(expected)}
        self.bootstrap = SimpleNamespace(read_lock=lambda: {'tools': {'ruby': self.row}},
            member=self.member, tool_tree_digest=bootstrap.tool_tree_digest,
            tool_environment=lambda *args: {'RUBYOPT': '--disable-gems'})
        self.owner = ('checkout', SimpleNamespace(__package__='controlled.provenance'))

    def member(self, row, *args, **kwargs):
        if hashlib.sha256(self.archive.read_bytes()).hexdigest() != row['sha256']:
            raise ValueError('controlled immutable supply refusal')
        return self.archive

    def invoke(self):
        with ExitStack() as stack:
            stack.enter_context(patch.object(runtime.platform, 'system', return_value='Linux'))
            stack.enter_context(patch.object(runtime.platform, 'machine', return_value='x86_64'))
            stack.enter_context(patch.object(runtime.importlib, 'import_module', return_value=self.bootstrap))
            stack.enter_context(patch.object(runtime.runtime, 'release', return_value={}))
            stack.enter_context(patch.object(runtime.runtime, 'target_platform', return_value='linux_amd64'))
            stack.enter_context(patch.object(runtime.runtime, 'install', return_value=self.root / 'qualified-gh'))
            return runtime.prepare(self.root, modules=self.owner, offline=True)

    def test_actual_local_archive_version_and_complete_tree_can_be_reused(self):
        first = self.invoke(); second = self.invoke()
        self.assertEqual(first, second)
        self.assertEqual(first['ruby'].read_bytes(), self.body)
        self.assertTrue((first['ruby'].parents[2] / 'parser-installation.json').is_file())

    def test_changed_cached_distribution_or_locked_supply_refuses_before_execution(self):
        result = self.invoke()
        result['ruby'].write_bytes(b'#!/bin/sh\nexit 0\n')
        with patch.object(runtime.subprocess, 'run', side_effect=AssertionError('unverified process')):
            with self.assertRaisesRegex(ValueError, 'library tree differs'): self.invoke()
        self.archive.write_bytes(b'poisoned cache')
        with patch.object(runtime.subprocess, 'run', side_effect=AssertionError('unverified process')):
            with self.assertRaisesRegex(ValueError, 'immutable supply refusal'): self.invoke()

    def test_unexpected_extra_library_member_does_not_borrow_executable_hash(self):
        result = self.invoke()
        (result['ruby'].parents[1] / 'unchecked.so').write_bytes(b'unreviewed loader')
        with self.assertRaisesRegex(ValueError, 'library tree differs'): self.invoke()

    def test_verifier_only_cli_has_one_exact_json_report_and_no_std_or_parser_bootstrap(self):
        executable = self.root / 'artifacts/publication/runtime/linux_amd64/gh'
        executable.parent.mkdir(parents=True); executable.write_bytes(b'controlled pinned gh')
        digest = hashlib.sha256(executable.read_bytes()).hexdigest()
        lock = {'platforms': {'linux_amd64': {'executable_sha256': digest}}}
        output = io.StringIO()
        with patch.object(runtime, 'ROOT', self.root), patch.object(runtime.runtime, 'release', return_value=lock), \
             patch.object(runtime.runtime, 'target_platform', return_value='linux_amd64'), \
             patch.object(runtime.runtime, 'install', return_value=executable) as install, \
             patch.object(runtime, 'prepare', side_effect=AssertionError('portable parser is not needed')), \
             patch.object(runtime.ci, 'load_ci', side_effect=AssertionError('Std checkout is not needed')), redirect_stdout(output):
            runtime.main(['--verifier-only', '--offline'])
        self.assertEqual(json.loads(output.getvalue()), {'schema_version': 1, 'status': 'verified',
            'version': '2.107.0', 'executable': str(executable), 'executable_sha256': digest, 'writer_grants': False})
        self.assertEqual(len(output.getvalue().splitlines()), 1)
        install.assert_called_once_with(self.root, lock, 'linux_amd64', offline=True)

    def test_verifier_only_refuses_a_changed_installed_binary_before_reporting_success(self):
        executable = self.root / 'gh'; executable.write_bytes(b'changed')
        with patch.object(runtime.runtime, 'release', return_value={'platforms': {
                'linux_amd64': {'executable_sha256': 'f' * 64}}}), \
             patch.object(runtime.runtime, 'target_platform', return_value='linux_amd64'), \
             patch.object(runtime.runtime, 'install', return_value=executable), self.assertRaises(ValueError):
            runtime.verifier(self.root)
