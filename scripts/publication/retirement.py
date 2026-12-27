"""Observe old writers as disabled and drained before GitHub control."""
import os
import time
from urllib.request import ProxyHandler, Request, build_opener

from scripts.io.json import strict_json
from scripts.publication.credentials import require
from scripts.publication.native import NoRedirect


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
    projects = [(88948041, 'bijux-oss/bijux-std'), (88949971, 'bijux-oss/bijux-iac'),
                (88949531, 'bijux/bijux-std'), (88950131, 'bijux/bijux-iac')]
    for identifier, path in projects:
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
    return {'status': 'observed-nonexecuting', 'project_ids': [row[0] for row in projects], 'requests': count}
