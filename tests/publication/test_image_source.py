"""Accepted source and managed bytes are verified before owning API execution."""
import hashlib
from pathlib import Path
import shutil
import sys
import tempfile
from types import ModuleType
import unittest
from unittest.mock import patch

from scripts.inventory.repositories import ROOT
from scripts.standards import images
from scripts.standards import ci
from scripts.standards.source import git

LOADER = '''from pathlib import Path
from types import SimpleNamespace
import hashlib
CONSUMER_MODULES = ('__init__.py',)
API_MODULES = ('__init__.py', 'contracts.py')
RESOURCE_FILES = ('trust/root.jsonl',)
EXTERNAL_FILES = ('bijux-gh/scripts/archive_release/tool.py', 'bijux-gh/scripts/archive_release/oras.lock.json')
def load_api(shared_root, *, expected_source_files):
    files = ['bijux-checks/consumer/' + name for name in CONSUMER_MODULES]
    files += ['bijux-gh/scripts/foundation_image/' + name for name in (*API_MODULES, 'source.py', *RESOURCE_FILES)]
    files += list(EXTERNAL_FILES)
    captured = {name: (Path(shared_root) / name).read_bytes() for name in files}
    observed = {name: hashlib.sha256(body).hexdigest() for name, body in captured.items()}
    if observed != expected_source_files:
        raise ValueError('captured owner source differs before execution')
    namespace = {}
    exec(captured['bijux-gh/scripts/foundation_image/contracts.py'], namespace)
    return SimpleNamespace(api_schema_version=1, source_files=observed,
                           contracts=SimpleNamespace(value=namespace['VALUE']))
'''


class ImageSourceTests(unittest.TestCase):
    def setUp(self):
        folder = ROOT / 'artifacts/tests/image-source';folder.mkdir(parents=True, exist_ok=True)
        temporary = tempfile.TemporaryDirectory(dir=folder);self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name);self.standard = self.base / 'standard';self.root = self.base / 'consumer'
        for root in (self.standard, self.root):
            root.mkdir(); git(root, 'init', '--quiet');(root / '.gitignore').write_text('artifacts/\n')
        for relative, body in {
            'bijux-checks/consumer/__init__.py': '',
            'bijux-gh/scripts/foundation_image/__init__.py': '',
            'bijux-gh/scripts/foundation_image/contracts.py': 'VALUE = "verified"\n',
            'bijux-gh/scripts/foundation_image/trust/root.jsonl': '{"kind":"represented public root"}\n',
            'bijux-gh/scripts/archive_release/tool.py': '# represented approved registry tool\n',
            'bijux-gh/scripts/archive_release/oras.lock.json': '{"kind":"represented approved registry lock"}\n',
            images.LOADER: LOADER,
        }.items():
            path = self.standard / 'shared' / relative;path.parent.mkdir(parents=True, exist_ok=True);path.write_text(body)
        hashes = {name: images.directory_digest(self.standard / name)
                  for name in ('shared/bijux-checks', 'shared/bijux-gh')}
        manifest = ''.join(digest + ' ' + name + '\n' for name, digest in hashes.items())
        (self.standard / 'shared/shared-dir-sha256.txt').write_text(manifest)
        self.commit(self.standard)
        self.revision = git(self.standard, 'rev-parse', 'HEAD')
        shutil.copytree(self.standard / 'shared', self.root / '.bijux/shared')
        pin = self.root / '.github/standards/bijux-std.sha';pin.parent.mkdir(parents=True);pin.write_text(self.revision + '\n')
        digest = hashlib.sha256(pin.read_bytes()).hexdigest()
        (self.root / '.github/bijux-std-shared.sha256').write_text(digest + '  .github/standards/bijux-std.sha\n')
        self.commit(self.root)

    def commit(self, root):
        git(root, 'add', '--', '.')
        git(root, '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
            'commit', '--quiet', '-m', 'record owned source fixture')

    def load(self):
        with patch.object(images, 'acquire_std_source', return_value=self.standard) as acquire:
            result = images.load_api(self.root)
        acquire.assert_called_once_with(self.root, self.revision)
        return result

    def test_verified_git_and_managed_checksums_load_only_the_owning_api(self):
        sentinel = ModuleType('consumer');before = list(sys.path)
        with patch.dict(sys.modules, {'consumer': sentinel}):
            checkout, api = self.load()
            self.assertIs(sys.modules['consumer'], sentinel)
        self.assertEqual(checkout, self.standard)
        self.assertEqual(api.contracts.value, 'verified')
        self.assertIn('bijux-gh/scripts/foundation_image/trust/root.jsonl', api.source_files)
        self.assertIn('bijux-gh/scripts/archive_release/tool.py', api.source_files)
        self.assertIn('bijux-gh/scripts/archive_release/oras.lock.json', api.source_files)
        self.assertEqual(sys.path, before)

    def test_supplied_official_checkout_is_reused_without_another_clone(self):
        git(self.standard, 'remote', 'add', 'origin', 'https://github.com/bijux/bijux-std.git')
        with patch.object(images, 'acquire_std_source', side_effect=AssertionError('unexpected clone')):
            checkout, api = images.load_api(self.root, checkout=self.standard)
        self.assertEqual(checkout, self.standard)
        self.assertEqual(api.contracts.value, 'verified')
        git(self.standard, 'remote', 'set-url', 'origin', 'https://github.com/unrelated/source.git')
        with self.assertRaisesRegex(ValueError, 'official accepted origin'):
            images.load_api(self.root, checkout=self.standard)

    def test_ci_bridge_reuses_the_same_explicit_pinned_official_checkout(self):
        for relative, body in {
            'bijux-ci/bijux_ci/__init__.py': '', 'bijux-ci/bijux_ci/provenance/__init__.py': '',
            'bijux-ci/bijux_ci/provenance/attestation.py': 'VALUE = "accepted"\n',
            'bijux-ci/bijux_ci/reporting/__init__.py': '',
            'bijux-ci/bijux_ci/reporting/family.py': '', 'bijux-ci/bijux_ci/reporting/artifacts.py': '',
            'bijux-gh/ci/native.py': '',
        }.items():
            path = self.standard / 'shared' / relative
            path.parent.mkdir(parents=True, exist_ok=True); path.write_text(body)
        self.commit(self.standard); revision = git(self.standard, 'rev-parse', 'HEAD')
        (self.root / '.github/standards/bijux-std.sha').write_text(revision + '\n'); self.commit(self.root)
        git(self.standard, 'remote', 'add', 'origin', 'https://github.com/bijux/bijux-std.git')
        with patch.object(ci, 'acquire_std_source', side_effect=AssertionError('unexpected clone')):
            checkout, attestation, *_ = ci.load_ci(self.root, checkout=self.standard)
        self.assertEqual(checkout, self.standard)
        self.assertEqual(attestation.VALUE, 'accepted')
        git(self.standard, 'remote', 'set-url', 'origin', 'https://github.com/foreign/source.git')
        with self.assertRaisesRegex(ValueError, 'official accepted origin'):
            ci.load_ci(self.root, checkout=self.standard)

    def test_assume_unchanged_cannot_hide_changed_source_before_execution(self):
        path = self.standard / 'shared/bijux-gh/scripts/foundation_image/contracts.py'
        git(self.standard, 'update-index', '--assume-unchanged', '--', str(path.relative_to(self.standard)))
        path.write_text('raise RuntimeError("unverified source executed")\n')
        self.assertEqual(git(self.standard, 'status', '--porcelain'), '')
        with self.assertRaisesRegex(ValueError, 'Git identity'): self.load()

    def test_managed_package_or_workflow_checksum_drift_cannot_run_an_api(self):
        for relative in ('.bijux/shared/bijux-gh/scripts/foundation_image/contracts.py',
                         '.github/bijux-std-shared.sha256'):
            path = self.root / relative;before = path.read_bytes()
            path.write_bytes(b'changed\n');self.commit(self.root)
            with self.subTest(relative=relative), self.assertRaises(ValueError): self.load()
            path.write_bytes(before);self.commit(self.root)

    def test_changed_after_independent_check_refuses_before_dependency_execution(self):
        original = images.verify_managed
        def changed(*args):
            original(*args)
            (self.standard / 'shared/bijux-gh/scripts/foundation_image/contracts.py').write_text(
                'raise RuntimeError("unverified source executed")\n')
        with patch.object(images, 'verify_managed', side_effect=changed), \
                self.assertRaisesRegex(ValueError, 'before execution'):
            self.load()

    def test_source_hardlinks_and_aliases_refuse_before_loading(self):
        path = self.standard / 'shared/bijux-gh/scripts/foundation_image/contracts.py'
        alias = self.base / 'linked.py';alias.hardlink_to(path)
        with self.assertRaisesRegex(ValueError, 'unaliased'): self.load()

    def test_untracked_root_edits_cannot_supply_an_accepted_pin(self):
        (self.root / 'authored.txt').write_text('preserved local work\n')
        with self.assertRaisesRegex(ValueError, 'modified or untracked'): self.load()

    def test_checksum_parser_refuses_omissions_duplicates_and_path_aliases(self):
        for body in (b'', b'bad row\n', ('0' * 64 + ' ../outside\n').encode(),
                     ('0' * 64 + ' /outside\n').encode(),
                     (('0' * 64 + ' .github/file\n') * 2).encode()):
            with self.subTest(body=body), self.assertRaises(ValueError): images.checksum_rows(body)


if __name__ == '__main__':
    unittest.main()
