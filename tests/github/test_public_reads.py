"""Anonymous live planning must have a bounded, read-only API boundary."""
from __future__ import annotations

from io import BytesIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import urllib.error
import urllib.request

from scripts.inventory.repositories import ROOT


class Response(BytesIO):
    def __init__(self, payload=b'{}', status=200, headers=None):
        super().__init__(payload)
        self.status = status
        self.headers = headers or {}


class RefusalBody(BytesIO):
    def read(self, *args):
        raise AssertionError('Refusal bodies must not be read for diagnostics')


class PublicReadsTests(unittest.TestCase):
    def gateway(self, root, **kwargs):
        from scripts.github.public_reads import ReadGateway
        return ReadGateway({'bijux-iac'}, root / 'reads.json', **kwargs)

    def test_repeated_provider_reads_share_one_anonymous_snapshot(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'artifacts') as directory:
            calls = []
            def upstream(request, timeout):
                calls.append((request.full_url, dict(request.header_items()), timeout))
                return Response(b'{"id":17,"name":"main-branch-protection"}')
            with self.gateway(Path(directory), opener=upstream) as gateway:
                with urllib.request.urlopen(gateway.url + '/repos/bijux/bijux-iac/rulesets/17?includes_parents=false') as first:
                    self.assertEqual(json.load(first)['id'], 17)
                with urllib.request.urlopen(gateway.url + '/repos/bijux/bijux-iac/rulesets/17?includes_parents=false') as second:
                    self.assertEqual(json.load(second)['id'], 17)
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0][0], 'https://api.github.com/repos/bijux/bijux-iac/rulesets/17?includes_parents=false')
            self.assertFalse(any(k.lower() == 'authorization' for k in calls[0][1]))
            evidence = json.loads(Path(directory, 'reads.json').read_text())
            self.assertEqual(evidence['upstream_requests'], 1)
            self.assertEqual(evidence['cache_hits'], 1)
            self.assertEqual(evidence['remote_writes'], False)
            self.assertEqual(evidence['requests'][0]['status'], 200)
            self.assertEqual(len(evidence['requests'][0]['sha256']), 64)

    def test_gateway_denies_writes_credentials_unknown_routes_and_query_expansion(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'artifacts') as directory:
            calls = []
            def upstream(request, timeout):
                calls.append(request)
                return Response()
            with self.gateway(Path(directory), opener=upstream) as gateway:
                for path, method, headers in [
                    ('/repos/bijux/bijux-iac', 'POST', {}),
                    ('/repos/bijux/bijux-iac', 'GET', {'Authorization': 'Bearer forbidden'}),
                    ('/repos/other/bijux-iac', 'GET', {}),
                    ('/repos/bijux/other', 'GET', {}),
                    ('/repos/bijux/bijux-iac/contents/private', 'GET', {}),
                    ('/repos/bijux/bijux-iac/rulesets?access_token=forbidden', 'GET', {}),
                    ('/repos/bijux/bijux-iac/rulesets?page=0', 'GET', {}),
                    ('/repos/bijux/bijux-iac/rulesets?per_page=101', 'GET', {}),
                    ('/repos/bijux/bijux-iac/rulesets/17?includes_parents=true', 'GET', {}),
                    ('/repos/bijux/bijux-iac/../other', 'GET', {}),
                ]:
                    with self.subTest(path=path, method=method), self.assertRaises(urllib.error.HTTPError):
                        urllib.request.urlopen(urllib.request.Request(gateway.url + path, method=method, headers=headers))
            self.assertEqual(calls, [])

    def test_upstream_failure_is_not_cached_as_absence_and_request_budget_is_hard(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'artifacts') as directory:
            calls = []
            def upstream(request, timeout):
                calls.append(request)
                if len(calls) == 1:
                    raise urllib.error.HTTPError(request.full_url, 403, 'rate limit', {}, None)
                return Response(b'[]')
            with self.gateway(Path(directory), opener=upstream, request_limit=1) as gateway:
                for _ in range(2):
                    with self.assertRaises(urllib.error.HTTPError):
                        urllib.request.urlopen(gateway.url + '/repos/bijux/bijux-iac/rulesets')
            self.assertEqual(len(calls), 1)
            self.assertEqual(json.loads(Path(directory, 'reads.json').read_text())['failures'], 2)

    def test_invalid_json_and_oversize_body_cannot_become_plan_inputs(self):
        for payload in [b'not json', b'{"id":1,"id":2}', b' ' * (1024 * 1024 + 1)]:
            with self.subTest(size=len(payload)), tempfile.TemporaryDirectory(dir=ROOT / 'artifacts') as directory:
                with self.gateway(Path(directory), opener=lambda request, timeout: Response(payload)) as gateway:
                    with self.assertRaises(urllib.error.HTTPError):
                        urllib.request.urlopen(gateway.url + '/repos/bijux/bijux-iac')

    def test_only_org_lookup_can_return_not_found_and_transient_retries_are_bounded(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'artifacts') as directory:
            def absent(request, timeout):
                raise urllib.error.HTTPError(request.full_url, 404, 'not found', {}, BytesIO(b'{"message":"Not Found"}'))
            with self.gateway(Path(directory), opener=absent) as gateway:
                with self.assertRaises(urllib.error.HTTPError) as error:
                    urllib.request.urlopen(gateway.url + '/orgs/bijux')
                self.assertEqual(error.exception.code, 404)
                with self.assertRaises(urllib.error.HTTPError) as error:
                    urllib.request.urlopen(gateway.url + '/repos/bijux/bijux-iac')
                self.assertEqual(error.exception.code, 502)
            calls = []
            def unavailable(request, timeout):
                calls.append(request)
                raise urllib.error.HTTPError(request.full_url, 503, 'unavailable', {}, None)
            elapsed = [0]
            def wait(seconds): elapsed[0] += seconds
            gateway = self.gateway(Path(directory), opener=unavailable)
            gateway.deadline = 180
            with patch('scripts.github.public_reads.time.monotonic', side_effect=lambda: elapsed[0]), \
                    patch('scripts.github.public_reads.time.sleep', side_effect=wait):
                with self.assertRaises(ValueError):
                    gateway.fetch('/repos/bijux/bijux-iac')
            self.assertEqual(len(calls), 3)

    def test_http_refusal_retains_only_validated_rate_diagnostics(self):
        for status, headers, reason, expected in [
            (403, {'X-RateLimit-Limit': '60', 'X-RateLimit-Remaining': '0',
                   'X-RateLimit-Used': '60', 'X-RateLimit-Reset': '1800000000',
                   'X-RateLimit-Resource': 'core'}, 'rate-limit-exhausted',
             {'x-ratelimit-limit': 60, 'x-ratelimit-remaining': 0,
              'x-ratelimit-used': 60, 'x-ratelimit-reset': 1800000000,
              'x-ratelimit-resource': 'core'}),
            (403, {'X-RateLimit-Remaining': '7'}, 'forbidden-unclassified',
             {'x-ratelimit-remaining': 7}),
            (403, {}, 'forbidden-unclassified', {}),
            (429, {}, 'rate-limit-response', {}),
            (503, {}, 'upstream-server-error', {}),
            (403, {'Retry-After': 'Wed, 21 Oct 2015 07:28:00 GMT'},
             'retry-after-response', {'retry-after': {'at_unix': 1445412480}}),
        ]:
            with self.subTest(status=status, headers=headers), tempfile.TemporaryDirectory(dir=ROOT / 'artifacts') as directory:
                bodies = []
                def upstream(request, timeout):
                    body = RefusalBody(b'{"private":"raw-body-marker"}'); bodies.append(body)
                    raise urllib.error.HTTPError(request.full_url, status, 'private-body-marker',
                        {**headers, 'Authorization': 'credential-marker',
                         'Set-Cookie': 'cookie-marker', 'X-Unreviewed': 'other-marker'},
                        body)
                with self.gateway(Path(directory), opener=upstream) as gateway, \
                        patch('scripts.github.public_reads.time.sleep'):
                    with self.assertRaises(ValueError):
                        gateway.fetch('/repos/bijux/bijux-iac')
                self.assertTrue(bodies and all(body.closed for body in bodies))
                record = gateway.receipt['requests'][0]
                self.assertEqual({key: value for key, value in record.items() if key != 'retry'},
                    {'path': '/repos/bijux/bijux-iac', 'status': status,
                     'failure_reason': reason, 'response_headers': expected})
                if 'retry' in record:
                    self.assertEqual(set(record['retry']), {'disposition', 'delay_seconds', 'earliest_at_unix'})
                    self.assertIn(record['retry']['disposition'], {'retry', 'deferred', 'exhausted', 'refused'})
                serialized = Path(directory, 'reads.json').read_text()
                for marker in ('private-body-marker', 'credential-marker', 'cookie-marker',
                               'other-marker', 'raw-body-marker', 'Authorization', 'Set-Cookie'):
                    self.assertNotIn(marker, serialized)

    def test_duplicate_and_malformed_rate_headers_cannot_classify_exhaustion(self):
        from email.message import Message
        for pairs in [
            [('X-RateLimit-Remaining', '0'), ('x-ratelimit-remaining', '7')],
            [('X-RateLimit-Remaining', '-1'), ('Retry-After', 'credential-marker')],
            [('X-RateLimit-Remaining', '0\ncredential-marker')],
            [('X-RateLimit-Remaining', '0\n')],
            [('X-RateLimit-Remaining', '0\u2028')],
            [('X-RateLimit-Remaining', '999999999999999999999999999')],
            [('X-RateLimit-Resource', 'credential-marker')],
            [('Retry-After', 'Wed, 21 Oct 2015 07:28:00 GMT credential-marker')],
        ]:
            headers = Message()
            for name, value in pairs:
                headers[name] = value
            with self.subTest(pairs=pairs), tempfile.TemporaryDirectory(dir=ROOT / 'artifacts') as directory:
                def upstream(request, timeout):
                    raise urllib.error.HTTPError(request.full_url, 403, 'forbidden', headers, None)
                with self.gateway(Path(directory), opener=upstream) as gateway:
                    with self.assertRaises(ValueError):
                        gateway.fetch('/repos/bijux/bijux-iac')
                record = gateway.receipt['requests'][0]
                self.assertEqual(record['failure_reason'], 'forbidden-unclassified')
                self.assertEqual(record['response_headers'], {})

    def test_numeric_retry_after_diagnostics_preserve_the_advertised_backoff(self):
        for value in ('2', '3'):
            with self.subTest(value=value), tempfile.TemporaryDirectory(dir=ROOT / 'artifacts') as directory:
                def upstream(request, timeout):
                    raise urllib.error.HTTPError(request.full_url, 403, 'forbidden', {'Retry-After': value}, None)
                elapsed = [0]
                def wait(seconds): elapsed[0] += seconds
                gateway = self.gateway(Path(directory), opener=upstream)
                gateway.deadline = 180
                with patch('scripts.github.public_reads.time.monotonic', side_effect=lambda: elapsed[0]), \
                        patch('scripts.github.public_reads.time.sleep', side_effect=wait) as sleep:
                    with self.assertRaises(ValueError):
                        gateway.fetch('/repos/bijux/bijux-iac')
                    self.assertEqual(gateway.receipt['upstream_requests'], 3)
                    self.assertEqual(sleep.call_count, 2)
                    sleep.assert_called_with(int(value))
                self.assertTrue(all(row['response_headers'] == {'retry-after': {'seconds': int(value)}}
                                    for row in gateway.receipt['requests']))

    def test_existing_api_uses_explicit_loopback_transport_without_cli_fallback(self):
        from scripts.github.api import gh_api_json, list_rulesets
        with tempfile.TemporaryDirectory(dir=ROOT / 'artifacts') as directory:
            def upstream(request, timeout):
                data = ([{'id': 17, 'name': 'main-branch-protection', 'target': 'branch'}]
                        if '/rulesets?' in request.full_url else {'full_name': 'bijux/bijux-iac'})
                return Response(json.dumps(data).encode())
            with self.gateway(Path(directory), opener=upstream) as gateway, \
                    patch.dict('os.environ', {'BIJUX_GITHUB_READ_URL': gateway.url}), \
                    patch('scripts.github.api.subprocess.check_output', side_effect=AssertionError('CLI fallback forbidden')):
                self.assertEqual(gh_api_json('repos/bijux/bijux-iac')['full_name'], 'bijux/bijux-iac')
                self.assertEqual(list_rulesets('bijux-iac')[0]['id'], 17)

    def test_direct_ruleset_query_is_preserved_and_distinct_from_default_parent_read(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'artifacts') as directory:
            calls = []
            def upstream(request, timeout):
                calls.append(request.full_url)
                return Response(json.dumps({'direct': request.full_url.endswith('?includes_parents=false')}).encode())
            with self.gateway(Path(directory), opener=upstream) as gateway:
                with urllib.request.urlopen(gateway.url + '/repos/bijux/bijux-iac/rulesets/17') as response:
                    self.assertFalse(json.load(response)['direct'])
                with urllib.request.urlopen(gateway.url + '/repos/bijux/bijux-iac/rulesets/17?includes_parents=false') as response:
                    self.assertTrue(json.load(response)['direct'])
            self.assertEqual(len(calls), 2)

    def test_concurrent_duplicate_gets_spend_one_upstream_request(self):
        from concurrent.futures import ThreadPoolExecutor
        import time
        with tempfile.TemporaryDirectory(dir=ROOT / 'artifacts') as directory:
            calls = []
            def upstream(request, timeout):
                calls.append(request.full_url)
                time.sleep(0.02)
                return Response(b'{"id":17}')
            with self.gateway(Path(directory), opener=upstream) as gateway:
                def read(_):
                    status, body = gateway.fetch('/repos/bijux/bijux-iac/rulesets/17')
                    self.assertEqual(status, 200)
                    return json.loads(body)['id']
                with ThreadPoolExecutor(max_workers=8) as executor:
                    self.assertEqual(list(executor.map(read, range(8))), [17] * 8)
            self.assertEqual(len(calls), 1)
            self.assertEqual(gateway.receipt['cache_hits'], 7)

    def test_redirect_response_cannot_become_plan_input(self):
        from scripts.github.public_reads import NoRedirect
        request = urllib.request.Request('https://api.github.com/repos/bijux/bijux-iac')
        self.assertIsNone(NoRedirect().redirect_request(request, None, 302, 'moved', {}, 'https://other.test'))
        with tempfile.TemporaryDirectory(dir=ROOT / 'artifacts') as directory:
            with self.gateway(Path(directory), opener=lambda request, timeout: Response(b'{}', status=302)) as gateway:
                with self.assertRaises(urllib.error.HTTPError):
                    urllib.request.urlopen(gateway.url + '/repos/bijux/bijux-iac')
