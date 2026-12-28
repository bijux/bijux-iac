"""Constrain existing authenticated CLI transport; this module supplies no approval."""
import copy
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import time
import urllib.parse

TARGETS = {'bijux/bijux-std': 1212849789, 'bijux/bijux-iac': 1223469411,
           'bijux/bijux-std-qualification': 1513781568,
           'bijux/bijux-iac-qualification': 1513781654}
PROJECTS = {88948041: 'bijux-oss/bijux-std', 88949531: 'bijux/bijux-std',
            88949971: 'bijux-oss/bijux-iac', 88950131: 'bijux/bijux-iac'}
ACTORS = {'github': (222414480, 'bijux'), 'gitlab': (29627979, 'bijux')}
HOSTS = {'github': 'github.com', 'gitlab': 'gitlab.com'}
OVERRIDES = {'GH_TOKEN', 'GITHUB_TOKEN', 'GH_ENTERPRISE_TOKEN', 'GITHUB_ENTERPRISE_TOKEN',
             'GITLAB_TOKEN', 'GLAB_TOKEN', 'GITLAB_ACCESS_TOKEN', 'GITLAB_PRIVATE_TOKEN',
             'OAUTH_TOKEN', 'CI_JOB_TOKEN', 'GH_DEBUG', 'GLAB_DEBUG', 'GLAB_DEBUG_HTTP',
             'GIT_TRACE', 'GIT_TRACE_CURL', 'GIT_CURL_VERBOSE', 'GH_CONFIG_DIR',
             'GLAB_CONFIG_DIR', 'GH_HTTP_UNIX_SOCKET', 'GH_API_HOST', 'GH_API_URL',
             'GH_API_BASE_URL', 'GITHUB_API_URL', 'GITLAB_API_HOST', 'GITLAB_API_PROTOCOL',
             'GITLAB_SKIP_TLS_VERIFY', 'GITLAB_SKIP_TLSVERIFY', 'GH_HOST', 'GITLAB_HOST', 'GLAB_HOST', 'GITLAB_URI', 'GITLAB_URL'}
MAX_JSON = 8 * 1024 * 1024


class TransportError(ValueError):
    def __init__(self, provider, *, status=None, unknown=False):
        super().__init__('Operator transport unavailable; mutation disposition unknown' if unknown
                         else 'Operator transport response unavailable')
        self.provider, self.status, self.unknown = provider, status, unknown


class InvocationBudget:
    """Share actual CLI API invocation and captured-byte accounting across nested reads."""
    def __init__(self,*,execute=subprocess.run,maximum_calls=512,maximum_bytes=64*1024*1024,
                 seconds=300,clock=time.monotonic):
        require(type(maximum_calls) is int and 0<maximum_calls<=512
                and type(maximum_bytes) is int and 0<maximum_bytes<=64*1024*1024
                and type(seconds) is int and 0<seconds<=300,'Finite operator transport budget required')
        self.execute,self.clock=execute,clock;self.started=clock();self.seconds=seconds
        self.maximum_calls,self.maximum_bytes=maximum_calls,maximum_bytes
        self.calls,self.bytes,self.mutations=0,0,0

    def __call__(self,argv,**keywords):
        remaining=self.seconds-(self.clock()-self.started)
        require(remaining>0,'Operator transport elapsed budget exhausted')
        timeout=keywords.get('timeout',remaining)
        require(isinstance(timeout,(int,float)) and not isinstance(timeout,bool) and timeout>0,
                'Finite operator process timeout required')
        keywords['timeout']=min(timeout,remaining)
        api=len(argv)>1 and argv[1]=='api'
        if api:
            require(self.calls<self.maximum_calls,'Operator transport API invocation budget exhausted')
            self.calls+=1
            if '--method' in argv and argv[argv.index('--method')+1]!='GET':self.mutations+=1
        result=self.execute(argv,**keywords)
        self.bytes+=len(result.stdout or b'')+len(result.stderr or b'')
        require(self.bytes<=self.maximum_bytes and self.clock()-self.started<self.seconds,
                'Operator transport captured-byte or elapsed budget exhausted')
        return result

    def observation(self):
        return {'api_invocations':self.calls,'mutation_invocations':self.mutations,
                'captured_bytes':self.bytes,'seconds':round(self.clock()-self.started,3),
                'maximum_api_invocations':self.maximum_calls,'maximum_captured_bytes':self.maximum_bytes,
                'maximum_seconds':self.seconds,'claim':'CLI invocations; not internal HTTP redirect counts'}


def require(value, message):
    if not value:
        raise ValueError(message)


def strict(body):
    require(len(body) <= MAX_JSON, 'Operator JSON response exceeds its bound')
    def pairs(rows):
        value = {}
        for key, item in rows:
            require(key not in value, 'Duplicate operator JSON member')
            value[key] = item
        return value
    def invalid(value):
        raise ValueError('Nonfinite operator JSON')
    try:
        return json.loads(body, object_pairs_hook=pairs, parse_constant=invalid)
    except (UnicodeError, json.JSONDecodeError):
        raise ValueError('Operator JSON response is unavailable') from None


def endpoint(provider, method, path):
    require(provider in HOSTS and method in {'GET', 'PUT', 'PATCH', 'POST', 'DELETE'},
            'Unsupported operator transport')
    require(isinstance(path, str) and len(path) <= 2048
            and re.fullmatch(r'[A-Za-z0-9_./?=&-]+', path) and not path.startswith('/')
            and all(part not in {'.', '..'} for part in path.split('/')),
            'Operator endpoint must be an ordinary relative path')
    parsed = urllib.parse.urlsplit(path)
    require(not parsed.scheme and not parsed.netloc and not parsed.fragment,
            'Operator endpoint may not select another origin')
    query = urllib.parse.parse_qsl(parsed.query, strict_parsing=True)
    require(len(query) == len(dict(query)) and (method == 'GET' or not query),
            'Duplicate or mutation query parameters are forbidden')
    for key, value in query:
        admitted = ((key == 'per_page' and value.isdecimal() and 1 <= int(value) <= 100)
                    or (key == 'page' and value.isdecimal() and 1 <= int(value) <= 10)
                    or (key in {'includes_parents', 'include_retried'} and value in {'true', 'false'})
                    or (key == 'state' and value in {'open', 'closed', 'all'})
                    or (key == 'status' and value in {'created', 'waiting_for_resource', 'preparing',
                        'pending', 'running', 'canceling', 'success', 'failed', 'canceled', 'skipped', 'manual', 'scheduled',
                        'queued', 'in_progress', 'waiting', 'requested'})
                    or (key == 'source' and value in {'push', 'web', 'api', 'schedule',
                        'merge_request_event', 'parent_pipeline'})
                    or (key == 'ref' and value == 'main'))
        require(admitted, 'Operator query parameter is outside the read boundary')
    if parsed.path == 'user':
        require(method == 'GET' and not query, 'Identity reads cannot mutate')
        return
    if provider == 'github':
        match = re.fullmatch(r'repos/(bijux/[^/]+)(?:/(.*))?', parsed.path)
        require(match is not None and match[1] in TARGETS, 'Unadmitted GitHub target')
        suffix = match[2] or ''
        read = (suffix in {'', 'actions/permissions', 'actions/permissions/workflow',
                           'actions/workflows', 'actions/runs', 'actions/policies', 'rulesets', 'rules/branches/main',
                           'branches/main/protection', 'git/ref/heads/main', 'pulls',
                           'collaborators', 'keys', 'installation'}
                or re.fullmatch(r'(?:rulesets|actions/policies)/[1-9][0-9]*', suffix)
                or re.fullmatch(r'actions/workflows/[1-9][0-9]*(?:/runs)?', suffix)
                or re.fullmatch(r'actions/runs/[1-9][0-9]*(?:/jobs)?', suffix)
                or re.fullmatch(r'pulls/[1-9][0-9]*', suffix)
                or re.fullmatch(r'commits/(?:main|[a-f0-9]{40})', suffix)
                or (match[1] in {'bijux/bijux-std-qualification', 'bijux/bijux-iac-qualification'}
                    and suffix in {'git/ref/heads/authority-rehearsal', 'rules/branches/authority-rehearsal'}))
        write = ((method == 'PUT' and (suffix in {'actions/permissions', 'actions/permissions/workflow'}
                   or re.fullmatch(r'actions/workflows/[1-9][0-9]*/(?:disable|enable)', suffix)
                   or re.fullmatch(r'rulesets/[1-9][0-9]*', suffix)))
                 or (method == 'POST' and suffix in {'rulesets', 'actions/policies'})
                 or (method == 'DELETE' and re.fullmatch(r'(?:rulesets|actions/policies)/[1-9][0-9]*', suffix)))
    else:
        match = re.fullmatch(r'projects/([1-9][0-9]*)(?:/(.*))?', parsed.path)
        require(match is not None and int(match[1]) in PROJECTS, 'Unadmitted GitLab target')
        suffix = match[2] or ''
        read = (suffix in {'', 'protected_branches', 'protected_branches/main',
                           'protected_environments', 'protected_environments/publication', 'protected_environments/publication-control',
                           'deploy_keys', 'members/all', 'pipelines', 'pipeline_schedules',
                           'repository/branches/main'}
                or re.fullmatch(r'deploy_keys/[1-9][0-9]*', suffix)
                or re.fullmatch(r'pipelines/[1-9][0-9]*(?:/(?:jobs|bridges))?', suffix))
        write = ((method == 'PATCH' and suffix == 'protected_branches/main')
                 or (method == 'PUT' and (suffix in {'', 'protected_environments/publication', 'protected_environments/publication-control'}
                     or re.fullmatch(r'deploy_keys/[1-9][0-9]*', suffix))))
    require(bool(read if method == 'GET' else write), 'Endpoint is outside the operator boundary')


def body_allowed(provider, method, path, body):
    require(isinstance(body, dict), 'Mutation needs an explicit JSON object')
    if provider == 'github':
        if path.endswith('/actions/permissions'):
            require(set(body) == {'enabled'} and type(body['enabled']) is bool,
                    'Only reviewed execution activation may change')
        elif path.endswith('/actions/permissions/workflow'):
            require(body == {'default_workflow_permissions': 'read',
                             'can_approve_pull_request_reviews': False},
                    'Workflow rights may only narrow to read-only')
        elif re.search(r'/actions/workflows/[0-9]+/(enable|disable)$', path) or method == 'DELETE':
            require(body == {}, 'This mutation has no body parameters')
        else:
            require(bool(body) and set(body) <= {'name', 'target', 'enforcement', 'bypass_actors',
                                               'conditions', 'rules'}, 'Unowned ruleset mutation field')
    elif '/deploy_keys/' in path:
        require(set(body) == {'can_push'} and type(body['can_push']) is bool,
                'Only retained deploy-key write permission may change')
    elif path.endswith('/protected_branches/main'):
        require(bool(body) and set(body) <= {'allowed_to_merge', 'allowed_to_push'},
                'Only retained branch access rows may change')
    elif path.endswith(('/protected_environments/publication', '/protected_environments/publication-control')):
        require(set(body) == {'deploy_access_levels'}, 'Only retained deployment grants may change')
    else:
        require(bool(body) and set(body) <= {'builds_access_level', 'jobs_enabled',
                    'shared_runners_enabled', 'group_runners_enabled', 'auto_devops_enabled'},
                'Unowned project mutation field')
    encoded = json.dumps(body, allow_nan=False, separators=(',', ':')).encode()
    require(len(encoded) <= 1024 * 1024, 'Operator mutation exceeds its bound')
    return encoded


def response(provider, output, request_path):
    """Discard unrelated headers and expose only validated pagination metadata."""
    separator = b'\r\n\r\n' if b'\r\n\r\n' in output else b'\n\n'
    require(separator in output, 'HTTP response envelope is unavailable')
    head, body = output.split(separator, 1)
    require(len(head) <= 64 * 1024, 'Operator response headers exceed their bound')
    lines = head.decode('ascii').splitlines()
    status = re.fullmatch(r'HTTP/[0-9.]+ ([1-5][0-9]{2})(?: [^\r\n]*)?', lines[0])
    require(status is not None and 200 <= int(status[1]) < 300,
            'Successful HTTP response status is unavailable')
    headers = {}
    allowed = ({'link'} if provider == 'github' else
               {'x-total', 'x-total-pages', 'x-page', 'x-per-page', 'x-next-page', 'x-prev-page'})
    for line in lines[1:]:
        require(':' in line and not line.startswith((' ', '\t')), 'Malformed HTTP response header')
        key, value = line.split(':', 1)
        key, value = key.lower(), value.strip()
        if key not in allowed:
            continue
        require(key not in headers, 'Ambiguous pagination response header')
        if provider == 'github':
            links = []
            for entry in value.split(','):
                match = re.fullmatch(r'\s*<([^<>]+)>;\s*rel="(next|prev|first|last)"\s*', entry)
                require(match is not None, 'Malformed pagination link')
                url = urllib.parse.urlsplit(match[1])
                require(url.scheme == 'https' and url.netloc == 'api.github.com'
                        and not url.fragment and len(match[1]) <= 2048,
                        'Pagination link leaves the fixed provider origin')
                original = urllib.parse.urlsplit(request_path)
                expected = original.path
                actual = url.path.lstrip('/')
                request_repo = re.fullmatch(r'repos/(bijux/[^/]+)(?:/(.*))?', expected)
                if request_repo is not None:
                    alias = 'repositories/' + str(TARGETS[request_repo[1]])
                    alias += '/' + request_repo[2] if request_repo[2] else ''
                else:
                    alias = expected
                require(actual in {expected, alias}, 'Pagination link changes the requested collection')
                normalized = expected + ('?' + url.query if url.query else '')
                endpoint(provider, 'GET', normalized)
                before = dict(urllib.parse.parse_qsl(original.query, strict_parsing=True))
                after = dict(urllib.parse.parse_qsl(url.query, strict_parsing=True))
                require({k: v for k, v in before.items() if k not in {'page', 'per_page'}} ==
                        {k: v for k, v in after.items() if k not in {'page', 'per_page'}},
                        'Pagination link changes requested filters')
                require(after.get('per_page', before.get('per_page', '30')) == before.get('per_page', '30'),
                        'Pagination link changes requested page size')
                require(match[2] not in {item['relation'] for item in links},
                        'Duplicate pagination link relation')
                links.append({'relation': match[2], 'page': int(after.get('page', '1')),
                              'per_page': int(before.get('per_page', '30'))})
            headers[key] = links
        else:
            require(value == '' or re.fullmatch(r'[0-9]{1,10}', value),
                    'Malformed pagination count')
            headers[key] = int(value) if value else None
    return {'status': int(status[1]), 'pagination': headers,
            'body': strict(body) if body.strip() else None}


class Broker:
    def __init__(self, pins, *, write_enabled=False, execute=subprocess.run, environment=None):
        require(type(write_enabled) is bool and isinstance(pins, dict) and set(pins) == set(HOSTS),
                'Exact broker pins and explicit mode required')
        self.pins, self.write_enabled, self.execute = copy.deepcopy(pins), write_enabled, execute
        self.mutation_guard = None
        self.environment = dict(os.environ if environment is None else environment)
        self.check_environment()
        for provider in HOSTS:
            self.check_binary(provider)
            result = self.invoke(provider, ['--version'], mutation=False)
            require(re.search(r'(?<![0-9.])' + re.escape(pins[provider]['version']) + r'(?![0-9.])',
                              result.decode('utf-8', errors='strict')) is not None,
                    'Pinned operator version differs')

    def check_environment(self):
        require(not any(self.environment.get(key) for key in OVERRIDES),
                'Credential, host, configuration or debug overrides are forbidden')

    def check_binary(self, provider):
        pin = self.pins[provider]
        require(isinstance(pin, dict) and set(pin) == {'path', 'sha256', 'version'}
                and isinstance(pin['path'], str) and isinstance(pin['sha256'], str)
                and re.fullmatch('[a-f0-9]{64}', pin['sha256'])
                and isinstance(pin['version'], str) and re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', pin['version']),
                'Exact executable identity is unavailable')
        path = Path(pin['path'])
        require(path.is_absolute() and path.resolve() == path and path.is_file()
                and stat.S_ISREG(path.stat().st_mode) and os.access(path, os.X_OK),
                'Operator broker must be an ordinary absolute executable')
        with path.open('rb') as stream:
            require(hashlib.file_digest(stream, 'sha256').hexdigest() == pin['sha256'],
                    'Operator executable bytes changed')

    def invoke(self, provider, arguments, *, mutation, body=None):
        self.check_environment()
        self.check_binary(provider)
        try:
            result = self.execute([self.pins[provider]['path'], *arguments], input=body,
                                  env=self.environment, capture_output=True, timeout=30, check=False)
        except (OSError, subprocess.TimeoutExpired):
            raise TransportError(provider, unknown=mutation) from None
        if result.returncode:
            # Retain only the numeric status. Raw CLI output may contain private
            # responses and must never be surfaced as an exception or receipt.
            matches = re.findall(rb'HTTP[ /]([1-5][0-9]{2})(?![0-9])', result.stderr or b'')
            status = int(matches[-1]) if matches else None
            raise TransportError(provider, status=status, unknown=mutation) from None
        if len(result.stdout) > MAX_JSON:
            raise TransportError(provider, unknown=mutation)
        return result.stdout

    def check_origin(self, provider):
        # Explicit --hostname still respects these CLI host settings. Inspect
        # only nonsecret keys before using authenticated API transport.
        keys = ({'api_host': {'', 'api.github.com'}, 'http_unix_socket': {''}}
                if provider == 'github' else
                {'api_host': {'', 'gitlab.com'}, 'api_protocol': {'', 'https'},
                 'skip_tls_verify': {'', 'false'}})
        for key, allowed in keys.items():
            output = self.invoke(provider, ['config', 'get', key, '--host', HOSTS[provider]],
                                 mutation=False)
            require(output.decode('ascii').strip() in allowed,
                    'CLI configuration changes the fixed verified API origin')

    def response(self, provider, method, path, body=None):
        endpoint(provider, method, path)
        mutation = method != 'GET'
        require(not mutation or self.write_enabled, 'Operator transport is read-only')
        encoded = body_allowed(provider, method, path, body) if mutation else None
        if mutation:
            self.identity(provider)
            self.target_identity(provider, path)
        self.check_origin(provider)
        arguments = ['api', '--hostname', HOSTS[provider], '--method', method, '--include']
        if provider == 'github' and '/actions/policies' in path:
            arguments += ['-H', 'X-GitHub-Api-Version: 2026-03-10']
        arguments.append(path)
        if mutation:
            arguments += ['--input', '-']
            if self.mutation_guard is not None:
                require(callable(self.mutation_guard) and self.mutation_guard() is True,
                        'Final operator decision is unavailable or expired')
        output = self.invoke(provider, arguments, mutation=mutation, body=encoded)
        try:
            return response(provider, output, path)
        except (ValueError, UnicodeError):
            raise TransportError(provider, unknown=mutation) from None

    def request(self, provider, method, path, body=None):
        return self.response(provider, method, path, body)['body']

    def read(self, provider, path):
        return self.request(provider, 'GET', path)

    def read_response(self, provider, path):
        return self.response(provider, 'GET', path)

    def identity(self, provider):
        observed = self.read(provider, 'user')
        identifier, login = ACTORS[provider]
        require(isinstance(observed, dict) and type(observed.get('id')) is int
                and observed['id'] == identifier
                and observed.get('login' if provider == 'github' else 'username') == login,
                'Authenticated operator identity changed')
        return {'id': identifier, 'login': login}

    def target_identity(self, provider, path):
        if provider == 'github':
            match = re.match(r'repos/(bijux/[^/]+)', path)
            name = match[1]
            observed = self.read(provider, 'repos/' + name)
            expected_id, field, expected_path = TARGETS[name], 'full_name', name
        else:
            match = re.match(r'projects/([1-9][0-9]*)', path)
            expected_id = int(match[1])
            observed = self.read(provider, 'projects/' + str(expected_id))
            field, expected_path = 'path_with_namespace', PROJECTS[expected_id]
        require(isinstance(observed, dict) and type(observed.get('id')) is int
                and observed['id'] == expected_id and observed.get(field) == expected_path
                and observed.get('default_branch') == 'main', 'Operator target identity changed')

    def write(self, provider, method, path, body):
        require(method != 'GET', 'Mutation transport needs an explicit method')
        return self.request(provider, method, path, body)
