"""Exercise aggregate HTTP accounting and retained-source reads without network."""
import json
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from scripts.governance.transition.providers import InvocationBudget
from scripts.publication.images.client import bounded_factory
from scripts.publication.retirement import PROJECTS, read_archived_sources


class ImageHTTPBudgetTests(unittest.TestCase):
    def setUp(self):
        self.clock = [298.0]; self.budget = InvocationBudget(clock=lambda: self.clock[0]); self.budget.started = 0
        self.opens = []; self.http = []

    def account(self):
        if self.budget.calls >= self.budget.maximum_calls: raise ValueError('controlled aggregate ceiling')
        self.budget.calls += 1

    def test_existing_app_api_is_clamped_before_call_and_counts_toward_shared_ceiling(self):
        def request(*args, **kwargs):
            self.http.append((args, kwargs)); return {'id': 5265926}, {}
        factory = bounded_factory(self.budget,
            factory=lambda token: SimpleNamespace(request=request), account_http=self.account)
        self.budget.calls = 511; before = time.monotonic()
        api = factory('represented-existing-token')
        result, _ = api.request('GET', '/app')
        self.assertEqual(result, {'id': 5265926}); self.assertEqual(self.budget.calls, 512)
        self.assertTrue(before < self.http[0][1]['deadline'] <= time.monotonic() + 2)
        with self.assertRaises(ValueError): api.request('GET', '/app')
        self.assertEqual(len(self.http), 1)
        self.assertGreater(self.budget.bytes, 0)

    def observe(self, *, changed=False, token='represented-explicit-gl-read'):
        owner = self
        class Response:
            status = 200
            def __init__(self, request):
                self.url = request.full_url
                project = int(self.url.split('/projects/')[1].split('/')[0])
                path = dict(PROJECTS)[project]
                value = {'name': 'main', 'protected': True, 'commit': {'id': 'a' * 40}} if self.url.endswith('/branches/main') else {
                    'id': project, 'path_with_namespace': path, 'visibility': 'public', 'default_branch': 'main',
                    'archived': not changed, 'builds_access_level': 'disabled'}
                self.body = json.dumps(value).encode()
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def geturl(self): return self.url
            def read(self, limit):
                body = self.body[:limit]; self.body = self.body[limit:]; return body
            read1 = read
        def open_request(request, timeout):
            self.opens.append((request.full_url, timeout, dict(request.header_items())))
            return Response(request)
        with patch('scripts.publication.retirement.build_opener', return_value=SimpleNamespace(open=open_request)):
            return read_archived_sources(budget=self.budget, token=token, account_http=self.account)

    def test_actual_fixed_project_response_path_and_repeated_census_are_bounded(self):
        value = self.observe()
        self.assertEqual(value['status'], 'observed-archived'); self.assertEqual(len(self.opens), 16)
        self.assertEqual(self.budget.calls, 16)
        self.assertTrue(all(0 < timeout <= 2 for _, timeout, _ in self.opens))
        self.assertTrue(all('represented-explicit-gl-read' not in url for url, _, _ in self.opens))
        self.assertTrue(all('pipelines' not in url for url, _, _ in self.opens))
        self.assertEqual(value['controller_history'], 'not-qualified')

    def test_changed_archived_state_bad_token_and_expired_budget_never_infer_empty_history(self):
        with self.assertRaises(ValueError): self.observe(changed=True)
        self.assertEqual(len(self.opens), 1)
        self.opens.clear()
        with self.assertRaises(ValueError): self.observe(token='unsafe\nheader')
        self.assertEqual(self.opens, [])
        self.clock[0] = 300
        with self.assertRaises(ValueError): self.observe()
        self.assertEqual(self.opens, [])
