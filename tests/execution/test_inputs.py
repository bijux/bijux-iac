"""Execution identities cover the actual route inputs without interpreter products."""
import hashlib
import io
from pathlib import Path
import py_compile
import sys
import tarfile
import tempfile
import unittest

from scripts.execution import inputs
from scripts.inventory.repositories import ROOT
from scripts.validation.github.source_inputs import archive_inputs


class ExecutionInputTests(unittest.TestCase):
    def setUp(self):
        parent = ROOT / 'artifacts/tests/execution-inputs'
        parent.mkdir(parents=True, exist_ok=True)
        temporary = tempfile.TemporaryDirectory(dir=parent)
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.names = set(inputs.FILES) | {
            'makes/bijux-std.mk', '.github/standards/repo-config.manifest.json',
            '.github/bijux-std-shared.sha256', '.bijux/shared/shared-dir-sha256.txt',
            '.bijux/shared/bijux-checks/check-bijux-std.sh', 'tests/execution/test_owned.py',
            'scripts/owned.py', 'docs/unrelated.md',
        }
        for directory in inputs.DIRECTORIES:
            (self.root / directory).mkdir(parents=True, exist_ok=True)
        for name in self.names:
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('value = 1\n' if name.endswith('.py') else 'controlled input\n')

    def compile_cache(self):
        cache = self.root / 'scripts/__pycache__' / ('owned.' + sys.implementation.cache_tag + '.pyc')
        return Path(py_compile.compile(str(self.root / 'scripts/owned.py'), cfile=str(cache), doraise=True))

    def test_make_standards_and_module_mutations_each_change_identity(self):
        for name in ['makes/bijux-std.mk', '.github/standards/repo-config.manifest.json',
                     '.github/bijux-std-shared.sha256', '.bijux/shared/shared-dir-sha256.txt',
                     '.bijux/shared/bijux-checks/check-bijux-std.sh',
                     'tests/execution/test_owned.py', 'scripts/owned.py']:
            with self.subTest(name=name):
                before = inputs.local(self.root)
                path = self.root / name
                original = path.read_bytes()
                path.write_bytes(original + b'# independent change\n')
                after = inputs.local(self.root)
                self.assertIn(name, before)
                self.assertEqual({key for key in before if before[key] != after[key]}, {name})
                path.write_bytes(original)

    def test_real_python_cache_and_unrelated_docs_keep_identity(self):
        before = inputs.local(self.root)
        cache = self.compile_cache()
        self.assertTrue(cache.is_file())
        (self.root / 'docs/unrelated.md').write_text('unrelated documentation changed\n')
        (self.root / 'infra/github/repository-rulesets/.terraform').mkdir()
        (self.root / 'infra/github/repository-rulesets/.terraform/provider-cache').write_bytes(b'cache')
        self.assertEqual(inputs.local(self.root), before)
        self.assertFalse(inputs.selected(cache.relative_to(self.root).as_posix()))

    def test_unexpected_source_in_cache_directory_is_not_hidden(self):
        for name in ['scripts/__pycache__/unexpected.py', 'scripts/.terraform/owned.py',
                     'tests/.terraform/test_owned.py']:
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('unexpected = 1\n')
            before = inputs.local(self.root)
            path.write_text('unexpected = 2\n')
            self.assertNotEqual(before, inputs.local(self.root))
            self.assertIn(name, before)
        self.assertTrue(inputs.selected('scripts/sourceless.pyc'))

    def test_local_and_immutable_archive_have_identical_source_membership(self):
        cache = self.compile_cache()
        expected = {}
        archive = io.BytesIO()
        with tarfile.open(fileobj=archive, mode='w:gz') as stream:
            for path in sorted(self.root.rglob('*')):
                if not path.is_file():
                    continue
                name = path.relative_to(self.root).as_posix()
                body = path.read_bytes()
                record = tarfile.TarInfo('source/' + name)
                record.size = len(body)
                stream.addfile(record, io.BytesIO(body))
                if name not in {'docs/unrelated.md', cache.relative_to(self.root).as_posix()}:
                    expected[name] = {'sha': hashlib.sha1(b'blob ' + str(len(body)).encode() + b'\0' + body).hexdigest()}
        class Budget:
            def reserve_expansion(self, count):
                pass
        self.assertEqual(archive_inputs(Budget(), archive.getvalue(), expected), inputs.local(self.root))

    def test_aliased_selected_source_is_refused(self):
        target = self.root / 'scripts/owned.py'
        sibling = self.root / 'outside.py'
        sibling.hardlink_to(target)
        sibling.write_text('shared mutable bytes\n')
        with self.assertRaisesRegex(ValueError, 'ordinary|alias'):
            inputs.local(self.root)

    def test_alias_directory_cannot_hide_selected_source(self):
        target = self.root / 'outside'
        target.mkdir()
        (target / 'hidden.py').write_text('hidden = True\n')
        (self.root / 'scripts/alias').symlink_to(target, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, 'ordinary|alias'):
            inputs.local(self.root)
