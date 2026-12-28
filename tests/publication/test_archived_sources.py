"""Archived source custody does not imply erased grants or drained history."""
import copy
import unittest

from scripts.publication import retirement


PROJECTS = {88948041: 'bijux-oss/bijux-std', 88949971: 'bijux-oss/bijux-iac',
            88949531: 'bijux/bijux-std', 88950131: 'bijux/bijux-iac'}


class ArchivedSourceTests(unittest.TestCase):
    def reader(self, change=None):
        calls = []

        def read(path):
            calls.append(path)
            identifier = int(path.split('/')[2])
            if path.endswith('/repository/branches/main'):
                value = {'name': 'main', 'protected': True,
                         'commit': {'id': format(identifier, '040x')}}
            else:
                value = {'id': identifier, 'path_with_namespace': PROJECTS[identifier],
                         'visibility': 'public', 'default_branch': 'main',
                         'archived': True, 'builds_access_level': 'disabled',
                         'packages_enabled': True, 'container_registry_enabled': True}
            if change is not None:
                change(path, value, len(calls))
            return value

        return read, calls

    def test_two_equal_censuses_preserve_heads_without_claiming_empty_hidden_surfaces(self):
        read, calls = self.reader()
        result = retirement.observe_archived_sources(read)
        self.assertEqual(result['status'], 'observed-archived')
        self.assertEqual(result['requests'], 16)
        self.assertEqual(len(calls), 16)
        self.assertEqual(calls[:8], calls[8:])
        self.assertEqual({row['project_id'] for row in result['projects']}, set(PROJECTS))
        self.assertEqual({row['main_commit'] for row in result['projects']},
                         {format(number, '040x') for number in PROJECTS})
        self.assertFalse(result['remote_writes'])
        self.assertEqual(result['queue_observation'], 'not-requested')
        self.assertEqual(result['controller_history'], 'not-qualified')
        self.assertEqual(result['grant_revocation'], 'not-asserted')
        self.assertTrue(all('/pipelines' not in path and '/deploy_keys' not in path
                            and '/protected_environments' not in path for path in calls))

    def test_missing_or_contradictory_archival_identity_refuses(self):
        mutations = [lambda row: row.pop('archived'),
                     lambda row: row.update(archived=False),
                     lambda row: row.update(archived=1),
                     lambda row: row.update(builds_access_level='enabled'),
                     lambda row: row.pop('builds_access_level'),
                     lambda row: row.update(id=True),
                     lambda row: row.update(id=1),
                     lambda row: row.update(path_with_namespace='foreign/source'),
                     lambda row: row.update(default_branch='other'),
                     lambda row: row.update(visibility='private')]
        for mutation in mutations:
            def change(path, row, count):
                if count == 1:
                    mutation(row)
            with self.subTest(mutation=mutation):
                read, _ = self.reader(change)
                with self.assertRaises(ValueError):
                    retirement.observe_archived_sources(read)

    def test_unknown_unprotected_or_nonimmutable_main_refuses(self):
        for mutation in (lambda row: row.update(name='other'),
                         lambda row: row.update(protected=False),
                         lambda row: row.update(protected=1),
                         lambda row: row.update(commit={'id': 'main'}),
                         lambda row: row.update(commit={'id': 'a' * 39}),
                         lambda row: row.pop('commit')):
            def change(path, row, count):
                if count == 2:
                    mutation(row)
            with self.subTest(mutation=mutation):
                read, _ = self.reader(change)
                with self.assertRaises(ValueError):
                    retirement.observe_archived_sources(read)

    def test_main_or_archive_drift_between_censuses_refuses(self):
        for field in ('head', 'archive'):
            def change(path, row, count):
                if count == 9 and field == 'archive':
                    row['archived'] = False
                if count == 10 and field == 'head':
                    row['commit']['id'] = 'f' * 40
            with self.subTest(field=field):
                read, _ = self.reader(change)
                with self.assertRaises(ValueError):
                    retirement.observe_archived_sources(read)

    def test_unavailable_provider_response_cannot_become_archived_custody(self):
        for response in (None, {}, [], {'archived': True}):
            with self.subTest(response=response), self.assertRaises(ValueError):
                retirement.observe_archived_sources(lambda path: copy.deepcopy(response))

    def test_transport_failure_is_preserved_without_fallback_or_empty_history(self):
        calls = []
        def read(path):
            calls.append(path)
            raise OSError('represented authenticated surface unavailable')
        with self.assertRaises(OSError):
            retirement.observe_archived_sources(read)
        self.assertEqual(len(calls), 1)


if __name__ == '__main__':
    unittest.main()
