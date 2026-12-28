"""Retired qualification cannot reach admission, token minting or dispatch."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from scripts.inventory.repositories import ROOT
from scripts.publication import inert, credentials


class QualificationRetirementTests(unittest.TestCase):
    def setUp(self):
        owner = ROOT / 'artifacts/tests/qualification-retirement';owner.mkdir(parents=True, exist_ok=True)
        directory = tempfile.TemporaryDirectory(dir=owner);self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.selected = json.loads((ROOT / 'inventory/publication-qualification.json').read_bytes())
        self.selected['admission'] = inert.AUTHORITY
        retired = {**self.selected, 'admission': 'retired'}
        (self.root / 'inventory').mkdir();(self.root / 'configs/publication').mkdir(parents=True)
        (self.root / 'inventory/publication-qualification.json').write_text(json.dumps(retired))
        (self.root / 'configs/publication/inert-receiver.yml').write_bytes((ROOT / 'configs/publication/inert-receiver.yml').read_bytes())

    def test_selected_argument_cannot_reactivate_or_override_an_installed_contract(self):
        for retired in (True, False):
            installed = {**self.selected, 'admission': 'retired' if retired else inert.AUTHORITY}
            (self.root / 'inventory/publication-qualification.json').write_text(json.dumps(installed))
            selected = self.selected if retired else {**self.selected, 'commit': 'b' * 40}
            admit = Mock(return_value={'status': 'admitted', 'pipeline_id': 1, 'job_id': 2})
            factory = Mock();history = Mock();target = Mock();save = Mock();failure = None
            try:
                inert.execute(self.root, 'dispatch', {}, selected=selected, admit=admit,
                              factory=factory, history=history, target_reader=target, retain_receipt=save)
            except Exception as error:failure = error
            with self.subTest(retired=retired):
                admit.assert_not_called();factory.assert_not_called();history.assert_not_called()
                target.assert_not_called();save.assert_not_called()
                self.assertIsInstance(failure, ValueError)

    def test_raw_retired_descriptor_cannot_mint_an_installation_token(self):
        retired = {**self.selected, 'admission': 'retired'};failure = None
        with patch.object(credentials, 'selected_installation_client') as factory:
            try:inert.installation_client(retired, '/controlled/key', installation_id=1)
            except Exception as error:failure = error
        factory.assert_not_called();self.assertIsInstance(failure, ValueError)

    def test_archived_disabled_or_unknown_target_stops_before_source_reads(self):
        prefix = 'repos/' + self.selected['repository']
        for field in ('archived', 'disabled'):
            for state in (True, None):
                metadata = {'id': self.selected['repository_id'], 'full_name': self.selected['repository'],
                    'owner': {'id': self.selected['owner_id'], 'login': 'bijux'}, 'default_branch': 'main',
                    'private': False, 'archived': False, 'disabled': False}
                if state is None:metadata.pop(field)
                else:metadata[field] = state
                calls = []
                class Reader:
                    def read(_, path):
                        calls.append(path)
                        if path == prefix:return metadata
                        raise AssertionError('unavailable target reached source read')
                failure = None
                try:inert.target(self.root, self.selected, Reader())
                except Exception as error:failure = error
                with self.subTest(field=field, state=state):
                    self.assertEqual(calls, [prefix]);self.assertIsInstance(failure, ValueError)

    def test_committed_descriptor_and_real_cli_are_retired_before_admission(self):
        self.assertEqual(json.loads((ROOT / 'inventory/publication-qualification.json').read_bytes())['admission'], 'retired')
        output = io.StringIO()
        with patch.object(inert, 'ROOT', self.root), patch('sys.argv', ['inert', '--operation', 'dispatch']), redirect_stdout(output):
            self.assertEqual(inert.main(), 1)
        self.assertEqual(json.loads(output.getvalue()), {'authority': inert.AUTHORITY, 'status': 'retired', 'remote_writes': False})
