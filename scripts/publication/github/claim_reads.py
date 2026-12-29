"""Read claim sources through the pinned read-only native proof transport."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re
import subprocess
import shutil
import time
from urllib.parse import parse_qsl, urlsplit

from scripts.execution import inputs
from scripts.governance.transition.github import proof_transport
from scripts.governance.transition.providers import InvocationBudget
from scripts.io.source import source_bytes
from scripts.publication.credentials import require
from scripts.standards import runtime
from scripts.standards.source import clean_checkout, git


def fresh_directory(path):
    path = Path(path).absolute()
    require(path.resolve() == path and not any(parent.is_symlink() for parent in (path, *path.parents))
            and not path.exists(), 'Claim evidence requires a fresh ordinary owned destination')
    path.parent.mkdir(parents=True, exist_ok=True)
    path.mkdir(mode=0o700)
    return path


def accepted_inputs(root, revision):
    """Bind every selected physical byte to its committed ordinary Git blob."""
    root = clean_checkout(root, revision); expected = {}; total = 0
    for row in filter(None, git(root, 'ls-tree', '-rz', '--full-tree', revision, binary=True).split(b'\0')):
        header, name = row.split(b'\t', 1); name = name.decode()
        if not inputs.selected(name):
            continue
        mode, kind, oid = header.decode().split()
        require(kind == 'blob' and mode in {'100644', '100755'},
                'Claim input inventory cannot use committed aliases or special files')
        body = source_bytes(root / name); total += len(body)
        require(hashlib.sha1(b'blob ' + str(len(body)).encode() + b'\0' + body).hexdigest() == oid
                and bool((root / name).stat().st_mode & 0o111) == (mode == '100755'),
                'Physical claim input bytes or execute intent differ from accepted Git source')
        expected[name] = hashlib.sha256(body).hexdigest()
        require(len(expected) <= 2000 and total <= 64 * 1024 * 1024,
                'Claim source inventory exceeds its bounded population or bytes')
    require(inputs.FILES <= set(expected) and inputs.local(root) == expected,
            'Claim input inventory omits committed inputs or adds uncommitted selected bytes')
    return dict(sorted(expected.items()))


class Broker:
    """The explicit built-in read credential is never a settings or package writer."""
    def __init__(self, root, *, gh, token, home, execute=subprocess.run, budget=None):
        require(isinstance(token, str) and 0 < len(token) <= 16384
                and all(32 < ord(char) < 127 for char in token), 'Explicit native read-only claim token required')
        row = runtime.release(Path(root) / 'configs/publication/gh-runtime.json')['platforms'][runtime.target_platform()]
        path = Path(gh).absolute()
        self.pins = {'github': {'path': str(path), 'sha256': row['executable_sha256'], 'version': runtime.VERSION}}
        require(budget is None or isinstance(budget, InvocationBudget), 'Shared bounded read-only invocation required')
        self.write_enabled = False; self.execute = budget if budget is not None else InvocationBudget(execute=execute)
        self.home = fresh_directory(home)
        self.environment = {'PATH': '/usr/bin:/bin', 'HOME': str(self.home), 'GH_CONFIG_DIR': str(self.home / 'gh'),
            'GH_TOKEN': token, 'GH_HOST': 'github.com', 'GH_PROMPT_DISABLED': '1', 'LANG': 'C', 'LC_ALL': 'C'}
        self.initial_environment = dict(self.environment)
        self.check_binary('github'); self.check_environment()

    def check_binary(self, provider):
        require(provider == 'github' and self.write_enabled is False, 'Claim transport supplies no provider writer')
        pin = self.pins['github']; path = Path(pin['path'])
        require(path.resolve() == path and os.access(path, os.X_OK)
                and runtime.digest(path, runtime.MAX_EXECUTABLE) == pin['sha256'],
                'Claim verifier executable differs from the source-owned release lock')

    def check_environment(self):
        require(self.write_enabled is False and self.environment == self.initial_environment
                and not self.home.is_symlink() and self.home.resolve() == self.home,
                'Claim reader environment or read-only mode changed')
        config = Path(self.environment['GH_CONFIG_DIR'])
        require(not config.is_symlink() and (not config.exists() or config.is_dir()
                and not any(config.iterdir())), 'Claim transport does not admit mutable CLI configuration')

    def check_origin(self, provider):
        require(provider == 'github', 'Claim reader cannot select another API provider')
        self.check_environment(); self.check_binary(provider)
        # All configuration lives in the fresh owning home. No ambient profile,
        # host, proxy, token helper or socket setting is inherited.


class SourceBlobs:
    """Reuse verified raw Git bytes within one credential and invocation budget."""
    def __init__(self, broker):
        broker.check_origin('github')
        require(isinstance(broker.execute, InvocationBudget), 'Shared bounded source invocation required')
        self.budget = broker.execute
        self.pin = dict(broker.pins['github'])
        self.credential = hashlib.sha256(broker.environment['GH_TOKEN'].encode()).digest()
        self.bodies = {}

    def read(self, reader, repository, oid):
        broker = reader.broker
        reader.namespace(repository)
        require(isinstance(oid, str) and re.fullmatch('[a-f0-9]{40}', oid), 'Exact public Git blob required')
        broker.check_origin('github')
        require(broker.execute is self.budget and broker.pins['github'] == self.pin
                and hashlib.sha256(broker.environment['GH_TOKEN'].encode()).digest() == self.credential,
                'Immutable source cache cannot cross invocation, credential or executable identity')
        require(self.budget.clock() - self.budget.started < self.budget.seconds
                and self.budget.bytes <= self.budget.maximum_bytes
                and time.monotonic() - reader.native.started < reader.native.seconds
                and reader.native.bytes <= reader.native.bytes_limit,
                'Immutable source cache cannot outlive the shared reader budget')
        key = (repository, oid)
        body = self.bodies.get(key)
        if body is None:
            body = proof_transport.Reader.raw_blob(reader, repository, oid)
        require(isinstance(body, bytes) and 0 < len(body) <= 16 * 1024 * 1024
                and hashlib.sha1(b'blob ' + str(len(body)).encode() + b'\0' + body).hexdigest() == oid,
                'Cached source bytes differ from their immutable Git blob')
        self.bodies[key] = body
        return body


class Reader(proof_transport.Reader):
    """Read only fixed production roots and their accepted official action graph."""
    def __init__(self, *args, source_revision=None, blob_cache=None, controller_requests=False, **kwargs):
        require(source_revision is None or isinstance(source_revision, str)
                and re.fullmatch('[a-f0-9]{40}', source_revision),
                'Source role catalogue requires its exact independently selected revision')
        self.source_revision = source_revision
        require(blob_cache is None or isinstance(blob_cache, SourceBlobs), 'Owned immutable source cache required')
        require(type(controller_requests) is bool, 'Explicit controller request allocation required')
        require(not controller_requests or (args[0] if args else kwargs.get('repository')) == 'bijux/bijux-iac',
                'Shared controller allocation requires the owning repository')
        self.blob_cache = blob_cache
        super().__init__(*args, **kwargs)
        if controller_requests:
            # Current and historical controller proof share this reader; every
            # actual transport still reserves the same aggregate invocation.
            self.native.request_limit = self.broker.execute.maximum_calls

    def raw_blob(self, repository, oid):
        if self.blob_cache is None:
            return super().raw_blob(repository, oid)
        return self.blob_cache.read(self, repository, oid)

    def source_role(self, repository, suffix):
        return self.source_revision is not None and repository == self.repository and re.fullmatch(
            r'/actions/workflows/[1-9][0-9]*/runs', urlsplit(suffix).path) is not None

    def request(self, suffix, **kwargs):
        value = super().request(suffix, **kwargs)
        if self.source_role(self.repository, suffix):
            require(isinstance(value, dict) and isinstance(value.get('workflow_runs'), list)
                    and all(isinstance(row, dict) and row.get('head_sha') == self.source_revision
                            and row.get('head_branch') == 'main' for row in value['workflow_runs']),
                    'Source role catalogue escaped its exact accepted SHA/main scope')
        return value

    def namespace(self, repository):
        require(repository in proof_transport.FOUNDATIONS or repository == 'ruby/setup-ruby'
                or isinstance(repository, str) and re.fullmatch(r'actions/[A-Za-z0-9_.-]+', repository),
                'Claim closure left its fixed foundation and official action domains')

    def repository_identity(self, repository, value):
        if repository != 'ruby/setup-ruby':
            return super().repository_identity(repository, value)
        self.namespace(repository)
        require(isinstance(value, dict) and value.get('nameWithOwner', value.get('full_name')) == repository
                and value.get('isPrivate', value.get('private')) is False
                and type(value.get('databaseId', value.get('id'))) is int
                and value.get('databaseId', value.get('id')) > 0
                and value.get('owner', {}).get('login') == 'ruby',
                'Accepted Ruby action public source ownership differs')

    def route(self, repository, suffix):
        parsed = urlsplit(suffix)
        if parsed.path == '/actions/artifacts' and 'name=' in parsed.query:
            self.namespace(repository)
            pairs = parse_qsl(parsed.query, strict_parsing=True)
            require(repository == 'bijux/bijux-iac' and not parsed.scheme and not parsed.netloc
                    and not parsed.fragment and len(pairs) == len(dict(pairs))
                    and set(dict(pairs)) == {'name', 'per_page', 'page'}
                    and re.fullmatch(r'foundation-image-claim-[a-f0-9]{64}', dict(pairs)['name'])
                    and dict(pairs)['per_page'] == '100'
                    and re.fullmatch(r'[1-9]|10', dict(pairs)['page']),
                    'Claim artifact query must retain its exact source-owned name and pagination')
            return 'repos/' + repository + suffix
        route = super().route(repository, suffix)
        if self.source_role(repository, suffix):
            route += ('&' if parsed.query else '?') + 'head_sha=' + self.source_revision + '&branch=main'
        return route

    def observation(self):
        value = super().observation()
        if self.source_revision is not None:
            value['source_role_scope'] = {'head_sha': self.source_revision, 'branch': 'main',
                                         'statuses': 'all', 'events': 'all'}
        return value


def claim_artifacts(reader, name):
    require(re.fullmatch(r'foundation-image-claim-[a-f0-9]{64}', name), 'Exact image claim artifact name required')
    rows = []; total = None; seen = set()
    for page in range(1, 11):
        value = reader.request('/actions/artifacts?name=' + name + '&per_page=100&page=' + str(page))
        require(isinstance(value, dict) and type(value.get('total_count')) is int
                and 0 <= value['total_count'] <= 1000 and (total is None or total == value['total_count'])
                and isinstance(value.get('artifacts'), list) and len(value['artifacts']) <= 100,
                'Claim artifact complete stable name population unavailable')
        total = value['total_count']
        for row in value['artifacts']:
            require(isinstance(row, dict) and row.get('name') == name
                    and type(row.get('id')) is int and row['id'] > 0 and row['id'] not in seen,
                    'Claim artifact listing omitted, duplicated or changed a named member')
            seen.add(row['id']); rows.append(row)
        if len(rows) == total:
            return rows
        require(len(value['artifacts']) == 100 and len(rows) < total,
                'Claim artifact named population is incomplete')
    raise ValueError('Claim artifact page bound exhausted')


def source_closure(reader, parse, *, repository, revision, path):
    source = proof_transport.Sources(reader)
    root = {'kind': 'root', 'repository': repository, 'revision': revision, 'path': path}
    # The same node serves the explicitly admitted inline signer; there is no
    # candidate-selected reusable signer or duplicated workflow owner.
    graph = proof_transport.build_closure(source, parse, root, root)
    return graph, source


class StructuralParser:
    """Use the owning verified portable Ruby distribution with isolated loaders."""
    def __init__(self, bootstrap, processes, *, executable=None):
        self.bootstrap = bootstrap; self.processes = processes
        self.row = bootstrap.read_lock()['tools']['ruby']
        executable = executable if executable is not None else shutil.which('ruby')
        require(executable is not None, 'The source-owned qualified structural parser is unavailable')
        self.executable = Path(executable).absolute()
        parts = Path(self.row['executable']).parts
        self.root = self.executable.parents[len(parts) - 1]
        require(self.root / self.row['executable'] == self.executable,
                'Structural parser layout differs from its accepted runtime supply')
        self.validate()
        self.environment = bootstrap.tool_environment('ruby', self.root, self.row)
        self.environment.update(PATH='/usr/bin:/bin', HOME=str(processes.broker.home), TMPDIR=str(processes.broker.home))

    def validate(self):
        require(self.executable.resolve() == self.executable
                and runtime.digest(self.executable, runtime.MAX_EXECUTABLE) == self.row['executable_sha256']
                and self.bootstrap.tool_tree_digest(self.root) == self.row['tree_sha256'],
                'Structural parser executable or full library distribution differs from accepted source')
        budget = self.processes.broker.execute
        require(budget.clock() - budget.started < budget.seconds, 'Shared claim parser deadline exhausted')

    def __call__(self, body):
        from scripts.io.json import strict_json
        require(isinstance(body, bytes) and 0 < len(body) <= 1024 * 1024,
                'Claim workflow/action source exceeds its structural parser bound')
        self.validate()
        program = ('abort "Ruby 3.3.12 required" unless RUBY_VERSION == "3.3.12"; '
            'puts JSON.generate(YAML.safe_load(STDIN.read,permitted_classes: [],aliases: false))')
        result = self.processes.invoke([str(self.executable), '-rjson', '-ryaml', '-e', program],
            kind='structural-parser', maximum=10, input=body, env=self.environment,
            capture_output=True, check=False)
        require(result.returncode == 0 and isinstance(result.stdout, bytes) and 0 < len(result.stdout) <= 2 * 1024 * 1024,
                'Qualified claim structural parser is unavailable or exceeded its byte bound')
        self.validate()
        value = strict_json(result.stdout, max_bytes=2 * 1024 * 1024)
        require(isinstance(value, dict), 'Claim workflow/action source must be a structural object')
        return value
