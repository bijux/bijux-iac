"""One bounded public GitHub snapshot shared by credential-free child readers."""
from __future__ import annotations

import copy
import hashlib
from email.utils import format_datetime, parsedate_to_datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from scripts.io.json import strict_json


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, message, headers, newurl):
        return None


def http_failure(status: int, headers) -> dict:
    """Describe a refusal using only validated public quota and retry metadata."""
    allowed = {'x-ratelimit-limit', 'x-ratelimit-remaining', 'x-ratelimit-used',
               'x-ratelimit-reset', 'x-ratelimit-resource', 'retry-after'}
    values = {}
    for name, value in headers.items():
        if isinstance(name, str) and name.lower() in allowed:
            values.setdefault(name.lower(), []).append(value)
    safe = {}
    for name, members in values.items():
        if len(members) != 1 or not isinstance(members[0], str):
            continue
        if not members[0].isascii() or '\r' in members[0] or '\n' in members[0]:
            continue
        value = members[0].strip()
        if name == 'x-ratelimit-resource':
            if value == 'core':
                safe[name] = value
        elif re.fullmatch(r'[0-9]{1,12}', value):
            safe[name] = {'seconds': int(value)} if name == 'retry-after' else int(value)
        elif name == 'retry-after' and re.fullmatch(r'[A-Za-z0-9,: +\-]{1,80}', value):
            try:
                date = parsedate_to_datetime(value)
                stamp = int(date.timestamp()) if date.tzinfo is not None else -1
                if 0 <= stamp < 10 ** 12 and format_datetime(date, usegmt=True) == value:
                    safe[name] = {'at_unix': stamp}
            except (ValueError, TypeError, OverflowError):
                pass
    if status in {403, 429} and safe.get('x-ratelimit-remaining') == 0:
        reason = 'rate-limit-exhausted'
    elif status in {403, 429} and 'retry-after' in safe:
        reason = 'retry-after-response'
    elif status == 403:
        reason = 'forbidden-unclassified'
    elif status == 429:
        reason = 'rate-limit-response'
    elif status in {500, 502, 503, 504}:
        reason = 'upstream-server-error'
    else:
        reason = 'http-refusal'
    return {'status': status, 'failure_reason': reason, 'response_headers': safe}


def retry_delay(failure: dict, now: float) -> float | None:
    """Use validated provider boundaries; an exhausted unknown quota cannot retry."""
    status, headers = failure['status'], failure['response_headers']
    advertised = headers.get('retry-after')
    delay = None if advertised is None else (
        advertised['seconds'] if 'seconds' in advertised else max(0, advertised['at_unix'] - now))
    if status in {403, 429} and headers.get('x-ratelimit-remaining') == 0:
        reset = headers.get('x-ratelimit-reset')
        if reset is not None:
            delay = max(delay or 0, reset - now, 0)
        if delay is None:
            return None
    if status == 403:
        return delay
    if status in {429, 500, 502, 503, 504}:
        return 1 if delay is None else delay
    return None


class ReadGateway:
    """Serve only accepted repository reads; retain a receipt, never credentials."""
    def __init__(self, repositories: set[str], evidence_path: Path, *, opener=None,
                 request_limit: int = 45, max_seconds: int = 180,
                 authentication: str = 'anonymous', token: str | None = None,
                 shutdown_timeout: float = 2.0):
        if authentication not in {'anonymous', 'native-job-token-public-read'}:
            raise ValueError('unsupported explicit public read authentication')
        if authentication == 'anonymous' and token is not None:
            raise ValueError('anonymous reads cannot accept a credential')
        if authentication != 'anonymous' and (not isinstance(token, str) or not token
                or not token.isascii() or any(ord(char) <= 32 or ord(char) == 127 for char in token)):
            raise ValueError('explicit native read-only job token is unavailable')
        if not isinstance(shutdown_timeout, (int, float)) or not 0 <= shutdown_timeout <= 10:
            raise ValueError('shutdown timeout must be bounded between zero and ten seconds')
        self.authentication, self.token = authentication, token
        self.repositories = repositories
        self.evidence_path = evidence_path
        self.opener = opener or urllib.request.build_opener(
            urllib.request.ProxyHandler({}), NoRedirect()).open
        self.request_limit = request_limit
        self.max_seconds = max_seconds
        self.cache: dict[str, tuple[int, bytes]] = {}
        self.not_before = 0.0
        self.retry_at_unix = None
        self.quota_retry_unknown = False
        self.lock = threading.Lock()
        self.condition = threading.Condition()
        self.shutdown_timeout = shutdown_timeout
        self.closing = False
        self.sealed = False
        self.handlers = 0
        self.pending: dict[int, str] = {}
        self.next_attempt = 0
        self.receipt = {'version': 1 if authentication == 'anonymous' else 2,
                        'authentication': authentication, 'remote_writes': False,
                        'request_limit': request_limit, 'max_seconds': max_seconds,
                        'upstream_requests': 0, 'cache_hits': 0, 'failures': 0, 'requests': [], 'refusals': []}

    def begin_attempt(self, route: str) -> int:
        with self.condition:
            if self.closing:
                if not self.sealed:
                    self.receipt['refusals'].append({'failure_reason': 'snapshot-closing'})
                raise ValueError('public read snapshot is closing')
            self.next_attempt += 1
            self.pending[self.next_attempt] = route
            self.receipt['upstream_requests'] += 1
            return self.next_attempt

    def finish_attempt(self, attempt: int, record: dict) -> None:
        with self.condition:
            if attempt in self.pending:
                del self.pending[attempt]
                if not self.sealed:
                    self.receipt['requests'].append(record)
                self.condition.notify_all()

    def count(self, field: str) -> None:
        with self.condition:
            if not self.sealed:
                self.receipt[field] += 1

    def reject(self, reason: str) -> None:
        """Record a local refusal without retaining a caller-controlled route."""
        with self.condition:
            if not self.sealed:
                self.receipt['refusals'].append({'failure_reason': reason})

    def route(self, target: str) -> str:
        parsed = urllib.parse.urlsplit(target)
        if parsed.scheme or parsed.netloc or parsed.fragment or '%' in parsed.path:
            raise ValueError('absolute, escaped and fragmented routes are forbidden')
        path = parsed.path
        if path.startswith('/api/v3/'):
            path = path[len('/api/v3'):]
        pairs = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True, strict_parsing=True) if parsed.query else []
        query = dict(pairs)
        if len(query) != len(pairs):
            raise ValueError('duplicate query members are forbidden')
        if path == '/orgs/bijux' and not query:
            return path
        match = re.fullmatch(r'/repos/bijux/([^/]+)(/rulesets(?:/[1-9][0-9]*)?)?', path)
        if not match or match[1] not in self.repositories:
            raise ValueError('route is outside the accepted read-only inventory')
        suffix = match[2] or ''
        if suffix == '/rulesets':
            if set(query) - {'per_page', 'page'}:
                raise ValueError('ruleset-list query is not allowlisted')
            for key, value in query.items():
                if not value.isascii() or not value.isdecimal() or not 1 <= int(value) <= (100 if key == 'per_page' else 10):
                    raise ValueError('ruleset pagination is outside its bound')
                query[key] = str(int(value))
            query.setdefault('per_page', '100')
            query.setdefault('page', '1')
        elif suffix.startswith('/rulesets/'):
            if query and query != {'includes_parents': 'false'}:
                raise ValueError('only direct ruleset detail reads are permitted')
        elif query:
            raise ValueError('repository metadata query is not allowlisted')
        return path + ('?' + urllib.parse.urlencode(sorted(query.items())) if query else '')

    def fetch(self, route: str) -> tuple[int, bytes]:
        try:
            return self._fetch(route)
        except Exception:
            self.count('failures')
            raise

    def _fetch(self, route: str) -> tuple[int, bytes]:
        try:
            route = self.route(route)
        except (ValueError, TypeError):
            self.reject('request-refused')
            raise ValueError('public read route is not admitted') from None
        with self.lock:
            with self.condition:
                if self.closing:
                    if not self.sealed:
                        self.receipt['refusals'].append({'failure_reason': 'snapshot-closing'})
                    raise ValueError('public read snapshot is closing')
            if time.monotonic() >= self.deadline:
                self.reject('time-budget-exhausted')
                raise ValueError('public read snapshot exceeded its time budget')
            if route in self.cache:
                self.count('cache_hits')
                return self.cache[route]
            for attempt in range(3):
                now = time.monotonic()
                remaining = self.deadline - now
                if self.receipt['upstream_requests'] >= self.request_limit or remaining <= 0:
                    self.reject('request-or-time-budget-exhausted')
                    raise ValueError('public read request/time budget exhausted')
                if self.quota_retry_unknown:
                    self.reject('quota-retry-unknown')
                    raise ValueError('public GitHub GET refused; exhausted quota retry time is unknown; '
                                     'authentication fallback is forbidden')
                if now < self.not_before:
                    self.reject('retry-deferred')
                    raise ValueError(f'public GitHub GET deferred until {self.retry_at_unix}; '
                                     'authentication fallback is forbidden')
                request = urllib.request.Request('https://api.github.com' + route, headers={
                    'Accept': 'application/vnd.github+json', 'User-Agent': 'bijux-iac-read-plan',
                    'X-GitHub-Api-Version': '2022-11-28'})
                if self.token is not None:
                    request.add_header('Authorization', 'Bearer ' + self.token)
                attempt_id = self.begin_attempt(route)
                status, body, headers = 0, b'', {}
                try:
                    with self.opener(request, timeout=min(20, remaining)) as response:
                        status, headers = response.status, response.headers
                        body = response.read(1024 * 1024 + 1)
                except urllib.error.HTTPError as error:
                    status, headers = error.code, error.headers or {}
                    if status == 404 and route == '/orgs/bijux':
                        try:
                            body = error.read(1024 * 1024 + 1)
                        except (TimeoutError, OSError, urllib.error.URLError) as read_error:
                            reason = 'timeout' if isinstance(read_error, TimeoutError) or isinstance(getattr(read_error, 'reason', None), TimeoutError) else 'transport-error'
                            self.finish_attempt(attempt_id, {'path': route, 'status': status,
                                                            'failure_reason': reason,
                                                            'response_headers': http_failure(status, headers)['response_headers']})
                            raise ValueError('public GitHub GET could not complete') from None
                        finally:
                            error.close()
                    else:
                        error.close()
                        failure = {'path': route, **http_failure(status, headers)}
                        now, wall = time.monotonic(), time.time()
                        delay = retry_delay(failure, wall)
                        if delay is not None:
                            self.not_before = max(self.not_before, now + delay)
                            self.retry_at_unix = wall + delay
                            disposition = ('exhausted' if attempt == 2 or
                                self.receipt['upstream_requests'] >= self.request_limit else
                                'deferred' if self.not_before >= self.deadline else 'retry')
                            failure['retry'] = {'disposition': disposition, 'delay_seconds': delay,
                                               'earliest_at_unix': self.retry_at_unix}
                        elif failure['failure_reason'] == 'rate-limit-exhausted':
                            self.quota_retry_unknown = True
                            failure['retry'] = {'disposition': 'refused', 'delay_seconds': None,
                                               'earliest_at_unix': None}
                        self.finish_attempt(attempt_id, failure)
                        if delay is not None and disposition == 'retry':
                            if delay: time.sleep(delay)
                            continue
                        if delay is not None and disposition == 'deferred':
                            raise ValueError('public GitHub GET deferred beyond its remaining operation budget; '
                                             'authentication fallback is forbidden') from None
                        raise ValueError(f'public GitHub GET failed ({status}); authentication fallback is forbidden') from None
                except (TimeoutError, OSError, urllib.error.URLError) as error:
                    reason = 'timeout' if isinstance(error, TimeoutError) or isinstance(getattr(error, 'reason', None), TimeoutError) else 'transport-error'
                    self.finish_attempt(attempt_id, {'path': route, 'status': None,
                                                    'failure_reason': reason, 'response_headers': {}})
                    raise ValueError('public GitHub GET could not complete') from None
                except Exception:
                    self.finish_attempt(attempt_id, {'path': route, 'status': None,
                                                    'failure_reason': 'transport-error', 'response_headers': {}})
                    raise ValueError('public GitHub GET could not complete') from None
                quota = http_failure(status, headers)['response_headers']
                if status not in {200, 404} or len(body) > 1024 * 1024:
                    reason = 'oversized-response' if len(body) > 1024 * 1024 else 'unexpected-status'
                    self.finish_attempt(attempt_id, {'path': route, 'status': status,
                                                    'failure_reason': reason, 'response_headers': quota})
                    raise ValueError('unexpected response status or oversized public JSON')
                try:
                    value = strict_json(body)
                except (ValueError, UnicodeError):
                    self.finish_attempt(attempt_id, {'path': route, 'status': status,
                                                    'failure_reason': 'invalid-json', 'response_headers': quota})
                    raise ValueError('public GitHub GET returned invalid JSON') from None
                if self.token is not None and re.fullmatch(r'/repos/bijux/[^/?]+', route):
                    if (not isinstance(value, dict) or value.get('private') is not False
                            or value.get('full_name') != route[len('/repos/'):]):
                        self.finish_attempt(attempt_id, {'path': route, 'status': status,
                                                        'failure_reason': 'public-identity-unverified', 'response_headers': quota})
                        raise ValueError('native public read requires an observed public repository')
                self.finish_attempt(attempt_id, {'path': route, 'status': status,
                                                'sha256': hashlib.sha256(body).hexdigest(),
                                                'bytes': len(body),
                                                'response_headers': quota,
                                                'rate_limit_remaining': (str(quota['x-ratelimit-remaining'])
                                                    if 'x-ratelimit-remaining' in quota else None)})
                self.cache[route] = status, body
                return status, body
            raise ValueError('public GitHub retry budget exhausted')

    def __enter__(self):
        gateway = self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                try:
                    try:
                        if any(self.headers.get(key) for key in ('Authorization', 'Proxy-Authorization', 'Cookie')):
                            raise ValueError('credentials are forbidden at the child read gateway')
                        route = gateway.route(self.path)
                    except ValueError:
                        gateway.reject('request-refused')
                        gateway.count('failures')
                        raise
                    status, body = gateway.fetch(route)
                except (ValueError, OSError, urllib.error.URLError) as error:
                    status, body = 502, json.dumps({'message': str(error)}).encode()
                self.send_response(status)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def denied(self):
                gateway.count('failures')
                gateway.reject('method-refused')
                self.send_error(405, 'public governance planning permits GET only')

            do_POST = do_PUT = do_PATCH = do_DELETE = do_CONNECT = do_HEAD = do_OPTIONS = denied

        class TrackedServer(ThreadingHTTPServer):
            def process_request(self, request, client_address):
                with gateway.condition:
                    if gateway.closing:
                        self.shutdown_request(request)
                        return
                    gateway.handlers += 1
                try:
                    super().process_request(request, client_address)
                except BaseException:
                    with gateway.condition:
                        gateway.handlers -= 1
                        gateway.condition.notify_all()
                    raise

            def process_request_thread(self, request, client_address):
                try:
                    super().process_request_thread(request, client_address)
                finally:
                    with gateway.condition:
                        gateway.handlers -= 1
                        gateway.condition.notify_all()

        self.server = TrackedServer(('127.0.0.1', 0), Handler)
        self.deadline = time.monotonic() + self.max_seconds
        self.url = f'http://127.0.0.1:{self.server.server_port}/api/v3'
        self.thread = threading.Thread(target=lambda: self.server.serve_forever(poll_interval=0.05), daemon=True)
        self.thread.start()
        return self

    def __exit__(self, *args):
        with self.condition:
            self.closing = True
        self.server.shutdown()
        self.thread.join()
        self.server.server_close()
        deadline = time.monotonic() + self.shutdown_timeout
        with self.condition:
            while self.handlers or self.pending:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                self.condition.wait(remaining)
            incomplete = len(self.pending)
            active_handlers = self.handlers
            for route in self.pending.values():
                self.receipt['requests'].append({'path': route, 'status': None,
                                                 'failure_reason': 'incomplete', 'response_headers': {}})
            self.receipt['complete'] = not (incomplete or active_handlers)
            self.receipt['incomplete_attempts'] = incomplete
            self.receipt['incomplete_handlers'] = active_handlers
            if not self.receipt['complete']:
                self.receipt['failures'] += 1
            self.sealed = True
            self.receipt = copy.deepcopy(self.receipt)
        self.evidence_path.parent.mkdir(parents=True, exist_ok=True)
        self.evidence_path.write_text(json.dumps(self.receipt, indent=2, sort_keys=True) + '\n')
