"""Recover publication intent from complete provider-owned execution receipts."""
from __future__ import annotations

import hashlib
import os
import re
import time
from datetime import datetime, timezone
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener

from scripts.io.json import strict_json
from scripts.publication.credentials import require
from scripts.publication.native import git, load_provider, positive
from scripts.publication.requests import operation_identity, require_identity


# This accepted receipt contract stops before request admission or credentials.
# Shape alone cannot turn a missing later-stage receipt into a no-write result.
BEFORE_REQUEST_CONTRACTS = [{
    'scripts/publication/__main__.py': 'f5f475bdb2111d17e5f012361ce7b8dc34d0cc45d664ab3548df3da06d379c76',
    'scripts/publication/controller.py': '070f59d3181552fceb967aa306cd8f78403fd5d936982ee68f2c495a68ddba96',
    '.gitlab/publication-control.yml': '894827dcd7b64ac30b3d6e01ace85fa580886fe35ef205d2af7b495693e013d3',
}]


def before_request_refusal(root, commit, job, files):
    require(job.get('status') == 'failed' and len(files) == 1, 'Missing physical controller receipt is unavailable')
    path, body = next(iter(files.items()))
    require(re.fullmatch(r'artifacts/publication/control/blocked-[a-f0-9]{32}\.json', path),
            'Missing physical controller receipt is unavailable')
    receipt = strict_json(body)
    require(isinstance(receipt, dict) and set(receipt) == {'version', 'authority', 'status', 'error_type', 'remote_writes', 'failed_stage'}
            and type(receipt['version']) is int and receipt['version'] == 1
            and receipt['authority'] == 'manual-publication-request' and receipt['status'] == 'blocked'
            and receipt['error_type'] == 'ValueError' and receipt['remote_writes'] is False
            and receipt['failed_stage'] == 'controller-admission', 'Historical refusal does not prove a pre-request stop')
    for contract in BEFORE_REQUEST_CONTRACTS:
        actual = {path: hashlib.sha256(git(root, 'show', commit + ':' + path, binary=True)).hexdigest() for path in contract}
        if actual == contract:
            return {'receipt': receipt, 'source_contract': actual}
    raise ValueError('Historical pre-request source contract is unqualified')


def legacy_identity(receipt):
    """Older admitted receipts retain the same exact publication fields."""
    if 'operation_identity' in receipt:
        require_identity(receipt['operation_identity'])
        return receipt
    require(all(key in receipt for key in ('operation', 'requested_repository', 'workflow', 'requested_commit',
                                          'release_tag', 'destination')),
            'Historical receipt lacks an admitted intent or qualified pre-request refusal')
    from scripts.publication.controller import Request as PublicationRequest
    request = PublicationRequest(receipt['operation'], receipt['requested_repository'], receipt['workflow'],
        receipt['requested_commit'], receipt['release_tag'],
        str(receipt['npm_candidate']['run_id']) if receipt['workflow'] == 'release-npm' else '')
    return {**receipt, 'operation_identity': operation_identity(request, receipt['destination'])}


class GitLabHistory:
    """Finite anonymous reads; failed job receipts remain data, never successful gates."""
    def __init__(self, provider):
        self.provider = provider
        self.started = time.monotonic();self.requests = 0;self.bytes = 0
        token = os.environ.get('CI_JOB_TOKEN', '')
        require(not token or os.environ.get('GITLAB_CI') == 'true' and os.environ.get('CI_PROJECT_ID') == '88949971'
                and len(token) <= 16384 and all(32 < ord(char) < 127 for char in token),
                'Restricted receipt authentication requires the actual canonical job')
        self.opener = HistoryTransport(self, build_opener(ProxyHandler({}), provider.API.NoRedirect()), job_token=token)
        self.api = provider.API.GitLabAPI(88949971, project_path='bijux-oss/bijux-iac', opener=self.opener)

    def reserve(self, count=1, size=0):
        self.requests += count;self.bytes += size
        require(self.requests <= 100 and self.bytes <= 64 * 1024 * 1024
                and time.monotonic() - self.started < 180, 'Controller history census budget exhausted')

    def pipelines(self):
        first = self._pipelines()
        second = self._pipelines()
        fields = ('id', 'sha', 'ref', 'source')
        require([{key: row.get(key) for key in fields} for row in first]
                == [{key: row.get(key) for key in fields} for row in second],
                'Controller history changed during its complete repeated census')
        return second

    def _pipelines(self):
        rows = [];total = None
        terminal = False
        for page in range(1, 12):
            endpoint = '/projects/88949971/pipelines?source=parent_pipeline&ref=main&order_by=id&sort=asc&per_page=100&page=' + str(page)
            request = Request('https://gitlab.com/api/v4' + endpoint, headers={'Accept': 'application/json',
                'Cache-Control': 'no-cache', 'User-Agent': 'bijux-publication-history'}, method='GET')
            with self.opener.open(request, timeout=20) as response:
                require(response.status == 200 and response.geturl() == request.full_url,
                        'Controller history left its fixed canonical origin')
                body = response.read(4 * 1024 * 1024 + 1)
                require(len(body) <= 4 * 1024 * 1024, 'Controller history page is oversized')
                population = response.headers.get('X-Total')
                if population is not None:
                    require(population.isascii() and population.isdecimal() and int(population) <= 1000
                            and (total is None or int(population) == total), 'Supplied controller history total differs')
                    total = int(population)
                items = strict_json(body, max_bytes=4 * 1024 * 1024)
                require(isinstance(items, list) and len(items) <= 100 and response.headers.get('X-Page') == str(page)
                        and response.headers.get('X-Per-Page') == '100' and 'X-Next-Page' in response.headers,
                        'Controller history page identity differs')
                if terminal:
                    require(items == [] and response.headers['X-Next-Page'] == '',
                            'Controller history terminal page concealed more members')
                    require((total is None or len(rows) == total) and len({row.get('id') for row in rows}) == len(rows)
                            and len(rows) <= 1000 and all(positive(row.get('id')) for row in rows)
                            and [row['id'] for row in rows] == sorted(row['id'] for row in rows),
                            'Controller history omitted, reordered or duplicated a pipeline')
                    return rows
                rows.extend(items)
                next_page = response.headers['X-Next-Page']
                if not next_page:
                    terminal = True
                else:
                    require(next_page == str(page + 1) and len(items) == 100, 'Controller history pagination is incomplete')
        raise ValueError('Controller history page bound exhausted')

    def jobs(self, pipeline):
        return self.api.pipeline_jobs(pipeline)

    def archive(self, job, pipeline, commit):
        row = self.api.job(job, pipeline_id=pipeline, commit_sha=commit)
        require(row.get('status') in {'success', 'failed', 'canceled'} and row.get('erased_at') is None,
                'Historical controller execution is not a retained terminal outcome')
        metadata = row.get('artifacts_file')
        require(isinstance(metadata, dict) and positive(metadata.get('size')) and metadata['size'] <= 16 * 1024 * 1024,
                'Historical controller receipt archive is missing or oversized')
        expiry = row.get('artifacts_expire_at')
        require(expiry is None or self.provider.JOBS.timestamp(expiry) > datetime.now(timezone.utc),
                'Historical controller receipt has expired')
        body, _ = self.api._read('/projects/88949971/jobs/' + str(job) + '/artifacts',
                                 maximum=16 * 1024 * 1024, artifact=True)
        require(len(body) == metadata['size'], 'Historical receipt differs from its native archive size')
        return body


class HistoryTransport:
    """Account every nested page, storage hop and consumed byte in one budget."""
    def __init__(self, history, opener, *, job_token=''):
        self.history, self.opener, self.job_token = history, opener, job_token

    def open(self, request, timeout=20):
        self.history.reserve()
        parsed = urlsplit(request.full_url)
        if self.job_token and request.get_method() == 'GET' and parsed.netloc == 'gitlab.com' and parsed.scheme == 'https' and not parsed.query and not parsed.fragment and re.fullmatch(r'/api/v4/projects/88949971/jobs/[1-9][0-9]*/artifacts', parsed.path):
            request.add_header('JOB-TOKEN', self.job_token)
        remaining = 180 - (time.monotonic() - self.history.started)
        response = self.opener.open(request, timeout=min(timeout, remaining))
        return HistoryResponse(self.history, response)


class HistoryResponse:
    def __init__(self, history, response):
        self.history, self.response = history, response

    def __getattr__(self, name):
        return getattr(self.response, name)

    def __enter__(self):
        self.response.__enter__()
        return self

    def __exit__(self, *arguments):
        return self.response.__exit__(*arguments)

    def read(self, size=-1):
        body = self.response.read(size)
        self.history.reserve(0, len(body))
        return body

    def read1(self, size=-1):
        body = getattr(self.response, 'read1', self.response.read)(size)
        self.history.reserve(0, len(body))
        return body


def gitlab_history(root, controller, *, provider=None, reader=None, drain=False):
    provider = provider or load_provider(root)
    reader = reader or GitLabHistory(provider)
    rows = reader.pipelines()
    require(isinstance(rows, list) and len(rows) <= 1000 and all(isinstance(row, dict) and positive(row.get('id')) for row in rows)
            and len({row['id'] for row in rows}) == len(rows), 'Complete distinct controller pipeline census is required')
    executions, refusals = [], []
    for pipeline in rows:
        require(isinstance(pipeline, dict) and positive(pipeline.get('id')) and pipeline.get('ref') == 'main',
                'Historical canonical controller pipeline identity differs')
        require(not drain or pipeline.get('status') in {'success', 'failed', 'canceled', 'skipped'},
                'Active old publisher or controller pipeline prevents transfer')
        commit = pipeline.get('sha')
        git(root, 'merge-base', '--is-ancestor', commit, controller['commit_sha'])
        jobs = reader.jobs(pipeline['id'])
        for job in jobs:
            if job.get('name') not in {'publication / control', 'publication / inert control'}:
                continue
            provider.JOBS.validate_identity(job, project_id=88949971, pipeline_id=pipeline['id'], commit_sha=commit)
            if pipeline['id'] == controller.get('pipeline_id') and job['id'] == controller.get('job_id'):
                continue
            if job.get('started_at') is None:
                require(not drain or job.get('status') in {'canceled', 'skipped'}, 'Queued old-controller request prevents transfer')
                continue
            require(job.get('status') in {'success', 'failed', 'canceled'}, 'Running old-controller request prevents replay or transfer')
            body = reader.archive(job['id'], pipeline['id'], commit)
            archive = provider.ARCHIVE.archive_members(body, reserve=lambda size: reader.reserve(0, size))
            path = 'artifacts/publication/control/' + str(pipeline['id']) + '-' + str(job['id']) + '.json'
            if path not in archive['files']:
                refused = before_request_refusal(root, commit, job, archive['files'])
                refusals.append({'execution': 'gitlab:' + str(pipeline['id']) + ':' + str(job['id']), **refused})
                continue
            receipt = strict_json(archive['files'][path])
            require((job['name'] == 'publication / inert control') == (receipt.get('authority') == 'isolated-inert-qualification'),
                    'Historical receipt borrows another controller role')
            owner = receipt.get('controller', {})
            require(owner.get('commit_sha') == commit and owner.get('pipeline_id') == pipeline['id']
                    and owner.get('job_id') == job['id'], 'Historical receipt borrows another physical controller owner')
            admitted = legacy_identity(receipt)
            if admitted is not None:
                executions.append({'execution': 'gitlab:' + str(pipeline['id']) + ':' + str(job['id']), 'receipt': admitted})
    return {'complete': True, 'executions': executions, **({'refusals': refusals} if refusals else {})}


# These accepted GitHub heads were observed after the old controller stopped.
GITHUB_AUTHORITY_HEADS = {
    'bijux-std': 'bb622ca2e14fa4cb1270496187b5b933f4c90fec',
    'bijux-iac': 'b0078b3cfdd534e17cf8d29e4d73997aed2d3811',
    'bijux-core': '7654eb3fe2530fbb9392b0a11d7f9d642a812b23',
    'bijux-gnss': '3b1d4c108b181b48b9d587abf3ab1ec6ec920d0d',
    'bijux.github.io': 'c04cdc1890e846d984b04b434fc97afe778c3989',
    'bijux-atlas': '52fda503dc4fa9cd903759d5863e4fdc2029cbe4',
    'bijux-canon': '09b13e928ee20c593138e439b32ae7a80c668dc0',
    'bijux-masterclass': '42f6ca4fe7364120c84dc4468a8f44aa554f5231',
    'bijux-proteomics': 'cd4fe6a826439e3ebc1993956fda9bc1f490066b',
    'bijux-phylogenetics': '5ed8bede7519927defd8b12133581a5537cc9d68',
    'bijux-pollenomics': '9e82db1fee067db51f304a174d831cb247ce7d8f',
}
CONSUMER_DOCUMENTATION = frozenset({'bijux-core', 'bijux-gnss', 'bijux.github.io',
                                    'bijux-atlas', 'bijux-canon', 'bijux-masterclass',
                                    'bijux-proteomics', 'bijux-phylogenetics', 'bijux-pollenomics'})


def require_new_github_source(request, read):
    """Restrict GitHub-only history to a source after the retired writer's epoch."""
    require(request is not None and callable(read), 'A source request and GitHub comparison are required')
    repository = getattr(request, 'repository', None)
    revision = getattr(request, 'commit', None)
    anchor = GITHUB_AUTHORITY_HEADS.get(repository)
    require(anchor is not None and isinstance(revision, str)
            and re.fullmatch('[a-f0-9]{40}', revision) and revision != anchor,
            'GitHub-only history requires a newer admitted source')
    comparison = read(f'repos/bijux/{repository}/compare/{anchor}...{revision}?per_page=1')
    require(isinstance(comparison, dict) and comparison.get('status') == 'ahead'
            and type(comparison.get('ahead_by')) is int and comparison['ahead_by'] > 0
            and isinstance(comparison.get('merge_base_commit'), dict)
            and comparison['merge_base_commit'].get('sha') == anchor,
            'Source does not descend from the accepted GitHub authority boundary')
    return {'repository': repository, 'authority_commit': anchor, 'source_commit': revision,
            'legacy_history': 'not-read; earlier requests remain unresolved'}


def controller_history(root, controller, *, request=None, read=None, observation=None):
    if controller.get('provider', 'gitlab') == 'gitlab':
        return gitlab_history(root, controller)
    require(controller.get('provider') == 'github', 'Unknown controller cannot acquire publication history')
    boundary = require_new_github_source(request, read)
    if observation is not None:
        require(isinstance(observation, dict), 'History observation must be an object')
        observation['history_scope'] = boundary
    return github_history(root, controller)


def github_history(root, controller, *, api=None, artifacts=None):
    from scripts.publication.authority import require_controller
    from scripts.publication.github.source import owning_modules
    import os
    policy = require_controller(root, 'github')['github_policy']
    modules = owning_modules(root) if api is None or artifacts is None else None
    if api is None:
        token = os.environ.get('BIJUX_PUBLICATION_READ_TOKEN', '')
        require(bool(token), 'Explicit controller history read credential is unavailable')
        api = modules[-1].NativeAPI('bijux/bijux-iac', token)
    artifacts = artifacts or modules[3]
    rows = api.pages('/actions/workflows/' + str(policy['workflow_id']) + '/runs', 'workflow_runs')['workflow_runs']
    executions = []
    for run in rows:
        if run.get('event') != 'workflow_dispatch' or run.get('head_branch') != 'main':
            continue
        require(positive(run.get('id')) and positive(run.get('run_attempt')) and run['run_attempt'] <= 10,
                'Controller history run or retry census is unavailable')
        commit = run.get('head_sha')
        git(root, 'merge-base', '--is-ancestor', commit, controller['commit_sha'])
        inventory = None
        for attempt in range(1, run['run_attempt'] + 1):
            if run['id'] == controller.get('run_id') and attempt == controller.get('attempt'):
                continue
            frame = api.request('/actions/runs/' + str(run['id']) + '/attempts/' + str(attempt))
            jobs = api.pages('/actions/runs/' + str(run['id']) + '/attempts/' + str(attempt) + '/jobs', 'jobs')['jobs']
            callers = [job for job in jobs if job.get('name') == 'publication / control']
            require(frame.get('id') == run['id'] and frame.get('run_attempt') == attempt
                    and frame.get('head_sha') == commit and len(callers) == 1,
                    'Historical controller physical caller or attempt differs')
            caller = callers[0]
            if caller.get('started_at') is None:
                continue
            require(caller.get('run_id') == run['id'] and caller.get('run_attempt') == attempt
                    and caller.get('head_sha') == commit and caller.get('status') == 'completed',
                    'Running historical GitHub controller prevents replay')
            if inventory is None:
                inventory = api.pages('/actions/runs/' + str(run['id']) + '/artifacts', 'artifacts')['artifacts']
            name = 'publication-control-' + str(run['id']) + '-' + str(attempt)
            matches = [row for row in inventory if row.get('name') == name]
            require(len(matches) == 1, 'Historical GitHub controller receipt is missing or ambiguous')
            _, body = api.artifact(matches[0]['id'], run=run, name=name, observed_metadata=matches[0])
            filename = 'github-' + str(run['id']) + '-' + str(attempt) + '.json'
            archive = artifacts.archive_members(body, allowed_members={filename}, reserve=api.reserve_expansion)
            receipt = strict_json(archive['files'][filename]);owner = receipt.get('controller', {})
            require(owner.get('provider') == 'github' and owner.get('commit_sha') == commit
                    and owner.get('run_id') == run['id'] and owner.get('attempt') == attempt
                    and owner.get('job_id') == caller.get('id'), 'Historical GitHub receipt borrows another execution')
            admitted = legacy_identity(receipt)
            if admitted is not None:
                executions.append({'execution': 'github:' + str(run['id']) + ':' + str(attempt), 'receipt': admitted})
    return {'complete': True, 'executions': executions}
