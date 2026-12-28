"""Read candidate payloads in their separate bounded binary evidence domain."""
from __future__ import annotations

import hashlib
import io
import re
import stat
import time
import zipfile

from scripts.governance.transition.providers import InvocationBudget
from scripts.publication.credentials import require
from scripts.publication.github.claim_reads import fresh_directory
from scripts.publication.images.request import FOUNDATIONS

MAX_BYTES = 512 * 1024 * 1024
MAX_REQUESTS = 20


class CandidateArtifacts:
    """Use maintained fixed-origin HTTP; source-proof limits remain unchanged."""
    def __init__(self, repository, token, *, native_class, budget, account_http=None):
        require(repository in {'bijux/' + name for name in FOUNDATIONS}
                and isinstance(budget, InvocationBudget), 'Fixed owning binary candidate reader required')
        self.budget = budget
        require(account_http is None or callable(account_http), 'Source-owned aggregate HTTP accounting required')
        self.api = native_class(repository, token, requests=MAX_REQUESTS, seconds=300, bytes_limit=MAX_BYTES)
        reserve = self.api.reserve
        def bounded_reserve(count=0):
            if account_http is not None: account_http()
            remaining = budget.seconds - (budget.clock() - budget.started)
            require(remaining > 0 and (budget.calls <= budget.maximum_calls if account_http is not None
                    else budget.calls + self.api.requests < budget.maximum_calls),
                    'Shared candidate/source deadline or request count exhausted')
            self.api.seconds = min(300, time.monotonic() - self.api.started + remaining)
            reserve(count)
        self.api.reserve = bounded_reserve
        self.repository = repository; self.bytes = 0; self.account_http = account_http

    def read(self, metadata, run, name, *, names, output):
        require(isinstance(metadata, dict) and type(metadata.get('id')) is int and metadata['id'] > 0
                and metadata.get('name') == name and metadata.get('expired') is False
                and metadata.get('workflow_run', {}).get('id') == run['id']
                and metadata['workflow_run'].get('repository_id') == run['repository']['id']
                and metadata['workflow_run'].get('head_sha') == run['head_sha']
                and isinstance(metadata.get('digest'), str)
                and re.fullmatch('sha256:[a-f0-9]{64}', metadata['digest']),
                'Candidate binary artifact source, run, expiry or provider digest differs')
        raw = self.api.request('/actions/artifacts/' + str(metadata['id']) + '/zip',
                               maximum=MAX_BYTES, binary=True, redirect=True)
        require('sha256:' + hashlib.sha256(raw).hexdigest() == metadata['digest'],
                'Candidate binary ZIP differs from its complete provider metadata')
        target = fresh_directory(output); files = {}; size = 0
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            rows = archive.infolist()
            require(len(rows) == len(names) and {row.filename for row in rows} == set(names),
                    'Candidate binary artifact has missing, duplicate or unexpected members')
            for row in rows:
                require(row.filename not in files and '/' not in row.filename and '\\' not in row.filename
                        and row.filename not in {'.', '..'} and not row.is_dir() and not row.flag_bits & 1
                        and stat.S_IFMT(row.external_attr >> 16) in {0, stat.S_IFREG}
                        and 0 < row.file_size <= MAX_BYTES,
                        'Candidate binary artifact aliases or unbounded members are refused')
                size += row.file_size
                require(self.bytes + len(raw) + size <= MAX_BYTES,
                        'Candidate compressed and expanded binary evidence exceeds its separate bound')
                with archive.open(row) as stream: body = stream.read(row.file_size + 1)
                require(len(body) == row.file_size, 'Candidate binary member is truncated')
                with (target / row.filename).open('xb') as stream: stream.write(body)
                files[row.filename] = body
        self.bytes += len(raw) + size
        require(self.budget.clock() - self.budget.started < self.budget.seconds
                and self.budget.calls + (0 if self.account_http else self.api.requests) <= self.budget.maximum_calls,
                'Candidate artifact exhausted the shared source/dispatch deadline')
        return files

    def observation(self):
        return {'scope': 'candidate-binary-evidence-only', 'http_requests': self.api.requests,
                'request_limit': MAX_REQUESTS, 'compressed_and_expanded_bytes': self.bytes,
                'byte_limit': MAX_BYTES, 'shared_deadline_seconds': self.budget.seconds,
                'provider_writes': 0, 'source_proof_limits_changed': False}
