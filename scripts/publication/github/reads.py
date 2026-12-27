"""Read admitted immutable proof sources under the shared observation budget."""
from __future__ import annotations
import hashlib
import importlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import time

from scripts.io.json import strict_json
from scripts.publication.credentials import require


def source_readers(root, profile, native):
    policy = profile['policy'];token = os.environ.get('BIJUX_PUBLICATION_READ_TOKEN', '')
    require(bool(token), 'Dedicated read-only publication proof credential is unavailable')
    api = native.NativeAPI(policy['repository'], token)
    graph = policy.get('closure')
    require(isinstance(graph, dict) and isinstance(graph.get('nodes'), list)
            and 0 < len(graph['nodes']) <= 128, 'Admitted complete source closure is unavailable')
    from scripts.publication.github.source import owning_modules
    closure = importlib.import_module(owning_modules(root)[1].__package__ + '.closure')
    items = []
    for node in graph['nodes']:
        require(isinstance(node, dict), 'Admitted source node is malformed')
        closure.identity(node['repository'], node['revision'], node['path'])
        items.append((node['repository'], node['revision'], node['path']))
        for entrypoint in node.get('implementation', {}):
            items.append((node['repository'], node['revision'], closure.implementation_path(node['path'], entrypoint)))
    allowed = {row[0] for row in items} | {policy['repository'], policy['signer_repository']}
    home = Path(root) / 'artifacts/publication/read-home'
    require(not any(path.is_symlink() for path in (home, *home.parents)), 'Read credential home must be ordinary')
    home.mkdir(parents=True, exist_ok=True, mode=0o700)
    environment = {'PATH': os.environ.get('PATH', '/usr/bin:/bin'), 'HOME': str(home), 'GH_CONFIG_DIR': str(home),
                   'GH_TOKEN': token, 'GH_HOST': 'github.com', 'LANG': 'C', 'LC_ALL': 'C', 'GH_PROMPT_DISABLED': '1'}

    def command(arguments, *, body=None):
        api.reserve()
        result = subprocess.run(['gh', *arguments], input=body, capture_output=True, env=environment,
            timeout=min(30, max(1, api.seconds - (time.monotonic() - api.started))))
        require(result.returncode == 0, 'Read-only proof source transport is unavailable')
        api.bytes += len(result.stdout)
        require(len(result.stdout) <= 16 * 1024 * 1024 and api.bytes <= api.bytes_limit
                and time.monotonic() - api.started < api.seconds, 'Proof source observation budget exhausted')
        return result.stdout

    cache = {}
    def batch(requests):
        fields = []
        for index, (repository, revision, path) in enumerate(requests):
            require(repository in allowed and re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', repository)
                    and re.fullmatch(r'[a-f0-9]{40}', revision) and isinstance(path, str)
                    and not path.startswith('/') and not any(part in {'', '.', '..'} for part in path.split('/')),
                    'Admitted immutable source object is malformed')
            owner, name = repository.split('/');parent = PurePosixPath(path).parent.as_posix()
            expression = revision + (':' + parent if parent != '.' else ':')
            fields.append('r' + str(index) + ':repository(owner:' + json.dumps(owner) + ',name:' + json.dumps(name) + '){'
                'commit:object(expression:' + json.dumps(revision) + '){__typename oid}'
                'blob:object(expression:' + json.dumps(revision + ':' + path) + '){...on Blob{oid byteSize isBinary isTruncated text}}'
                'parent:object(expression:' + json.dumps(expression) + '){...on Tree{entries{name mode oid type}}}}')
        response = strict_json(command(['api', 'graphql', '--method', 'POST', '--input', '-'],
            body=json.dumps({'query': 'query {' + ' '.join(fields) + '}'}).encode()), max_bytes=16 * 1024 * 1024)
        require(isinstance(response, dict) and not response.get('errors') and isinstance(response.get('data'), dict),
                'Complete immutable source graph read is unavailable')
        for index, key in enumerate(requests):
            row = response['data'].get('r' + str(index));repository, revision, path = key
            require(isinstance(row, dict) and row.get('commit') == {'__typename': 'Commit', 'oid': revision},
                    'Proof source revision is not the admitted exact commit')
            blob = row.get('blob');parent = row.get('parent')
            require(isinstance(blob, dict) and isinstance(parent, dict) and isinstance(parent.get('entries'), list),
                    'Proof source blob or physical parent is unavailable')
            entries = [entry for entry in parent['entries'] if entry.get('name') == PurePosixPath(path).name]
            require(len(entries) == 1 and entries[0].get('mode') in {33188, 33261, '100644', '100755'}
                    and entries[0].get('type') == 'blob' and entries[0].get('oid') == blob.get('oid')
                    and blob.get('isBinary') is False and type(blob.get('byteSize')) is int
                    and 0 < blob['byteSize'] <= 16 * 1024 * 1024 and type(blob.get('isTruncated')) is bool,
                    'Proof source alias, type, object identity or size differs')
            if blob['isTruncated']:
                body = command(['api', '--allow-escape-sequences', '--method', 'GET',
                    'repos/' + repository + '/git/blobs/' + blob['oid'], '--header', 'Accept: application/vnd.github.raw+json'])
            else:
                require(isinstance(blob.get('text'), str), 'Complete proof source text is unavailable')
                body = blob['text'].encode()
            require(len(body) == blob['byteSize'] and hashlib.sha1(b'blob ' + str(len(body)).encode() + b'\0' + body).hexdigest() == blob['oid'],
                    'Immutable physical proof source bytes differ')
            cache[key] = body
    items = list(dict.fromkeys(items))
    for index in range(0, len(items), 8):
        batch(items[index:index + 8])

    def source_bytes(repository, revision, path):
        key = (repository, revision, path)
        if key not in cache:
            batch([key])
        return cache[key]

    def metadata(repository):
        require(repository in allowed, 'Numeric ownership read left the admitted closure')
        return strict_json(command(['api', '--method', 'GET', 'repos/' + repository]))
    return api, source_bytes, metadata
