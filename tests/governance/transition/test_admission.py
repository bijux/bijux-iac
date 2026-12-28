"""Represented transition controls; no real-provider qualification is claimed."""
import copy
import unittest

from scripts.governance.transition.github import admission as transport
from tests.governance.transition.fixtures import admission_rows


class AdmissionTransportTests(unittest.TestCase):
    def setUp(self):
        self.rows = admission_rows()
        self.row = self.rows[0]
        self.before = copy.deepcopy(self.row['observed_before'])
        self.history = copy.deepcopy(self.row['history_guard_before'])
        self.repo = self.row['repository']
        self.identifier = transport.TARGETS[self.repo]
        self.state = copy.deepcopy(self.before)
        self.guard = copy.deepcopy(self.history)
        self.writes = []
        self.records = []
        self.claimed = set()

    def read(self, endpoint):
        if endpoint == 'repos/' + self.repo:
            return dict(id=self.identifier, full_name=self.repo, default_branch='main')
        return copy.deepcopy(self.guard if endpoint.endswith('/' + str(self.history['id'])) else self.state)

    def put(self, endpoint, body):
        self.writes.append((endpoint, copy.deepcopy(body)))
        self.state.update(copy.deepcopy(body), updated_at='observed-server-time')

    def proposal(self):
        return transport.plan(self.repo, self.identifier, self.before, self.history)

    def claim(self, proposal):
        if proposal['sha256'] in self.claimed:
            return False
        self.claimed.add(proposal['sha256'])
        return True

    def execute(self, proposal, admit=lambda proposal: True, put=None, retain=None, claim=None):
        return transport.execute(proposal, read=self.read, put=put or self.put,
                                 admit=admit, claim=claim or self.claim, retain=retain or self.records.append)

    def test_both_declared_before_image_shapes_freeze_without_history_or_metadata_loss(self):
        for row in self.rows:
            before = row['observed_before']
            proposal = transport.plan(row['repository'], transport.TARGETS[row['repository']], before,
                                      row['history_guard_before'])
            expected = copy.deepcopy(before)
            expected.update(rules=[{'type': 'update'}], bypass_actors=[])
            self.assertEqual(proposal['after'], expected)
            self.assertEqual(proposal['history'], row['history_guard_before'])
            self.assertEqual(before, row['observed_before'])

    def test_recovery_preserves_every_pr_parameter_including_unrecognized_fields(self):
        pr = next(rule for rule in self.before['rules'] if rule['type'] == 'pull_request')
        pr['parameters']['retained_provider_extension'] = {'reviewers': ['preserve'], 'required': True}
        self.state = copy.deepcopy(self.before)
        frozen = self.execute(self.proposal())
        recovery = transport.plan(self.repo, self.identifier, frozen, self.history, restore=self.before)
        actual = self.execute(recovery)
        self.assertTrue(transport.equivalent(actual, self.before))
        self.assertEqual(self.guard, self.history)
        self.assertEqual([row['state'] for row in self.records], ['intent', 'observed', 'intent', 'observed'])

    def test_stale_admission_or_history_refuses_before_any_write(self):
        for field in ['state', 'guard']:
            self.state, self.guard = copy.deepcopy(self.before), copy.deepcopy(self.history)
            getattr(self, field)['updated_at'] = 'changed'
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.execute(self.proposal())
            self.assertEqual(self.writes, [])

    def test_missing_operator_admission_cannot_write(self):
        for answer in [False, None, 1, 'approved']:
            with self.subTest(answer=answer), self.assertRaises(ValueError):
                self.execute(self.proposal(), admit=lambda proposal: answer)
            self.assertEqual(self.writes, [])

    def test_operator_readback_change_is_rechecked_before_write(self):
        def change(proposal):
            self.state['rules'] = []
            return True
        with self.assertRaises(ValueError):
            self.execute(self.proposal(), admit=change)
        self.assertEqual(self.writes, [])

    def test_descriptor_change_or_deleted_identity_cannot_become_recovery(self):
        proposal = self.proposal()
        proposal['body']['bypass_actors'] = [{'actor_id': 5, 'actor_type': 'RepositoryRole', 'bypass_mode': 'always'}]
        with self.assertRaises(ValueError):
            self.execute(proposal)
        frozen = copy.deepcopy(self.proposal()['after'])
        frozen['id'] += 1
        with self.assertRaises(ValueError):
            transport.plan(self.repo, self.identifier, frozen, self.history, restore=self.before)
        self.assertEqual(self.writes, [])

    def test_lost_response_is_unknown_and_is_never_automatically_replayed(self):
        def uncertain(endpoint, body):
            self.put(endpoint, body)
            raise TimeoutError('acknowledgement unavailable')
        proposal = self.proposal()
        with self.assertRaises(TimeoutError):
            self.execute(proposal, put=uncertain)
        self.assertEqual(len(self.writes), 1)
        self.assertEqual(self.records[-1], {'state': 'unknown', 'sha256': proposal['sha256'], 'retry_allowed': False})
        with self.assertRaises(ValueError):
            self.execute(proposal)
        self.assertEqual(len(self.writes), 1)

    def test_non_timestamp_readback_drift_is_not_reported_as_success(self):
        def incomplete(endpoint, body):
            self.put(endpoint, body)
            self.state['name'] = 'changed-by-provider'
        with self.assertRaises(ValueError):
            self.execute(self.proposal(), put=incomplete)
        self.assertEqual(self.records[-1]['state'], 'unknown')

    def test_uncertain_unapplied_request_cannot_replay_an_unchanged_before_image(self):
        attempts = []
        def uncertain(endpoint, body):
            attempts.append(endpoint)
            raise TimeoutError('request disposition unavailable')
        proposal = self.proposal()
        with self.assertRaises(TimeoutError):
            self.execute(proposal, put=uncertain)
        self.assertEqual(self.state, self.before)
        self.assertEqual(self.records[-1]['state'], 'unknown')
        with self.assertRaises(ValueError):
            self.execute(proposal, put=uncertain)
        self.assertEqual(len(attempts), 1)
        self.assertEqual(self.writes, [])

    def test_unavailable_or_existing_exclusive_intent_refuses_before_put(self):
        for answer in [False, None, 1]:
            with self.subTest(answer=answer), self.assertRaises(ValueError):
                self.execute(self.proposal(), claim=lambda proposal: answer)
        self.assertEqual(self.writes, [])
        self.assertEqual(self.records, [])

    def test_unowned_product_or_hidden_history_cannot_enter_plan(self):
        with self.assertRaises(ValueError):
            transport.plan('bijux/bijux-core', 1, self.before, self.history)
        self.history['rules'] = [{'type': 'deletion'}]
        with self.assertRaises(ValueError):
            self.proposal()


if __name__ == '__main__':
    unittest.main(verbosity=2)
