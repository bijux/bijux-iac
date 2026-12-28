"""Represent provider responses while exercising the actual finite census."""
from __future__ import annotations
import copy
from urllib.parse import urlsplit

from scripts.governance.transition.isolated import contracts


class Provider:
    def __init__(self, repository='bijux/bijux-std-qualification'):
        self.repository = repository; self.prefix = 'repos/' + repository
        self.metadata = {'id': contracts.TARGETS[repository], 'full_name': repository,
                         'owner': {'id': contracts.OWNER}, 'private': False, 'default_branch': 'main', 'archived': False, 'disabled': False}
        self.main = 'a' * 40; self.head = 'b' * 40
        self.rulesets = [{'id': 7, 'source': repository, 'source_type': 'Repository',
            'name': 'preserved main custody', 'target': 'branch', 'enforcement': 'active',
            'conditions': {'ref_name': {'include': ['~DEFAULT_BRANCH'], 'exclude': []}},
            'bypass_actors': [], 'rules': [{'type': 'deletion'}, {'type': 'non_fast_forward'}]}]
        self.effective = []; self.actions = {'enabled': True, 'allowed_actions': 'all'}
        self.permissions = {'default_workflow_permissions': 'read', 'can_approve_pull_request_reviews': False}
        self.workflows = [{'id': 9, 'name': 'preserved helper', 'path': '.github/workflows/helper.yml', 'state': 'active'}]
        self.calls = []; self.status = {}; self.hook = None

    def read_response(self, provider, path):
        self.calls.append((provider, path)); assert provider == 'github'
        if self.hook is not None: self.hook(path)
        parsed = urlsplit(path); suffix = parsed.path.removeprefix(self.prefix)
        if suffix == '': body = self.metadata
        elif suffix.startswith('/git/ref/heads/'):
            branch = suffix.removeprefix('/git/ref/heads/')
            assert branch in {'main', contracts.BRANCH}
            body = {'ref': 'refs/heads/' + branch,
                    'object': {'type': 'commit', 'sha': self.main if branch == 'main' else self.head}}
        elif suffix == '/rulesets': body = self.rulesets
        elif suffix.startswith('/rulesets/'):
            body = next(row for row in self.rulesets if row['id'] == int(suffix.rsplit('/', 1)[1]))
        elif suffix == '/rules/branches/' + contracts.BRANCH: body = self.effective
        elif suffix == '/actions/permissions': body = self.actions
        elif suffix == '/actions/permissions/workflow': body = self.permissions
        elif suffix == '/actions/workflows': body = {'total_count': len(self.workflows), 'workflows': self.workflows}
        else: raise AssertionError(path)
        return {'status': self.status.get(suffix, 200), 'pagination': {}, 'body': copy.deepcopy(body)}
