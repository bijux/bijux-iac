"""Resolve one publisher file from its complete immutable source tree."""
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
    tree = read(f'{prefix}/git/trees/{commit}?recursive=1')
    if (not isinstance(tree, dict) or tree.get('truncated') is not False
            or not isinstance(tree.get('tree'), list) or len(tree['tree']) > 100000):
        raise ValueError('complete publisher tree is unavailable')
    candidates = []
    seen = set()
    accepted = {f'.github/workflows/{workflow}.{extension}' for extension in ('yml', 'yaml')}
    for entry in tree['tree']:
        if (not isinstance(entry, dict) or not isinstance(entry.get('path'), str)
                or entry['path'] in seen):
            raise ValueError('publisher discovery has missing or duplicate paths')
        seen.add(entry['path'])
        if entry['path'] in accepted:
            candidates.append(entry)
    if len(candidates) != 1:
        raise ValueError('publisher filename is missing or ambiguous')
    entry = candidates[0]
    if (entry.get('type') != 'blob' or entry.get('mode') != '100644'
            or not isinstance(entry.get('sha'), str) or not re.fullmatch(r'[0-9a-f]{40}', entry['sha'])):
        raise ValueError('publisher must be an ordinary immutable source file')
    content = read(f'{prefix}/contents/{entry["path"]}?ref={commit}')
    if (not isinstance(content, dict) or content.get('type') != 'file'
            or content.get('path') != entry['path'] or content.get('sha') != entry['sha']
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
    document = policy.parse_workflow(body, entry['path'])
    if not isinstance(document, dict):
        raise ValueError('publisher workflow must be an object')
    return entry['path'].rsplit('/', 1)[-1], document
