"""Complete source declarations for producer-selection contracts."""
import base64
import json

BLOB = 'e' * 40
PATHS = ('bijux-std', 'github-policy', 'pr-approval-policy', 'verify')


def producer_source(context, commit, *, main, number=1):
    workflow, name = ('verify', 'repo / verify') if context == 'verification-ready' else (
        ('pr-approval-policy', 'pr approval') if context == 'policy / pr approval' else (
            ('github-policy', 'github policy') if context == 'policy / github' else ('bijux-std', 'bijux standards')))
    return {'workflow_id': 31, 'workflow_path': f'.github/workflows/{workflow}.yml',
            'workflow_name': name, 'workflow_blob_sha': BLOB, 'run_id': 21, 'run_attempt': 2,
            'job_id': 41, 'event': 'push' if commit == main else 'pull_request',
            'head_branch': 'main' if commit == main else 'feature',
            'pull_requests': [] if commit == main else [number], 'repository_id': 1200062971}


def manifest_response(policy):
    manifest = {'repositories': [{'name': 'bijux-canon', 'workflow_execution_policy': policy,
        'workflow_allowlist': ['github-policy', 'pr-approval-policy'],
        'workflow_wrappers': {'verify': {'name': 'repo / verify'}},
        'additional_required_status_checks': [{'context': 'verification-ready', 'workflow': 'repo / verify'}]}]}
    return {'encoding': 'base64', 'content': base64.b64encode(json.dumps(manifest).encode()).decode()}


def workflow_directory():
    return [{'type': 'file', 'path': f'.github/workflows/{name}.yml', 'name': f'{name}.yml', 'sha': BLOB}
            for name in PATHS]
