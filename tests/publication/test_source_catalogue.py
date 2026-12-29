"""Keep complete current-source catalogues without rereading unrelated history."""
import copy
import importlib
import json
import subprocess
from urllib.parse import parse_qs, urlsplit
import unittest

from scripts.publication.github.claim_reads import Reader
from scripts.publication.images import source
from tests.publication import test_claim_reads as transport_fixtures
from tests.publication import test_image_source_proofs as source_fixtures
from tests.validation.fixtures import modules


class SourceCatalogueTests(unittest.TestCase):
    def setUp(self):
        fixture = transport_fixtures.ClaimReadTests(); fixture.setUp(); self.addCleanup(fixture.doCleanups)
        self.fixture = fixture; self.routes = []; self.foreign = False
        self.rows = [{'id': value, 'run_number': value, 'head_sha': 'a' * 40, 'head_branch': 'main',
            'event': 'workflow_dispatch' if value % 2 else 'push', 'status': 'completed',
            'conclusion': 'failure' if value == 101 else 'success'} for value in range(1, 102)]
        def execute(argv, **kwargs):
            route = argv[-1]; self.routes.append(route); parsed = urlsplit(route)
            repository = '/'.join(parsed.path.split('/')[1:3])
            if '/actions/workflows/' in parsed.path:
                query = parse_qs(parsed.query); page = int(query['page'][0])
                rows = copy.deepcopy(self.rows[(page - 1) * 100:page * 100])
                if self.foreign and rows: rows[0]['head_sha'] = 'f' * 40
                body = {'total_count': len(self.rows), 'workflow_runs': rows}
            else:
                body = {'full_name': repository, 'id': 1212849789 if repository.endswith('std') else 1223469411,
                    'owner': {'login': 'bijux', 'id': 222414480}, 'private': False}
            return subprocess.CompletedProcess(argv, 0, json.dumps(body).encode(), b'')
        self.broker = fixture.broker(execute=execute)
        self.modules = modules(); self.closure = importlib.import_module(self.modules[1].__package__ + '.closure')

    def reader(self, *, revision='a' * 40, repository='bijux/bijux-std'):
        return Reader(repository, broker=self.broker, native_class=self.modules[-1].NativeAPI,
                      closure=self.closure, source_revision=revision)

    def test_actual_maintained_pagination_keeps_all_current_events_statuses_and_newest_failure(self):
        api = self.reader(); row = source.latest(api, 17, 'a' * 40, {'push', 'workflow_dispatch'})
        self.assertEqual((row['id'], row['conclusion']), (101, 'failure'))
        routes = [route for route in self.routes if '/actions/workflows/' in route]
        self.assertEqual(len(routes), 2)
        for route in routes:
            query = parse_qs(urlsplit(route).query)
            self.assertEqual(query['head_sha'], ['a' * 40]); self.assertEqual(query['branch'], ['main'])
            self.assertNotIn('status', query); self.assertNotIn('event', query)
        frame = source_fixtures.API('bijux-std').frames[10]
        frame['run'].update(id=101, workflow_id=17, conclusion='failure')
        api.snapshot = lambda run: copy.deepcopy(frame)
        with self.assertRaisesRegex(ValueError, 'highest completed native'):
            source.frame(api, 'bijux/bijux-std', 'a' * 40, 101, 1,
                         '.github/workflows/bijux-std.yml', 17, {'push', 'workflow_dispatch'})

    def test_controller_history_is_unfiltered_and_artifact_routes_keep_their_original_scope(self):
        controller = self.reader(revision=None, repository='bijux/bijux-iac')
        route = controller.route(controller.repository, '/actions/workflows/17/runs?per_page=100&page=1')
        self.assertNotIn('head_sha', route); self.assertNotIn('branch=', route)
        api = self.reader()
        self.assertNotIn('head_sha', api.route(api.repository, '/actions/runs/17/artifacts?per_page=100&page=1'))
        self.assertEqual(api.observation()['source_role_scope'],
            {'head_sha': 'a' * 40, 'branch': 'main', 'statuses': 'all', 'events': 'all'})

    def test_alias_revision_caller_query_override_and_foreign_page_never_become_empty_success(self):
        with self.assertRaises(ValueError): self.reader(revision='refs/heads/main')
        api = self.reader()
        for query in ('head_sha=' + 'f' * 40, 'branch=other', 'status=success'):
            with self.subTest(query=query), self.assertRaises(ValueError):
                api.route(api.repository, '/actions/workflows/17/runs?per_page=100&page=1&' + query)
        self.foreign = True
        with self.assertRaisesRegex(ValueError, 'escaped its exact accepted'):
            source.latest(api, 17, 'a' * 40, {'workflow_dispatch'})
