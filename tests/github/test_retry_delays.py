"""Provider retry boundaries use controlled clocks and never issue upstream traffic."""
from email.message import Message
from email.utils import formatdate
from io import BytesIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import urllib.error

from scripts.github.public_reads import ReadGateway
from scripts.inventory.repositories import ROOT


class Clock:
    def __init__(self):
        self.elapsed = 0.0
        self.wall = 1700000000.0
        self.sleeps = []
        self.jump = 0.0

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.elapsed += seconds
        self.wall += seconds + self.jump
        self.jump = 0.0


class Response(BytesIO):
    status = 200
    def __init__(self, headers):
        super().__init__(b'{"private":false,"full_name":"bijux/bijux-iac"}')
        self.headers = headers


class RetryDelayTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir=ROOT / 'artifacts')
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.clock = Clock()
        for name, value in [('monotonic', lambda: self.clock.elapsed),
                            ('time', lambda: self.clock.wall), ('sleep', self.clock.sleep)]:
            patcher = patch('scripts.github.public_reads.time.' + name, side_effect=value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.calls = []

    def gateway(self, responses, *, seconds=10, requests=45, latency=0,
                authentication='anonymous', token=None):
        selected = list(responses)
        def upstream(request, timeout):
            self.calls.append({'at': self.clock.elapsed, 'timeout': timeout,
                               'authorization': request.get_header('Authorization'), 'url': request.full_url})
            self.clock.elapsed += latency
            self.clock.wall += latency
            if not selected:
                raise AssertionError('An exhausted operation must not contact the upstream')
            status, headers = selected[min(len(self.calls) - 1, len(selected) - 1)]
            if status != 200:
                raise urllib.error.HTTPError(request.full_url, status, 'represented refusal', headers, None)
            return Response(headers)
        gateway = ReadGateway({'bijux-iac'}, self.folder / 'reads.json', opener=upstream,
                              max_seconds=seconds, request_limit=requests,
                              authentication=authentication, token=token)
        gateway.deadline = self.clock.elapsed + seconds
        return gateway

    def fetch(self, gateway, path='/repos/bijux/bijux-iac'):
        return gateway.fetch(gateway.route(path))

    def test_long_seconds_delay_defers_without_sleeping_or_retrying(self):
        for status in (429, 403):
            with self.subTest(status=status):
                self.calls.clear()
                gateway = self.gateway([(status, {'Retry-After': '120'})], seconds=5)
                with self.assertRaises(ValueError): self.fetch(gateway)
                self.assertEqual(len(self.calls), 1)
                self.assertEqual(self.clock.sleeps, [])
                retry = gateway.receipt['requests'][0]['retry']
                self.assertEqual(retry['disposition'], 'deferred')
                self.assertEqual(retry['earliest_at_unix'], 1700000120)
                self.assertNotIn('/repos/bijux/bijux-iac', gateway.cache)

    def test_seconds_and_http_date_observe_the_same_earliest_request(self):
        for status in (429, 403):
            for header in ('3', formatdate(1700000003, usegmt=True)):
                with self.subTest(status=status, header=header):
                    self.clock.elapsed = 0; self.clock.wall = 1700000000
                    self.clock.sleeps.clear(); self.calls.clear()
                    gateway = self.gateway([(status, {'Retry-After': header}), (200, {})])
                    self.assertEqual(self.fetch(gateway)[0], 200)
                    self.assertEqual([x['at'] for x in self.calls], [0, 3])
                    self.assertEqual(self.clock.sleeps, [3])
                    self.assertEqual(gateway.receipt['requests'][0]['retry']['earliest_at_unix'], 1700000003)

    def test_zero_and_past_dates_are_bounded_without_an_artificial_delay(self):
        for header in ('0', formatdate(1699999990, usegmt=True)):
            with self.subTest(header=header):
                self.calls.clear(); self.clock.sleeps.clear()
                gateway = self.gateway([(429, {'Retry-After': header})] * 3)
                with self.assertRaises(ValueError): self.fetch(gateway)
                self.assertEqual(len(self.calls), 3)
                self.assertTrue(all(x['at'] == 0 for x in self.calls))
                self.assertFalse(any(self.clock.sleeps))

    def test_missing_and_malformed_headers_keep_only_bounded_transient_fallback(self):
        for headers in ({}, {'Retry-After': 'private-marker'}, {'Retry-After': '-3'}):
            with self.subTest(headers=headers):
                self.calls.clear(); self.clock.elapsed = 0; self.clock.sleeps.clear()
                gateway = self.gateway([(429, headers), (200, {})])
                self.fetch(gateway)
                self.assertEqual([x['at'] for x in self.calls], [0, 1])
                self.assertNotIn('private-marker', json.dumps(gateway.receipt))
                self.calls.clear()
                gateway = self.gateway([(403, headers)])
                with self.assertRaises(ValueError): self.fetch(gateway)
                self.assertEqual(len(self.calls), 1)

    def test_duplicate_retry_headers_cannot_select_an_early_or_secret_delay(self):
        headers = Message(); headers['Retry-After'] = '0'; headers['retry-after'] = 'private-marker'
        gateway = self.gateway([(429, headers), (200, {})])
        self.fetch(gateway)
        self.assertEqual([x['at'] for x in self.calls], [0, 1])
        self.assertEqual(gateway.receipt['requests'][0]['response_headers'], {})
        self.assertNotIn('private-marker', json.dumps(gateway.receipt))

    def test_exhausted_quota_uses_the_later_reset_or_retry_boundary(self):
        for status in (403, 429):
            with self.subTest(status=status):
                self.calls.clear(); self.clock.elapsed = 0; self.clock.wall = 1700000000
                headers = {'Retry-After': '2', 'X-RateLimit-Remaining': '0', 'X-RateLimit-Reset': '1700000004'}
                gateway = self.gateway([(status, headers), (200, {})])
                self.fetch(gateway)
                self.assertEqual([x['at'] for x in self.calls], [0, 4])
                self.assertEqual(gateway.receipt['requests'][0]['retry']['earliest_at_unix'], 1700000004)

    def test_quota_reset_outside_budget_is_deferred_without_a_probe(self):
        gateway = self.gateway([(403, {'X-RateLimit-Remaining': '0', 'X-RateLimit-Reset': '1700000120'})], seconds=5)
        with self.assertRaises(ValueError): self.fetch(gateway)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.clock.sleeps, [])
        self.assertEqual(gateway.receipt['requests'][0]['retry']['earliest_at_unix'], 1700000120)

    def test_exhausted_quota_without_a_valid_reset_preserves_unknown_retry_time(self):
        for headers in ({'X-RateLimit-Remaining': '0'},
                        {'X-RateLimit-Remaining': '0', 'X-RateLimit-Reset': 'private-marker'}):
            with self.subTest(headers=headers):
                self.calls.clear(); self.clock.sleeps.clear()
                gateway = self.gateway([(429, headers)])
                with self.assertRaises(ValueError): self.fetch(gateway)
                self.assertEqual(len(self.calls), 1)
                self.assertEqual(self.clock.sleeps, [])
                self.assertNotIn('private-marker', json.dumps(gateway.receipt))

    def test_request_or_remaining_time_exhaustion_never_spends_a_wait(self):
        for seconds, requests, latency in [(4, 45, 1), (10, 1, 0)]:
            with self.subTest(seconds=seconds, requests=requests):
                self.calls.clear(); self.clock.sleeps.clear(); self.clock.elapsed = 0
                gateway = self.gateway([(429, {'Retry-After': '3'})], seconds=seconds, requests=requests, latency=latency)
                with self.assertRaises(ValueError): self.fetch(gateway)
                self.assertEqual(len(self.calls), 1)
                self.assertEqual(self.clock.sleeps, [])
        self.calls.clear()
        gateway = self.gateway([], seconds=0)
        with self.assertRaises(ValueError): self.fetch(gateway)
        self.assertEqual(self.calls, [])

    def test_unknown_quota_holds_all_uncached_routes_in_both_authentication_modes(self):
        for authentication, token in [('anonymous', None),
                                     ('native-job-token-public-read', 'represented-native-token')]:
            for status in (403, 429):
                with self.subTest(authentication=authentication, status=status):
                    self.calls.clear()
                    gateway = self.gateway([(200, {}), (status, {'X-RateLimit-Remaining': '0'}), (200, {})],
                                           authentication=authentication, token=token)
                    expected = self.fetch(gateway)
                    with self.assertRaises(ValueError): self.fetch(gateway, '/orgs/bijux')
                    for route in ['/orgs/bijux', '/repos/bijux/bijux-iac/rulesets']:
                        with self.assertRaisesRegex(ValueError, 'retry time is unknown'):
                            self.fetch(gateway, route)
                    self.assertEqual(self.fetch(gateway), expected)
                    self.assertEqual(len(self.calls), 2)
                    self.assertEqual(self.clock.sleeps, [])
                    self.assertEqual([x['authorization'] for x in self.calls],
                                     [None, None] if token is None else ['Bearer ' + token] * 2)
                    self.assertIsNone(gateway.receipt['requests'][-1]['retry']['earliest_at_unix'])
                    self.assertNotIn('represented-native-token', json.dumps(gateway.receipt))

    def test_wall_clock_jumps_do_not_advance_the_monotonic_retry(self):
        for jump in (-1000, 1000):
            with self.subTest(jump=jump):
                self.calls.clear(); self.clock.elapsed = 0; self.clock.wall = 1700000000; self.clock.jump = jump
                gateway = self.gateway([(429, {'Retry-After': '3'}), (200, {})])
                self.fetch(gateway)
                self.assertEqual([x['at'] for x in self.calls], [0, 3])

    def test_deferred_hold_cannot_be_evaded_by_another_route_or_call(self):
        gateway = self.gateway([(429, {'Retry-After': '120'})] * 9, seconds=5)
        for route in ['/repos/bijux/bijux-iac', '/repos/bijux/bijux-iac/rulesets', '/orgs/bijux']:
            with self.assertRaises(ValueError): self.fetch(gateway, route)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.clock.sleeps, [])
        self.assertTrue(all(x['authorization'] is None for x in self.calls))

    def test_shortened_sleep_cannot_issue_an_early_request(self):
        gateway = self.gateway([(429, {'Retry-After': '3'}), (200, {})])
        with patch('scripts.github.public_reads.time.sleep', return_value=None):
            with self.assertRaisesRegex(ValueError, 'deferred'): self.fetch(gateway)
        self.assertEqual(len(self.calls), 1)

    def test_a_deferred_upstream_does_not_spend_quota_for_cached_bytes(self):
        gateway = self.gateway([(200, {}), (429, {'Retry-After': '120'})], seconds=5)
        expected = self.fetch(gateway)
        with self.assertRaisesRegex(ValueError, 'deferred'): self.fetch(gateway, '/orgs/bijux')
        self.assertEqual(self.fetch(gateway), expected)
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(gateway.receipt['cache_hits'], 1)

    def test_success_and_refusal_share_sanitized_typed_quota_metadata(self):
        headers = {'X-RateLimit-Remaining': '7', 'X-RateLimit-Limit': '60', 'Set-Cookie': 'private-marker'}
        gateway = self.gateway([(429, {**headers, 'Retry-After': '0'}), (200, headers)])
        self.fetch(gateway)
        first, final = gateway.receipt['requests']
        for key in ('x-ratelimit-remaining', 'x-ratelimit-limit'):
            self.assertEqual(first['response_headers'][key], final['response_headers'][key])
        self.assertNotIn('private-marker', json.dumps(gateway.receipt))
        self.assertEqual(self.fetch(gateway)[0], 200)
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(gateway.receipt['cache_hits'], 1)


if __name__ == '__main__': unittest.main()
