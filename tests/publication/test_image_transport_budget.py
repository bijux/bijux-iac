"""Exercise aggregate App HTTP accounting without provider traffic."""
import time
from types import SimpleNamespace
import unittest

from scripts.governance.transition.providers import InvocationBudget
from scripts.publication.images.client import bounded_factory


class ImageHTTPBudgetTests(unittest.TestCase):
    def setUp(self):
        self.clock = [298.0]; self.budget = InvocationBudget(clock=lambda: self.clock[0]); self.budget.started = 0
        self.http = []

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
