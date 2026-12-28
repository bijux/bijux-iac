"""Retired CI/current registry facts never become fictional historical success."""
import copy
import unittest

from scripts.publication import retirement
from scripts.publication.images import boundary
from tests.publication import test_archived_sources as archive_fixtures


class ImageWriterBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.reader, self.calls = archive_fixtures.ArchivedSourceTests().reader()
        self.subject = {'destination': 'ghcr.io/bijux/bijux-std', 'release_tag': 'v0.1.0'}
        self.fact = {'schema_version': 1, 'target': 'ghcr.io/bijux/bijux-std:v0.1.0',
            'authenticated': True, 'complete': False, 'state': 'unavailable',
            'digest': None, 'media_type': None, 'body': None}

    def observe(self, **changes):
        arguments = dict(read_archived=lambda: retirement.observe_archived_sources(self.reader),
            read_registry=lambda: copy.deepcopy(self.fact), registry_fact=lambda value, subject: value)
        arguments.update(changes)
        return boundary.observe(self.subject, **arguments)

    def test_unknown_namespace_permits_no_version_tag_or_empty_history_claim(self):
        result = self.observe()
        self.assertEqual(len(self.calls), 16)
        self.assertEqual(result['registry_before']['state'], 'unavailable')
        self.assertFalse(result['registry_before']['complete'])
        self.assertEqual(result['legacy_execution_history'], 'unavailable')
        self.assertEqual(result['legacy_queue_population'], 'unavailable')
        self.assertEqual(result['content_scope'], 'exact-tested-digest-content-only')
        self.assertTrue(result['version_tag_admission'].startswith('not-granted'))
        self.assertEqual(result['controller_history_scope'], 'current-github-controller')
        self.assertEqual(result['grant_revocation'], 'not-asserted')
        self.assertFalse(result['remote_writes'])

    def test_false_authentication_partial_known_content_and_foreign_target_refuse(self):
        original = copy.deepcopy(self.fact)
        for key, value in [('authenticated', False), ('authenticated', 1), ('complete', True),
                           ('digest', 'sha256:' + 'f' * 64), ('target', 'ghcr.io/foreign/subject:v0.1.0')]:
            self.fact = {**original, key: value}
            with self.subTest(key=key), self.assertRaises(ValueError): self.observe()

    def test_owning_registry_api_must_confirm_complete_observation_and_conflicting_graph_refuses(self):
        self.fact.update(state='absent', complete=True)
        result = self.observe()
        self.assertTrue(result['version_tag_admission'].startswith('not-granted'))
        self.assertIn('publisher must reobserve', result['version_tag_admission'])
        def conflict(value, subject): raise ValueError('represented owning exact graph refusal')
        with self.assertRaises(ValueError): self.observe(registry_fact=conflict)
        with self.assertRaises(ValueError): self.observe(registry_fact=lambda *args: None)

    def test_unarchived_source_or_saved_verdict_cannot_supply_a_live_reader(self):
        for callback in ({'status': 'observed-archived'}, True, None):
            with self.subTest(callback=callback), self.assertRaises(ValueError): self.observe(read_archived=callback)
        archived = retirement.observe_archived_sources(self.reader)
        archived['projects'][0]['archived'] = False
        with self.assertRaises(ValueError): self.observe(read_archived=lambda: archived)


if __name__ == '__main__':
    unittest.main()
