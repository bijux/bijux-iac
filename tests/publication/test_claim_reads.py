"""Claim readers reuse pinned source and never acquire a provider writer."""
import copy
import hashlib
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from scripts.execution import inputs
from scripts.publication.github import claim_reads
from scripts.standards.source import git


class ClaimReadTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(dir=Path('artifacts')); self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).absolute(); self.root = self.base / 'source'; self.root.mkdir()
        git(self.root, 'init', '--quiet')
        for name in inputs.FILES:
            path = self.root / name; path.parent.mkdir(parents=True, exist_ok=True); path.write_text('owned fixture\n')
        for name in inputs.DIRECTORIES: (self.root / name).mkdir(parents=True, exist_ok=True)
        (self.root / '.gitignore').write_text('artifacts/\nignored/\n')
        (self.root / 'scripts/entry.py').write_text('print("owned")\n')
        self.commit()
        self.revision = git(self.root, 'rev-parse', 'HEAD')

    def commit(self):
        git(self.root, 'add', '--', '.')
        git(self.root, '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
            'commit', '--quiet', '-m', 'record owned fixture source')

    def test_actual_input_bytes_match_git_and_exclude_only_owned_run_products(self):
        observed = claim_reads.accepted_inputs(self.root, self.revision)
        self.assertEqual(observed, inputs.local(self.root))
        self.assertIn('scripts/entry.py', observed)
        self.assertEqual(observed['scripts/entry.py'], hashlib.sha256(b'print("owned")\n').hexdigest())

    def test_assume_unchanged_or_execute_intent_change_cannot_hide_source_drift(self):
        path = self.root / 'scripts/entry.py'
        git(self.root, 'update-index', '--assume-unchanged', '--', 'scripts/entry.py')
        path.write_text('raise RuntimeError("unchecked execution")\n')
        self.assertEqual(git(self.root, 'status', '--porcelain'), '')
        with self.assertRaisesRegex(ValueError, 'accepted Git source'):
            claim_reads.accepted_inputs(self.root, self.revision)

    def test_ignored_selected_bytes_or_hardlinks_do_not_become_signed_supporting_source(self):
        ignore = self.root / '.gitignore'; ignore.write_text(ignore.read_text() + 'scripts/ignored.py\n'); self.commit()
        revision = git(self.root, 'rev-parse', 'HEAD')
        (self.root / 'scripts/ignored.py').write_text('unexpected ignored source\n')
        with self.assertRaisesRegex(ValueError, 'uncommitted selected bytes'):
            claim_reads.accepted_inputs(self.root, revision)
        (self.root / 'scripts/ignored.py').unlink()
        (self.base / 'hardlink.py').hardlink_to(self.root / 'scripts/entry.py')
        with self.assertRaisesRegex(ValueError, 'unaliased'):
            claim_reads.accepted_inputs(self.root, revision)

    def broker(self, **changes):
        binary = self.base / 'gh'; binary.write_bytes(b'owned controlled executable'); binary.chmod(0o700)
        pin = hashlib.sha256(binary.read_bytes()).hexdigest()
        release = {'platforms': {'linux_amd64': {'executable_sha256': pin}}}
        arguments = dict(gh=binary, token='controlled-read-only-token', home=self.base / 'home',
            execute=lambda *args, **kwargs: subprocess.CompletedProcess(args[0], 0, b'{}', b''))
        arguments.update(changes)
        with patch.object(claim_reads.runtime, 'target_platform', return_value='linux_amd64'), \
                patch.object(claim_reads.runtime, 'release', return_value=release):
            return claim_reads.Broker(self.root, **arguments)

    def test_broker_clears_ambient_credentials_and_rechecks_source_owned_binary(self):
        with patch.dict('os.environ', {'GITHUB_TOKEN': 'never-inherited', 'GH_API_HOST': 'unrelated.invalid'}):
            broker = self.broker()
        self.assertNotIn('GITHUB_TOKEN', broker.environment)
        self.assertNotIn('GH_API_HOST', broker.environment)
        self.assertEqual(broker.environment['GH_TOKEN'], 'controlled-read-only-token')
        broker.check_origin('github')
        Path(broker.pins['github']['path']).write_bytes(b'changed executable')
        with self.assertRaises(ValueError): broker.check_binary('github')

    def test_writer_mode_mutated_environment_and_changed_config_all_refuse(self):
        broker = self.broker(); broker.write_enabled = True
        with self.assertRaises(ValueError): broker.check_origin('github')
        broker.write_enabled = False; broker.environment['GH_TOKEN'] = 'changed'
        with self.assertRaises(ValueError): broker.check_environment()
        broker.environment = copy.deepcopy(broker.initial_environment)
        config = Path(broker.environment['GH_CONFIG_DIR']); config.mkdir(); (config / 'config.yml').write_text('api_host: other\n')
        with self.assertRaisesRegex(ValueError, 'mutable CLI configuration'): broker.check_origin('github')
        with self.assertRaisesRegex(ValueError, 'mutable CLI configuration'): broker.check_environment()

    def test_fresh_output_and_read_token_never_follow_an_alias_or_reuse_a_directory(self):
        existing = self.base / 'existing'; existing.mkdir()
        with self.assertRaises(ValueError): self.broker(home=existing)
        alias = self.base / 'alias'; alias.symlink_to(existing, target_is_directory=True)
        with self.assertRaises(ValueError): claim_reads.fresh_directory(alias / 'child')
        for token in ('', 'bad\nvalue', True):
            with self.subTest(token=repr(token)), self.assertRaises(ValueError): self.broker(token=token)

    def test_parser_uses_exact_reviewed_ruby_tree_and_owned_loader_environment(self):
        ruby_root = self.base / 'ruby'; (ruby_root / 'bin').mkdir(parents=True)
        executable = ruby_root / 'bin/ruby'; executable.write_bytes(b'controlled portable Ruby fixture'); executable.chmod(0o700)
        (ruby_root / 'library').write_bytes(b'controlled loader bytes')
        def tree(path):
            return hashlib.sha256(b''.join(member.read_bytes() for member in sorted(path.rglob('*')) if member.is_file())).hexdigest()
        row = {'executable': 'bin/ruby', 'executable_sha256': hashlib.sha256(executable.read_bytes()).hexdigest(),
               'tree_sha256': tree(ruby_root)}
        bootstrap = SimpleNamespace(read_lock=lambda: {'tools': {'ruby': row}}, tool_tree_digest=tree,
            tool_environment=lambda *args: {'PATH': str(ruby_root / 'bin'), 'RUBYOPT': '--disable-gems',
                                           'RUBYLIB': str(ruby_root), 'LD_LIBRARY_PATH': str(ruby_root)})
        broker = self.broker(); calls = []
        def invoke(argv, **keywords):
            calls.append((argv, keywords))
            return subprocess.CompletedProcess(argv, 0, b'{"jobs":{}}', b'')
        processes = SimpleNamespace(broker=broker, invoke=invoke)
        with patch.object(claim_reads.shutil, 'which', return_value=str(executable)):
            parser = claim_reads.StructuralParser(bootstrap, processes)
        self.assertEqual(parser(b'jobs: {}\n'), {'jobs': {}})
        argv, options = calls[0]
        self.assertEqual(argv[:4], [str(executable), '-rjson', '-ryaml', '-e'])
        self.assertEqual(options['input'], b'jobs: {}\n')
        self.assertEqual(options['maximum'], 10)
        self.assertNotIn('GH_TOKEN', options['env'])
        self.assertEqual(options['env']['HOME'], str(broker.home))
        (ruby_root / 'library').write_bytes(b'changed loader bytes')
        with self.assertRaisesRegex(ValueError, 'full library distribution'): parser(b'jobs: {}\n')
        self.assertEqual(len(calls), 1)


if __name__ == '__main__':
    unittest.main()
