"""Observe old writers as disabled and drained before GitHub control."""
import os
import time
from urllib.request import ProxyHandler, Request, build_opener

from scripts.io.json import strict_json
from scripts.publication.credentials import require
from scripts.publication.native import NoRedirect


PROJECTS = ((88948041, 'bijux-oss/bijux-std'), (88949971, 'bijux-oss/bijux-iac'),
            (88949531, 'bijux/bijux-std'), (88950131, 'bijux/bijux-iac'))


def observe_archived_sources(read):
    """Retain repeated archival custody without qualifying execution history.

    The supplied authenticated transport owns its response and deadline bounds.
    These sixteen fixed reads establish only project identity, archival state,
    disabled CI and retained main. Disabled feature APIs are never empty censuses.
    """
    def capture():
        result = []
        for identifier, name in PROJECTS:
            prefix = '/projects/' + str(identifier)
            project = read(prefix)
            require(isinstance(project, dict) and type(project.get('id')) is int
                    and project['id'] == identifier and project.get('path_with_namespace') == name
                    and project.get('default_branch') == 'main' and project.get('visibility') == 'public'
                    and project.get('archived') is True and project.get('builds_access_level') == 'disabled',
                    'Archived source identity or disabled CI custody is unavailable')
            branch = read(prefix + '/repository/branches/main')
            require(isinstance(branch, dict) and branch.get('name') == 'main'
                    and branch.get('protected') is True and isinstance(branch.get('commit'), dict),
                    'Archived source protected main custody is unavailable')
            revision = branch['commit'].get('id')
            require(isinstance(revision, str) and len(revision) == 40
                    and all(character in '0123456789abcdef' for character in revision),
                    'Archived source main requires its exact immutable revision')
            result.append({'project_id': identifier, 'project_path': name, 'archived': True,
                           'ci_execution': 'disabled', 'main_commit': revision})
        return result

    initial = capture()
    current = capture()
    require(initial == current, 'Archived source custody changed during its repeated census')
    return {'status': 'observed-archived', 'projects': current, 'requests': 16,
            'remote_writes': False, 'queue_observation': 'not-requested',
            'controller_history': 'not-qualified', 'grant_revocation': 'not-asserted'}


def read_archived_sources(*, budget, token, account_http):
    """Read only fixed public archive custody under the controller's shared bounds."""
    require(isinstance(token, str) and len(token) <= 16384
            and all(32 < ord(char) < 127 for char in token) and callable(account_http),
            'Explicit retired-source read token or accounting is malformed')
    opener = build_opener(ProxyHandler({}), NoRedirect())
    allowed = {path for identifier, _ in PROJECTS for path in (
        '/projects/' + str(identifier), '/projects/' + str(identifier) + '/repository/branches/main')}
    def remaining():
        value = budget.seconds - (budget.clock() - budget.started)
        require(value > 0, 'Shared archived-source deadline exhausted')
        return value
    def read(path):
        require(path in allowed, 'Archived source read left its fixed four projects')
        account_http()
        headers = {'Accept': 'application/json', 'Cache-Control': 'no-cache'}
        if token: headers['PRIVATE-TOKEN'] = token
        request = Request('https://gitlab.com/api/v4' + path, headers=headers, method='GET')
        pieces = []; size = 0
        with opener.open(request, timeout=min(20, remaining())) as response:
            require(response.status == 200 and response.geturl() == request.full_url,
                    'Archived source current read is unavailable')
            while True:
                seconds = remaining()
                socket = getattr(getattr(getattr(response, 'fp', None), 'raw', None), '_sock', None)
                if socket is not None: socket.settimeout(min(20, seconds))
                body = getattr(response, 'read1', response.read)(min(65536, 1024 * 1024 + 1 - size))
                if not body: break
                size += len(body); require(size <= 1024 * 1024, 'Archived current response exceeds its byte bound')
                budget.bytes += len(body)
                require(budget.bytes <= budget.maximum_bytes, 'Shared archived-source byte budget exhausted')
                pieces.append(body)
        remaining()
        return strict_json(b''.join(pieces))
    return observe_archived_sources(read)


def observe_retirement():
    opener = build_opener(ProxyHandler({}), NoRedirect())
    started = time.monotonic();count = 0;size = 0
    token = os.environ.get('BIJUX_GITLAB_READ_TOKEN', '')
    require(isinstance(token, str) and '\n' not in token and '\r' not in token, 'Retirement read credential is malformed')
    def read(path):
        nonlocal count, size
        count += 1
        require(count <= 64 and time.monotonic() - started < 180, 'Retired-writer observation budget exhausted')
        headers = {'Accept': 'application/json', 'Cache-Control': 'no-cache', 'User-Agent': 'bijux-controller-retirement'}
        if token:
            headers['PRIVATE-TOKEN'] = token
        request = Request('https://gitlab.com/api/v4' + path, headers=headers, method='GET')
        with opener.open(request, timeout=20) as response:
            require(response.status == 200 and response.geturl() == request.full_url, 'Retired writer readback is unavailable')
            body = response.read(1024 * 1024 + 1);size += len(body)
            require(len(body) <= 1024 * 1024 and size <= 16 * 1024 * 1024 and time.monotonic() - started < 180,
                    'Retired writer response budget exhausted')
            return strict_json(body), response.headers
    for identifier, path in PROJECTS:
        prefix = '/projects/' + str(identifier)
        project, _ = read(prefix)
        require(project.get('id') == identifier and project.get('path_with_namespace') == path
                and project.get('default_branch') == 'main' and project.get('builds_access_level') == 'disabled'
                and all(project.get(key) is False for key in ('jobs_enabled', 'shared_runners_enabled',
                    'group_runners_enabled', 'auto_devops_enabled')), 'Old CI execution remains enabled or unavailable')
        main, _ = read(prefix + '/protected_branches/main')
        require(main.get('name') == 'main' and main.get('allow_force_push') is False, 'Old protected main custody differs')
        for operation in ('push', 'merge'):
            grants = main.get(operation + '_access_levels')
            require(isinstance(grants, list) and grants and all(type(row.get('access_level')) is int and row['access_level'] == 0
                    and {'user_id', 'group_id', 'deploy_key_id'}.issubset(row)
                    and all(row.get(key) is None for key in ('user_id', 'group_id', 'deploy_key_id')) for row in grants),
                    'Old ordinary or deploy-key writer is still enabled or hidden')
        for source in ('', '&source=parent_pipeline'):
            for state in ('running', 'pending', 'created', 'waiting_for_resource', 'preparing', 'scheduled'):
                rows, headers = read(prefix + '/pipelines?ref=main&status=' + state + source + '&per_page=100&page=1')
                require(rows == [] and headers.get('X-Total') in {None, '0'} and headers.get('X-Page') == '1'
                        and headers.get('X-Per-Page') == '100' and headers.get('X-Next-Page') == '',
                        'Old publisher or controller execution has not drained')
    return {'status': 'observed-nonexecuting', 'project_ids': [row[0] for row in PROJECTS], 'requests': count}
