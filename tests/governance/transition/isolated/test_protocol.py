"""Represent exact provider effects and durable refusal boundaries without live writes."""
from __future__ import annotations
import copy
import unittest

from scripts.governance.transition.isolated import contracts, observation, policy, protocol
from scripts.governance.transition.observations import Census
from tests.governance.transition.isolated.fixtures import Provider


class RehearsalProvider(Provider):
    def __init__(self):
        super().__init__(); self.writes = []; self.fail_after_write = False

    def read_response(self, provider, path):
        self.effective = [{**copy.deepcopy(rule), 'ruleset_id': row['id'],
            'ruleset_source': self.repository, 'ruleset_source_type': 'Repository'}
            for row in self.rulesets if row.get('conditions') == contracts.CONDITIONS
            for rule in row['rules']]
        return super().read_response(provider, path)

    def read(self, path): return self.read_response('github', path)['body']

    def write(self, method, path, body):
        self.writes.append((method, path, copy.deepcopy(body)))
        assert path.startswith(self.prefix + '/rulesets')
        if method == 'POST':
            row = {**copy.deepcopy(body), 'id': max(row['id'] for row in self.rulesets) + 1,
                   'source': self.repository, 'source_type': 'Repository'}
            self.rulesets.append(row); result = copy.deepcopy(row)
        else:
            identifier = int(path.rsplit('/', 1)[1]); row = next(row for row in self.rulesets if row['id'] == identifier)
            if method == 'PUT': row.update(copy.deepcopy(body)); result = copy.deepcopy(row)
            else: assert method == 'DELETE'; self.rulesets.remove(row); result = None
        if self.fail_after_write: raise ConnectionError('represented lost acknowledgement')
        return result


class IsolatedProtocolTests(unittest.TestCase):
    def setUp(self):
        self.provider = RehearsalProvider(); self.records = []; self.claimed = set(); self.unknown = False

    def observe(self, repository=None):
        return observation.observe(Census(self.provider), repository or self.provider.repository)

    def claim(self, value):
        if self.unknown or value['sha256'] in self.claimed: return False
        self.claimed.add(value['sha256']); return True

    def retain(self, value):
        self.records.append(copy.deepcopy(value))
        if value['state'] == 'unknown': self.unknown = True

    def execute(self, value, **callbacks):
        return protocol.execute(value, **{'read': self.provider.read, 'write': self.provider.write,
            'observe_current': self.observe, 'admit': lambda value: True, 'claim': self.claim,
            'retain': self.retain, **callbacks})

    def act(self, operation, **kwargs):
        value = protocol.plan(self.provider.repository, self.observe(), operation, **kwargs)
        return self.execute(value)

    def legacy(self):
        self.act('install-rehearsal-history'); self.act('install-rehearsal-legacy')
        return self.observe()

    def test_freeze_and_recovery_keep_history_main_unrelated_rules_and_settings(self):
        retained = self.legacy(); history = policy.selected(retained, 'history')
        self.act('freeze-rehearsal-legacy')
        frozen = self.observe(); policy.image(policy.selected(frozen, 'legacy'), self.provider.repository, 'legacy', frozen=True)
        self.act('restore-rehearsal-legacy', retained=retained)
        self.assertEqual(self.observe(), retained); self.assertEqual(policy.selected(self.observe(), 'history'), history)
        self.assertTrue(all(path.startswith(self.provider.prefix + '/rulesets') for _, path, _ in self.provider.writes))
        self.assertEqual(self.provider.rulesets[0]['conditions']['ref_name']['include'], ['~DEFAULT_BRANCH'])

    def test_distinct_prospective_policy_retirement_and_same_native_id_freeze_preserve_new_history(self):
        old = self.legacy(); legacy_id = policy.selected(old, 'legacy')['id']
        self.act('freeze-rehearsal-legacy'); self.act('install-rehearsal-native')
        self.assertNotEqual(policy.selected(self.observe(), 'native')['id'], legacy_id)
        self.act('retire-rehearsal-legacy'); retained = self.observe()
        native_id = policy.selected(retained, 'native')['id']; self.provider.head = 'c' * 40
        result = self.act('freeze-rehearsal-native', retained=retained, retired_legacy_id=legacy_id)
        self.assertEqual(result['resource']['id'], native_id); self.assertEqual(self.provider.head, 'c' * 40)
        self.assertEqual(self.provider.main, old['main_sha']); self.assertIsNone(policy.selected(self.observe(), 'legacy'))
        self.assertFalse(result['production_authority']); self.assertFalse(result['native_writer_resume'])
        with self.assertRaises(ValueError):
            protocol.plan(self.provider.repository, self.observe(), 'restore-rehearsal-legacy', retained=old)
        with self.assertRaises(ValueError): protocol.plan(self.provider.repository, self.observe(), 'resume-native-writer')

    def test_interruption_between_replacement_keeps_fence_and_refuses_uncertain_replay(self):
        self.legacy(); self.act('freeze-rehearsal-legacy'); self.provider.fail_after_write = True
        value = protocol.plan(self.provider.repository, self.observe(), 'install-rehearsal-native')
        with self.assertRaises(ConnectionError): self.execute(value)
        self.assertEqual(self.records[-1]['state'], 'unknown'); self.assertFalse(self.records[-1]['retry_allowed'])
        self.assertEqual(policy.selected(self.observe(), 'legacy')['rules'], [{'type': 'update'}])
        with self.assertRaises(ValueError): self.execute(value)
        with self.assertRaises(ValueError):
            protocol.plan(self.provider.repository, self.observe(), 'install-rehearsal-native')

    def test_recovery_removes_only_prospective_native_before_restoring_legacy(self):
        retained = self.legacy(); self.act('freeze-rehearsal-legacy'); self.act('install-rehearsal-native')
        with self.assertRaises(ValueError):
            protocol.plan(self.provider.repository, self.observe(), 'restore-rehearsal-legacy', retained=retained)
        self.act('remove-rehearsal-native'); self.act('restore-rehearsal-legacy', retained=retained)
        self.assertEqual(self.observe(), retained)

    def test_stale_plan_changed_base_and_denied_admission_never_write(self):
        self.legacy(); value = protocol.plan(self.provider.repository, self.observe(), 'freeze-rehearsal-legacy')
        for field in ('head', 'main'):
            original = getattr(self.provider, field); setattr(self.provider, field, 'd' * 40)
            count = len(self.provider.writes)
            with self.subTest(field=field), self.assertRaises(ValueError): self.execute(value)
            self.assertEqual(len(self.provider.writes), count); setattr(self.provider, field, original)
        with self.assertRaises(ValueError): self.execute(value, admit=lambda value: False)
        self.assertNotIn(value['sha256'], self.claimed)

    def test_changed_unrelated_policy_or_settings_after_admission_refuses_before_claim(self):
        self.legacy(); value = protocol.plan(self.provider.repository, self.observe(), 'freeze-rehearsal-legacy')
        def admitted(proposal): self.provider.permissions['default_workflow_permissions'] = 'write'; return True
        count = len(self.provider.writes)
        with self.assertRaises(ValueError): self.execute(value, admit=admitted)
        self.assertEqual(len(self.provider.writes), count); self.assertNotIn(value['sha256'], self.claimed)

    def test_digest_recomputed_main_or_wildcard_descriptor_cannot_broaden_owned_mutation(self):
        from scripts.governance.transition.requests import digest
        self.legacy(); original = protocol.plan(self.provider.repository, self.observe(), 'freeze-rehearsal-legacy')
        for field, changed in (('ref', 'refs/heads/main'), ('endpoint', self.provider.prefix + '/actions/permissions'),
                               ('body', {'conditions': {'ref_name': {'include': ['refs/heads/*'], 'exclude': []}}})):
            value = copy.deepcopy(original); value[field] = changed; value.pop('sha256'); value['sha256'] = digest(value)
            count = len(self.provider.writes)
            with self.subTest(field=field), self.assertRaises(ValueError): self.execute(value)
            self.assertEqual(len(self.provider.writes), count)

    def test_actual_policy_models_strict_pr_and_two_contexts_with_no_native_bypass(self):
        legacy = policy.body('legacy'); native = policy.body('native')
        self.assertEqual(legacy['bypass_actors'], [{'actor_type': 'User', 'actor_id': 222414480, 'bypass_mode': 'always'}])
        self.assertEqual(native['bypass_actors'], [])
        for body, expected in ((legacy, contracts.LEGACY), (native, contracts.NATIVE)):
            self.assertEqual(body['conditions'], contracts.CONDITIONS)
            self.assertTrue(any(row['type'] == 'pull_request' for row in body['rules']))
            checks = next(row['parameters'] for row in body['rules'] if row['type'] == 'required_status_checks')
            self.assertTrue(checks['strict_required_status_checks_policy']); self.assertFalse(checks['do_not_enforce_on_create'])
            self.assertEqual(checks['required_status_checks'], [{'context': name, 'integration_id': 15368}
                             for name in (contracts.ADMISSION, expected)])
