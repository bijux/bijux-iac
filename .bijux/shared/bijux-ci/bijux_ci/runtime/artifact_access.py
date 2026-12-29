"""Observe whether this job token can read one known public IaC artifact ZIP."""
from __future__ import annotations

import argparse
import hashlib
from http.client import HTTPException
import json
import os
from pathlib import Path
import subprocess
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

ARTIFACT_ID = 18054051148
RUN_ID = 52302457356
REPOSITORY_ID = 1223469411
HEAD = '998b6284aa8208ddc19c8ca6f7edbcd158c77583'
NAME = 'iac-origin-52302457356-1'
SIZE = 66280
SHA256 = '5e15e47144a288e452f3fc1e0671bcd35e9b307d58c6647849878e5a8ace2571'
API = 'https://api.github.com/repos/bijux/bijux-iac/actions/artifacts/' + str(ARTIFACT_ID)


class SafeRedirect(HTTPRedirectHandler):
    """Never forward the job token to the signed artifact storage host."""
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        target = urlparse(newurl)
        host = (target.hostname or '').lower()
        allowed = (host in {'api.github.com', 'github.com'} or host.endswith('.githubusercontent.com')
                   or host.endswith('.blob.core.windows.net'))
        if target.scheme != 'https' or target.username or target.password or target.port not in (None, 443) or not allowed:
            raise ValueError('artifact redirect is outside the admitted HTTPS storage domains')
        redirected = super().redirect_request(request, fp, code, msg, headers, newurl)
        if redirected is not None and host != 'api.github.com':
            redirected.remove_header('Authorization')
            redirected.unredirected_hdrs.pop('Authorization', None)
            redirected.unredirected_hdrs.pop('authorization', None)
        return redirected


def request(url, token):
    value = Request(url, headers={'Accept': 'application/vnd.github+json', 'User-Agent': 'bijux-artifact-access-probe'})
    value.add_unredirected_header('Authorization', 'Bearer ' + token)
    return value


def blank(reason=None):
    return {'schema_version': 1, 'status': 'not-verified', 'artifact_id': ARTIFACT_ID,
              'repository_id': REPOSITORY_ID, 'run_id': RUN_ID, 'head_sha': HEAD,
              'metadata_http_status': None, 'download_http_status': None,
              'metadata_identity_verified': False, 'observed_bytes': None,
              'observed_sha256': None, 'reason': reason}


def observe(token, *, opener=None):
    """Record actual access without treating a refusal or transient failure as absence."""
    result = blank()
    if not isinstance(token, str) or not token:
        result['reason'] = 'job-token-unavailable'
        return result
    opening = opener or build_opener(SafeRedirect()).open
    try:
        with opening(request(API, token), timeout=10) as response:
            result['metadata_http_status'] = response.status
            raw = response.read(65537)
        if result['metadata_http_status'] != 200:
            result['reason'] = 'http-access-not-established'
            return result
        if len(raw) > 65536:
            result['reason'] = 'metadata-exceeds-bound'
            return result
        value = json.loads(raw)
        run = value.get('workflow_run') if isinstance(value, dict) else None
        if (not isinstance(value, dict) or type(value.get('id')) is not int or value['id'] != ARTIFACT_ID
                or value.get('name') != NAME or type(value.get('size_in_bytes')) is not int or value['size_in_bytes'] != SIZE
                or value.get('expired') is not False or value.get('digest') != 'sha256:' + SHA256
                or not isinstance(run, dict) or run.get('id') != RUN_ID or run.get('repository_id') != REPOSITORY_ID
                or run.get('head_repository_id') != REPOSITORY_ID or run.get('head_sha') != HEAD):
            result['reason'] = 'metadata-identity-unavailable'
            return result
        result['metadata_identity_verified'] = True
        with opening(request(API + '/zip', token), timeout=10) as response:
            result['download_http_status'] = response.status
            body = response.read(SIZE + 1)
        result['observed_bytes'] = len(body)
        result['observed_sha256'] = hashlib.sha256(body).hexdigest()
        if result['download_http_status'] == 200 and len(body) == SIZE and result['observed_sha256'] == SHA256:
            result['status'] = 'verified'
        else:
            result['reason'] = 'download-size-or-digest-mismatch'
    except HTTPError as error:
        field = 'download_http_status' if result['metadata_identity_verified'] else 'metadata_http_status'
        result[field] = error.code
        result['reason'] = 'http-access-not-established'
        error.close()
    except (URLError, HTTPException, OSError, ValueError, TypeError, TimeoutError, RecursionError):
        result['reason'] = 'read-or-identity-not-established'
    return result


def bounded_observe(token, *, deadline=25, runner=subprocess.run):
    """Enforce a wall-clock bound even when a peer sends data slowly forever."""
    if not isinstance(token, str) or not token:
        return blank('job-token-unavailable')
    environment = {'GH_TOKEN': token, 'PATH': os.environ.get('PATH', os.defpath),
                   'PYTHONPATH': os.environ.get('PYTHONPATH', '')}
    program = ('import json,os; from bijux_ci.runtime.artifact_access import observe; '
               'print(json.dumps(observe(os.environ.get("GH_TOKEN")), sort_keys=True))')
    try:
        result = runner([sys.executable, '-B', '-c', program], env=environment, stdin=subprocess.DEVNULL,
                        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=deadline, check=False)
        if result.returncode != 0 or len(result.stdout) > 4096:
            return blank('probe-worker-not-established')
        value = json.loads(result.stdout)
        allowed = set(blank())
        reasons = {None, 'job-token-unavailable', 'metadata-exceeds-bound', 'metadata-identity-unavailable',
                   'download-size-or-digest-mismatch', 'http-access-not-established', 'read-or-identity-not-established'}
        if (not isinstance(value, dict) or set(value) != allowed or value.get('schema_version') != 1
                or value.get('artifact_id') != ARTIFACT_ID or value.get('repository_id') != REPOSITORY_ID
                or value.get('run_id') != RUN_ID or value.get('head_sha') != HEAD
                or value.get('status') not in ('verified', 'not-verified') or value.get('reason') not in reasons
                or type(value.get('metadata_identity_verified')) is not bool
                or any(value.get(key) is not None and type(value[key]) is not int
                       for key in ('metadata_http_status', 'download_http_status', 'observed_bytes'))
                or value.get('observed_sha256') not in (None, SHA256)):
            return blank('probe-worker-not-established')
        if value['status'] == 'verified' and not (value['metadata_identity_verified'] and value['metadata_http_status'] == 200
                and value['download_http_status'] == 200
                and value['observed_bytes'] == SIZE and value['observed_sha256'] == SHA256 and value['reason'] is None):
            return blank('probe-worker-not-established')
        return value
    except subprocess.TimeoutExpired:
        return blank('probe-deadline-exceeded')
    except (OSError, ValueError, TypeError, RecursionError):
        return blank('probe-worker-not-established')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--root', required=True, type=Path)
    arguments = parser.parse_args()
    output = arguments.root / 'artifacts/ci/runtime/cross-repository-artifact-read.json'
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(bounded_observe(os.environ.get('GH_TOKEN')), sort_keys=True, indent=2) + '\n')
    # This probe observes access; a missing optional route must not falsify the
    # unrelated standards workload or be interpreted as publication approval.
    print('Cross-repository artifact access observation retained')


if __name__ == '__main__':
    main()
