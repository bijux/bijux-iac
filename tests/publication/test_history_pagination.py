"""Current GitLab count omission still requires complete repeated terminal pages."""
import io
import json
import unittest
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

from scripts.publication.history import GitLabHistory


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
        reader.opener = Opener()
        return reader, calls

    def test_current_countless_response_requires_two_complete_terminal_censuses(self):
        reader, calls = self.reader()
        self.assertEqual(len(reader.pipelines()), 1)
        self.assertEqual(calls, [1, 2, 1, 2])

    def test_any_supplied_total_remains_binding(self):
        reader, _ = self.reader(total='2')
        with self.assertRaisesRegex(ValueError, 'omitted'):
            reader.pipelines()

    def test_hidden_next_page_missing_header_and_changing_members_refuse(self):
        for options in [{'concealed': True}, {'missing_header': True}, {'changed': True}]:
            reader, _ = self.reader(**options)
            with self.subTest(options=options), self.assertRaises(ValueError):
                reader.pipelines()
