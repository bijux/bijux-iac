"""Complete and bounded accounting for the public planning gateway."""
from __future__ import annotations

from io import BytesIO
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request

from scripts.github.public_reads import ReadGateway
from scripts.inventory.repositories import ROOT
from tests.github.test_public_reads import Response


class PublicReadReceiptTests(unittest.TestCase):
    def test_equivalent_pagination_uses_one_cache_key_and_other_pages_remain_distinct(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'artifacts') as directory:
            calls = []
            def upstream(request, timeout):
                calls.append(request.full_url)
                return Response(b'[]')
            with ReadGateway({'bijux-iac'}, Path(directory) / 'reads.json', opener=upstream) as gateway:
                for query in ('page=01&per_page=0100', 'per_page=100&page=1', 'page=2'):
                    with urllib.request.urlopen(gateway.url + '/repos/bijux/bijux-iac/rulesets?' + query) as response:
                        self.assertEqual(json.load(response), [])
            self.assertEqual(len(calls), 2)
            self.assertIn('page=1&per_page=100', calls[0])
            self.assertIn('page=2&per_page=100', calls[1])
            self.assertEqual(gateway.receipt['cache_hits'], 1)

    def test_failures_have_one_sanitized_typed_disposition_per_upstream_attempt(self):
        cases = [
            (lambda request, timeout: Response(b'{bad', headers={'X-RateLimit-Remaining': '4'}), 'invalid-json', 200),
            (lambda request, timeout: Response(b'x' * (1024 * 1024 + 1), headers={'X-RateLimit-Remaining': '4'}), 'oversized-response', 200),
            (lambda request, timeout: (_ for _ in ()).throw(TimeoutError('credential-marker')), 'timeout', None),
            (lambda request, timeout: (_ for _ in ()).throw(urllib.error.URLError('credential-marker')), 'transport-error', None),
            (lambda request, timeout: Response(b'{}', status=302, headers={'X-RateLimit-Remaining': '4'}), 'unexpected-status', 302),
            (lambda request, timeout: (_ for _ in ()).throw(urllib.error.HTTPError(request.full_url, 403, 'credential-marker', {'X-RateLimit-Remaining': '4'}, BytesIO(b'secret-body'))), 'forbidden-unclassified', 403),
        ]
        for opener, reason, status in cases:
            with self.subTest(reason=reason), tempfile.TemporaryDirectory(dir=ROOT / 'artifacts') as directory:
                path = Path(directory) / 'reads.json'
                with ReadGateway({'bijux-iac'}, path, opener=opener) as gateway:
                    with self.assertRaises(urllib.error.HTTPError) as refused:
                        urllib.request.urlopen(gateway.url + '/repos/bijux/bijux-iac')
                    refused.exception.close()
                receipt = json.loads(path.read_text())
                self.assertTrue(receipt['complete'])
                self.assertEqual(receipt['upstream_requests'], 1)
                self.assertEqual(len(receipt['requests']), 1)
                row = receipt['requests'][0]
                self.assertEqual(row['status'], status)
                self.assertEqual(row['failure_reason'], reason)
                self.assertIsInstance(row['response_headers'], dict)
                if status is not None:
                    self.assertEqual(row['response_headers']['x-ratelimit-remaining'], 4)
                self.assertNotIn('credential-marker', path.read_text())
                self.assertNotIn('secret-body', path.read_text())

    def test_shutdown_marks_a_paused_handler_incomplete_and_freezes_receipt(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'artifacts') as directory:
            started, release = threading.Event(), threading.Event()
            def upstream(request, timeout):
                started.set()
                release.wait(5)
                return Response(b'{}')
            path = Path(directory) / 'reads.json'
            gateway = ReadGateway({'bijux-iac'}, path, opener=upstream, shutdown_timeout=0.1)
            def read():
                try:
                    urllib.request.urlopen(gateway.url + '/repos/bijux/bijux-iac', timeout=3).close()
                except (OSError, urllib.error.URLError):
                    pass
            with gateway:
                worker = threading.Thread(target=read, daemon=True)
                worker.start()
                self.assertTrue(started.wait(2))
                before = time.monotonic()
            self.assertLess(time.monotonic() - before, 1.5)
            original = path.read_bytes()
            receipt = json.loads(original)
            self.assertFalse(receipt['complete'])
            self.assertGreater(receipt['failures'], 0)
            self.assertEqual(receipt['incomplete_attempts'], 1)
            self.assertEqual(receipt['requests'][0]['failure_reason'], 'incomplete')
            release.set()
            worker.join(2)
            self.assertEqual(path.read_bytes(), original)
            self.assertEqual(gateway.receipt, receipt)
            with self.assertRaises(ValueError):
                gateway.fetch('/repos/bijux/bijux-iac')
            self.assertEqual(gateway.receipt, receipt)

    def test_rejected_route_is_recorded_without_sensitive_caller_input(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'artifacts') as directory:
            path = Path(directory) / 'reads.json'
            with ReadGateway({'bijux-iac'}, path, opener=lambda request, timeout: Response()) as gateway:
                with self.assertRaises(urllib.error.HTTPError) as refused:
                    urllib.request.urlopen(gateway.url + '/repos/bijux/bijux-iac/rulesets?access_token=credential-marker')
                refused.exception.close()
            receipt = json.loads(path.read_text())
            self.assertEqual(receipt['upstream_requests'], 0)
            self.assertEqual(receipt['refusals'], [{'failure_reason': 'request-refused'}])
            self.assertNotIn('credential-marker', path.read_text())

    def test_direct_fetch_failure_cannot_be_reported_as_a_successful_snapshot(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'artifacts') as directory:
            path = Path(directory) / 'reads.json'
            with ReadGateway({'bijux-iac'}, path, opener=lambda request, timeout: Response(b'bad')) as gateway:
                with self.assertRaises(ValueError):
                    gateway.fetch('/repos/bijux/bijux-iac')
            receipt = json.loads(path.read_text())
            self.assertTrue(receipt['complete'])
            self.assertEqual(receipt['failures'], 1)
            self.assertEqual(receipt['requests'][0]['failure_reason'], 'invalid-json')

    def test_shutdown_waits_for_a_handler_that_completes_within_the_bound(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'artifacts') as directory:
            started, release = threading.Event(), threading.Event()
            def upstream(request, timeout):
                started.set()
                release.wait(2)
                return Response(b'{}')
            path = Path(directory) / 'reads.json'
            gateway = ReadGateway({'bijux-iac'}, path, opener=upstream, shutdown_timeout=1)
            with gateway:
                worker = threading.Thread(target=lambda: urllib.request.urlopen(
                    gateway.url + '/repos/bijux/bijux-iac', timeout=2).close(), daemon=True)
                worker.start()
                self.assertTrue(started.wait(2))
                timer = threading.Timer(0.1, release.set)
                timer.start()
            timer.join()
            worker.join(1)
            receipt = json.loads(path.read_text())
            self.assertTrue(receipt['complete'])
            self.assertEqual(receipt['incomplete_attempts'], 0)
            self.assertEqual(receipt['failures'], 0)
            self.assertEqual(receipt['requests'][0]['status'], 200)


if __name__ == '__main__':
    unittest.main()
