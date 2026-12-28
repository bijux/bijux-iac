"""Review event admission remains exact, source-bound and nonreplayable."""
import copy
import unittest

from scripts.governance.transition.github import events

REPOSITORY = 'bijux/bijux-iac'


class EventPolicyTests(unittest.TestCase):
    def setUp(self):
        self.rows = []; self.records = []; self.writes = []; self.enabled = False; self.sha = 'a' * 40

    def plan(self, remove=None):
        return events.plan(REPOSITORY, 1223469411, 'a' * 40, self.rows, remove=remove)

    def read(self, path):
        if path.endswith('/actions/permissions'): return {'enabled': self.enabled}
        if path.endswith('/git/ref/heads/main'): return {'object': {'sha': self.sha}}
        return copy.deepcopy(next(row for row in self.rows if str(row['id']) == path.split('/')[-1]))

    def write(self, method, path, body):
        self.writes.append((method, path, copy.deepcopy(body)))
        if method == 'POST':
            value = {**copy.deepcopy(body), 'id': 42, 'target': 'actions',
                     'source': REPOSITORY, 'source_type': 'Repository'}
            self.rows.append(value); return copy.deepcopy(value)
        self.rows = [row for row in self.rows if str(row['id']) != path.split('/')[-1]]

    def apply(self, proposal, *, admit=lambda value: True, write=None):
        return events.execute(proposal, read=self.read, write=write or self.write,
            observe_current=lambda repository: copy.deepcopy(self.rows), admit=admit,
            claim=lambda value: True, retain=self.records.append)

    def test_exact_owner_and_review_root_events_without_other_execution_grants(self):
        proposal = self.plan(); body = proposal['body']
        self.assertEqual(body['conditions'], {'workflow_path': {
            'include': ['.github/workflows/review-decision.yml'], 'exclude': []}})
        self.assertEqual(body['rules'][0]['parameters']['allowed_actors'], [{'id': 222414480, 'type': 'User'}])
        self.assertEqual(body['rules'][1]['parameters']['allowed_events'], ['pull_request_target', 'pull_request_review'])
        created = self.apply(proposal); self.assertEqual(created['id'], 42)
        self.assertFalse(self.enabled)
        self.apply(self.plan(remove=created)); self.assertEqual(self.rows, [])

    def test_creation_cannot_replay_or_overwrite_an_existing_policy(self):
        self.apply(self.plan())
        with self.assertRaises(ValueError): self.plan()
        with self.assertRaises(ValueError): self.plan(remove={**self.rows[0], 'id': 43})

    def test_actual_execution_source_and_external_decision_are_rechecked(self):
        for field in ('enabled', 'sha'):
            self.setUp(); proposal = self.plan()
            def change(value):
                setattr(self, field, True if field == 'enabled' else 'b' * 40); return True
            with self.subTest(field=field), self.assertRaises(ValueError): self.apply(proposal, admit=change)
            self.assertEqual(self.writes, [])

    def test_inherited_foreign_and_boolean_policy_identity_refuses(self):
        original = {**events.body(REPOSITORY), 'id': 7, 'target': 'actions',
                    'source': REPOSITORY, 'source_type': 'Repository'}
        for field, value in [('id', True), ('source', 'bijux/bijux-std'), ('source_type', 'Organization')]:
            self.rows = [{**original, field: value}]
            with self.subTest(field=field), self.assertRaises(ValueError): self.plan()

    def test_interruption_preserves_unknown_and_never_automatically_replays(self):
        def interrupted(*arguments): raise KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt): self.apply(self.plan(), write=interrupted)
        self.assertEqual(self.records[-1]['state'], 'unknown'); self.assertFalse(self.records[-1]['retry_allowed'])

    def test_unrelated_policy_and_refused_recomputed_scope_cannot_change(self):
        self.rows = [{'id': 3, 'target': 'actions', 'source': REPOSITORY,
                      'source_type': 'Repository', 'name': 'unrelated', 'enforcement': 'active'}]
        original = copy.deepcopy(self.rows[0]); proposal = self.plan()
        self.apply(proposal); self.assertEqual(self.rows[0], original)
        proposal = self.plan(remove=self.rows[-1]); proposal['body'] = {'enforcement': 'disabled'}
        from scripts.governance.transition.requests import digest
        proposal['sha256'] = digest({key: value for key, value in proposal.items() if key != 'sha256'})
        with self.assertRaises(ValueError): self.apply(proposal)
