"""IaC checkout ownership cannot borrow another physical repository."""
import contextlib
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from scripts.inventory.repositories import ROOT
from scripts.validation.github.checkout import own
from tests.validation.fixtures import checkout

class CheckoutOwnershipTests(unittest.TestCase):
    def setUp(self):
        folder=ROOT/'artifacts/native-infrastructure/tests';folder.mkdir(parents=True,exist_ok=True)
        self.temp=tempfile.TemporaryDirectory(dir=folder);self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)/'source';self.sha=checkout(self.root)
    def test_exact_checkout_and_owned_home_without_global_trust(self):
        with contextlib.chdir(self.root):value=own(self.root,self.sha)
        self.assertEqual(value['revision'],self.sha);self.assertFalse(value['global_trust_required'])
        self.assertTrue(Path(value['home']).is_relative_to(self.root/'artifacts'))
    def test_wrong_sha_root_and_symbolic_alias_refuse(self):
        with contextlib.chdir(self.root),self.assertRaises(ValueError):own(self.root,'f'*40)
        with self.assertRaises(ValueError):own(self.root,self.sha)
        alias=self.root.parent/'alias';alias.symlink_to(self.root,target_is_directory=True)
        with contextlib.chdir(self.root),self.assertRaises(ValueError):own(alias,self.sha)
    def test_ambient_git_redirection_cannot_borrow_another_repository(self):
        other=self.root.parent/'other';checkout(other)
        with contextlib.chdir(self.root),patch.dict(os.environ,{'GIT_DIR':str(other/'.git'),'GIT_WORK_TREE':str(other)}):value=own(self.root,self.sha)
        self.assertEqual(value['revision'],self.sha)
