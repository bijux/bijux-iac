"""Complete source declarations for producer-selection contracts."""
import base64
import hashlib
import json

BLOB = 'e' * 40
PATHS = ('bijux-std', 'github-policy', 'pr-approval-policy', 'verify')


def pr_association(number, head, base, *, branch='feature'):
    repository = {'id': 1200062971, 'name': 'bijux-canon', 'url': 'https://api.github.com/repos/bijux/bijux-canon'}
    return {'number': number, 'head': {'sha': head, 'ref': branch, 'repo': dict(repository)},
            'base': {'sha': base, 'ref': 'main', 'repo': dict(repository)}}


def producer_source(context, commit, *, main, number=1, base='d' * 40):
    workflow, name = ('verify', 'repo / verify') if context == 'verification-ready' else (
        ('pr-approval-policy', 'pr approval') if context == 'policy / pr approval' else (
            ('github-policy', 'github policy') if context == 'policy / github' else ('bijux-std', 'bijux standards')))
    return {'workflow_id': 31, 'workflow_path': f'.github/workflows/{workflow}.yml',
            'workflow_name': name, 'workflow_blob_sha': BLOB, 'run_id': 21, 'run_attempt': 2,
            'job_id': 41, 'event': 'push' if commit == main else 'pull_request',
            'head_branch': 'main' if commit == main else 'feature',
            'pull_requests': [] if commit == main else [number],
            'pull_request_sources': [] if commit == main else [pr_association(number, commit, base)],
            'repository_id': 1200062971}


def manifest_response(policy, *, repository='bijux-canon', commit='a' * 40):
    manifest = {'repositories': [{'name': 'bijux-canon', 'workflow_execution_policy': policy,
        'workflow_allowlist': ['github-policy', 'pr-approval-policy'],
        'workflow_wrappers': {'verify': {'name': 'repo / verify'}},
        'additional_required_status_checks': [{'context': 'verification-ready', 'workflow': 'repo / verify'}]}]}
    raw = json.dumps(manifest).encode()
    sha = hashlib.sha1(b'blob ' + str(len(raw)).encode() + b'\0' + raw).hexdigest()
    path = '.github/standards/repo-config.manifest.json'
    prefix = f'https://api.github.com/repos/bijux/{repository}'
    return {'encoding': 'base64', 'content': base64.b64encode(raw).decode(), 'type': 'file',
            'name': 'repo-config.manifest.json', 'path': path, 'sha': sha, 'size': len(raw),
            'url': f'{prefix}/contents/{path}?ref={commit}', 'git_url': f'{prefix}/git/blobs/{sha}'}


def workflow_directory():
    return [{'type': 'file', 'path': f'.github/workflows/{name}.yml', 'name': f'{name}.yml', 'sha': BLOB}
            for name in PATHS]
