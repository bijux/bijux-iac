"""Malformed observation bytes are rejected before any governance comparison."""
from io import BytesIO
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from scripts.github import api, public_reads
from scripts.governance import reconciliation
from scripts.inventory.repositories import ROOT


class ObservationJsonTests(unittest.TestCase):
    invalid = (b'{"id":1,"id":2}', b'{"id":NaN}', b'{"id":Infinity}', b'{"id":1e999}')

    def test_authenticated_observation_rejects_ambiguous_or_nonfinite_response(self):
        for payload in self.invalid:
            with self.subTest(payload=payload), patch.dict('os.environ', {}, clear=True), \
                    patch.object(api.subprocess, 'check_output', return_value=payload.decode()):
                with self.assertRaises(ValueError):
                    api.gh_api_json('repos/bijux/bijux-iac')

    def test_loopback_observation_uses_the_same_strict_json_contract(self):
        for payload in self.invalid:
            with self.subTest(payload=payload), patch.dict('os.environ', {'BIJUX_GITHUB_READ_URL': 'http://127.0.0.1:31415/api/v3'}), \
                    patch.object(api.urllib.request, 'urlopen', return_value=BytesIO(payload)):
                with self.assertRaises(ValueError):
                    api.gh_api_json('repos/bijux/bijux-iac')

    def test_gateway_parser_rejects_numeric_overflow_as_well_as_nonfinite_constants(self):
        for payload in self.invalid:
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                public_reads.strict_json(payload)

    def test_reconciliation_cli_rejects_bad_bytes_before_comparing(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'artifacts') as directory:
            path = Path(directory) / 'observed.json'
            for payload in self.invalid:
                path.write_bytes(payload)
                output = StringIO()
                error = None
                with self.subTest(payload=payload), patch.object(sys, 'argv', [
                    'reconciliation', '--repository', 'bijux-iac', '--snapshot', str(path)
                ]), redirect_stdout(output):
                    try:
                        reconciliation.main()
                    except (ValueError, SystemExit) as caught:
                        error = caught
                    self.assertIsInstance(error, ValueError)
                    self.assertEqual(output.getvalue(), '')

    def test_valid_finite_observation_values_remain_unchanged(self):
        payload = b'{"integer":42,"float":0.25,"empty":[],"unknown":null,"visible":true}'
        expected = {'integer': 42, 'float': 0.25, 'empty': [], 'unknown': None, 'visible': True}
        self.assertEqual(public_reads.strict_json(payload), expected)
        with patch.dict('os.environ', {}, clear=True), patch.object(api.subprocess, 'check_output', return_value=payload.decode()):
            self.assertEqual(api.gh_api_json('repos/bijux/bijux-iac'), expected)
