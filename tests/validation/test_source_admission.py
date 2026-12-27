"""Fresh source caches retain their official origin for owning source admission."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from scripts.standards import source


class SourceAdmissionTests(unittest.TestCase):
    def test_fresh_origin_precedes_fixed_public_fetch_and_reuse_never_rewrites_it(self):
        parent=Path(__file__).resolve().parents[2]/'artifacts/native-infrastructure/source-admission-tests'
        parent.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=parent) as directory:
            root=Path(directory);revision='a'*40;calls=[]
            with patch.object(source,'git',side_effect=lambda root,*args:calls.append(args)), \
                 patch.object(source,'clean_checkout',side_effect=lambda path,revision:path):
                path=source.acquire_std_source(root,revision)
                origin=('remote','add','origin','https://github.com/bijux/bijux-std.git')
                self.assertIn(origin,calls)
                fetch=next(row for row in calls if row[0]=='fetch')
                self.assertLess(calls.index(origin),calls.index(fetch))
                self.assertEqual(fetch[-2:],('https://github.com/bijux/bijux-std.git',revision))
                before=list(calls);self.assertEqual(source.acquire_std_source(root,revision),path)
                self.assertEqual(calls,before)
