"""Current GitLab count omission still requires complete repeated terminal pages."""
import io
import json
import unittest
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

from scripts.publication.history import GitLabHistory, HistoryTransport


class HistoryPaginationTests(unittest.TestCase):
    def reader(self, *, total=None, concealed=False, missing_header=False, changed=False):
        class API:
            NoRedirect = object
            @staticmethod
            def GitLabAPI(*args, **kwargs):return None
        # These fixtures supply only anonymous transport responses; no provider
        # identity, source receipt or writer is qualified by this pagination test.
        reader = object.__new__(GitLabHistory)
        reader.requests = 0;reader.bytes = 0
        import time
        reader.started = time.monotonic();reader.provider = SimpleNamespace(API=API)
        class Response(io.BytesIO):
            status = 200
            def geturl(self):return self.url
        calls = []
        class Opener:
            def open(self, request, timeout):
                page = int(parse_qs(urlsplit(request.full_url).query)['page'][0]);calls.append(page)
                rows = [{'id': 2 if changed and len(calls) > 2 else 1, 'sha': 'a' * 40,
                         'ref': 'main', 'source': 'parent_pipeline'}] if page == 1 or concealed else []
                response = Response(json.dumps(rows).encode());response.url = request.full_url
                response.headers = {'X-Page': str(page), 'X-Per-Page': '100', 'X-Next-Page': ''}
                if total is not None:response.headers['X-Total'] = total
                if missing_header:response.headers.pop('X-Next-Page')
                return response
        reader.opener = HistoryTransport(reader, Opener())
        return reader, calls

    def test_current_countless_response_requires_two_complete_terminal_censuses(self):
        reader, calls = self.reader()
        self.assertEqual(len(reader.pipelines()), 1)
        self.assertEqual(calls, [1, 2, 1, 2])
        self.assertEqual(reader.requests, 4)
        self.assertGreater(reader.bytes, 0)

    def test_any_supplied_total_remains_binding(self):
        reader, _ = self.reader(total='2')
        with self.assertRaisesRegex(ValueError, 'omitted'):
            reader.pipelines()

    def test_hidden_next_page_missing_header_and_changing_members_refuse(self):
        for options in [{'concealed': True}, {'missing_header': True}, {'changed': True}]:
            reader, _ = self.reader(**options)
            with self.subTest(options=options), self.assertRaises(ValueError):
                reader.pipelines()

    def test_nested_provider_pages_share_actual_request_and_byte_budget(self):
        reader, calls = self.reader()
        reader.requests = 99
        with self.assertRaisesRegex(ValueError, 'budget exhausted'):
            reader.pipelines()
        self.assertEqual(calls, [1])
        reader, calls = self.reader();reader.bytes = 64 * 1024 * 1024 - 1
        with self.assertRaisesRegex(ValueError, 'budget exhausted'):
            reader.pipelines()
        self.assertEqual(calls, [1])

    def test_redirect_attempts_and_nested_read1_bytes_are_charged(self):
        from urllib.error import HTTPError
        from urllib.request import Request
        reader, _ = self.reader();calls = []
        class Opener:
            def open(self, request, timeout):
                calls.append(request.full_url)
                if len(calls) == 1:
                    raise HTTPError(request.full_url, 302, 'redirect', {}, None)
                return io.BytesIO(b'payload')
        transport = HistoryTransport(reader, Opener())
        with self.assertRaises(HTTPError):transport.open(Request('https://gitlab.com/initial'))
        with transport.open(Request('https://storage.googleapis.com/final')) as response:
            self.assertEqual(response.read1(7), b'payload')
        self.assertEqual(reader.requests, 2);self.assertEqual(reader.bytes, 7)

    def test_native_job_token_only_reaches_exact_same_project_artifact_origin(self):
        from urllib.request import Request
        reader, _ = self.reader();headers = []
        class Opener:
            def open(self, request, timeout):
                headers.append(dict(request.header_items()))
                return io.BytesIO(b'ordinary response')
        transport = HistoryTransport(reader, Opener(), job_token='controlled-job-token')
        for url in ('https://gitlab.com/api/v4/projects/88949971/jobs/1/artifacts',
                    'https://storage.googleapis.com/archive',
                    'https://gitlab.com/api/v4/projects/88949972/jobs/1/artifacts',
                    'https://gitlab.com/api/v4/projects/88949971/pipelines',
                    'https://gitlab.com/api/v4/projects/88949971/jobs/1/artifacts?other=1'):
            transport.open(Request(url)).close()
        self.assertEqual(headers[0].get('Job-token'), 'controlled-job-token')
        self.assertTrue(all('Job-token' not in row for row in headers[1:]))
