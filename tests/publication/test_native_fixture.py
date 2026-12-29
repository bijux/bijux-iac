"""Isolate accepted legacy helper imports from the lifetime of physical fixtures."""
from pathlib import Path
import sys
import tempfile
from types import ModuleType
import unittest
from unittest.mock import patch
from scripts.inventory.repositories import ROOT
from tests.publication.fixtures import NativeFixture

class NativeFixtureIsolationTests(unittest.TestCase):
    def test_retired_fixture_does_not_own_the_next_neutral_layout(self):
        sentinel = ModuleType('bijux_ci'); original = list(sys.path)
        with patch.dict(sys.modules, {'bijux_ci': sentinel}):
            for _ in range(2):
                with tempfile.TemporaryDirectory(dir=ROOT/'artifacts') as folder:
                    fixture = NativeFixture(Path(folder)/'std', 'bijux-std', 'push')
                    self.assertTrue(fixture.files)
                    self.assertIs(sys.modules['bijux_ci'], sentinel)
                    self.assertEqual(sys.path, original)
