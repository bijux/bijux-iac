"""Resolve one publisher from its complete immutable workflow directory."""
from __future__ import annotations

import base64
import hashlib
import re

from scripts.inventory.authority import GITHUB_IDENTITIES
from scripts.inventory.publication import WORKFLOWS, workflow_policy
from scripts.io.json import MAX_JSON_BYTES


def read_publisher(read, repository: str, workflow: str, commit: str, *, policy=None) -> tuple[str, dict]:
    if (repository not in GITHUB_IDENTITIES or workflow not in WORKFLOWS
            or not isinstance(commit, str) or not re.fullmatch(r'[0-9a-f]{40}', commit)):
        raise ValueError('publisher discovery requires an exact family source')
    prefix = f'repos/bijux/{repository}'
    source = read(f'{prefix}/git/commits/{commit}')
    if (not isinstance(source, dict) or source.get('sha') != commit
            or not isinstance(source.get('tree'), dict)
            or not isinstance(source['tree'].get('sha'), str)
            or not re.fullmatch(r'[0-9a-f]{40}', source['tree']['sha'])):
        raise ValueError('publisher commit tree identity is unavailable')

    def listing(tree_sha):
        tree = read(f'{prefix}/git/trees/{tree_sha}')
        if (not isinstance(tree, dict) or tree.get('sha') != tree_sha or tree.get('truncated') is not False
                or not isinstance(tree.get('tree'), list) or len(tree['tree']) > 100000):
            raise ValueError('complete publisher directory is unavailable')
        rows, seen = tree['tree'], set()
        for row in rows:
            if (not isinstance(row, dict) or not isinstance(row.get('path'), str)
                    or not row['path'] or '/' in row['path'] or row['path'] in {'.', '..'}
                    or row['path'] in seen):
                raise ValueError('publisher directory has missing or duplicate names')
            seen.add(row['path'])
        return rows

    tree_sha = source['tree']['sha']
    for component in ('.github', 'workflows'):
        matches = [row for row in listing(tree_sha) if row['path'] == component]
        if (len(matches) != 1 or matches[0].get('type') != 'tree'
                or matches[0].get('mode') != '040000' or not isinstance(matches[0].get('sha'), str)
                or not re.fullmatch(r'[0-9a-f]{40}', matches[0]['sha'])):
            raise ValueError('publisher directory chain is unavailable')
        tree_sha = matches[0]['sha']

    candidates = []
    accepted = {f'{workflow}.{extension}' for extension in ('yml', 'yaml')}
    for entry in listing(tree_sha):
        if entry['path'] in accepted:
            candidates.append(entry)
    if len(candidates) != 1:
        raise ValueError('publisher filename is missing or ambiguous')
    entry = candidates[0]
    if (entry.get('type') != 'blob' or entry.get('mode') != '100644'
            or not isinstance(entry.get('sha'), str) or not re.fullmatch(r'[0-9a-f]{40}', entry['sha'])):
        raise ValueError('publisher must be an ordinary immutable source file')
    path = '.github/workflows/' + entry['path']
    content = read(f'{prefix}/contents/{path}?ref={commit}')
    if (not isinstance(content, dict) or content.get('type') != 'file'
            or content.get('path') != path or content.get('sha') != entry['sha']
            or content.get('encoding') != 'base64' or not isinstance(content.get('content'), str)
            or len(content['content']) > 2 * MAX_JSON_BYTES):
        raise ValueError('publisher content identity differs from the admitted tree')
    try:
        body = base64.b64decode(content['content'].replace('\n', '').replace('\r', ''), validate=True)
    except ValueError:
        raise ValueError('publisher content is not canonical base64') from None
    if (len(body) > MAX_JSON_BYTES
            or hashlib.sha1(b'blob ' + str(len(body)).encode() + b'\0' + body).hexdigest() != entry['sha']):
        raise ValueError('publisher content differs from its immutable blob identity')
    policy = workflow_policy() if policy is None else policy
    document = policy.parse_workflow(body, path)
    if not isinstance(document, dict):
        raise ValueError('publisher workflow must be an object')
    return entry['path'], document
