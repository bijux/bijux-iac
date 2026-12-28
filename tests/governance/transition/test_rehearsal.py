"""Join real private decisions and journals with the closed isolated protocol."""
import copy
import json
import unittest

from scripts.governance.transition import rehearsal, requests
from scripts.governance.transition.isolated import contracts, observation, policy, protocol
from scripts.governance.transition.observations import Census
from tests.governance.transition.test_controller import Broker
from tests.governance.transition import test_recovery_custody as history_fixtures
from tests.governance.transition.isolated.test_protocol import RehearsalProvider


class RehearsalCustodyTests(unittest.TestCase):
    def setUp(self):
        self.host = history_fixtures.HistoricalCustodyTests(); self.host.setUp(); self.addCleanup(self.host.doCleanups)
        self.fixture = self.host.fixture; self.provider = RehearsalProvider()
        current = self.fixture.current; repository = self.provider.repository
        current['repository'] = repository; current['gitlab'] = {}
        current['isolated'] = observation.observe(Census(self.provider), repository)
        current['github'].update(repository={'id': contracts.TARGETS[repository], 'full_name': repository,
            'owner_id': contracts.OWNER, 'default_branch': 'main'},
            rulesets=copy.deepcopy(self.provider.rulesets), effective_rules=[],
            actions=copy.deepcopy(self.provider.actions), workflow_permissions=copy.deepcopy(self.provider.permissions),
            workflows=copy.deepcopy(self.provider.workflows))
        value = copy.deepcopy(self.fixture.request); value.pop('sha256')
        value.update(repository=contracts.identity(repository), scope='isolated-rehearsal',
                     allowed_operations=sorted(protocol.OPERATIONS), before=copy.deepcopy(current))
        self.fixture.request = requests.seal(value, now=150)
        self.write_decision(120, 190)
        outer = self
        class FixtureBroker(Broker):
            def read(self, provider, path):
                if path.endswith('/git/ref/heads/main'): return {'object': {'sha': outer.provider.main}}
                return super().read(provider, path)
            def write(self, provider, method, path, body):
                assert self.write_enabled is True
                if self.mutation_guard is not None: assert self.mutation_guard() is True
                self.writes.append((provider, method, path, copy.deepcopy(body)))
                self.current['isolated']['branch_sha'] = outer.provider.head
                result = outer.provider.write(method, path, body)
                self.current['github']['rulesets'] = copy.deepcopy(outer.provider.rulesets)
                return result
        self.fixture.broker = FixtureBroker(current)
        self.fixture.observe = self.observe

    def write_decision(self, issued, expiry):
        request = self.fixture.request
        value = {**copy.deepcopy(self.host.record), 'request_sha256': request['sha256'],
                 'repository_id': request['repository']['id'], 'recorded_at': issued, 'expires_at': expiry}
        path = self.host.operator / 'decisions' / (request['sha256'] + '.decision.json')
        path.write_text(json.dumps(value)); path.chmod(0o600)

    def observe(self):
        current = self.fixture.current
        current['isolated'] = observation.observe(Census(self.provider), self.provider.repository)
        historical = current.get('retained_custody')
        if historical is not None:
            current['retained_custody'] = rehearsal.retained(self.host.operator,
                historical['source_request_sha256'], self.provider.repository, operator=current['operator'])
        return copy.deepcopy(current)

    def act(self, operation): return self.fixture.apply(operation)

    def legacy(self):
        self.act('install-rehearsal-history'); self.act('install-rehearsal-legacy')
        return policy.selected(self.observe()['isolated'], 'legacy')['id']

    def test_external_decision_and_actual_journal_restore_exact_legacy_identity(self):
        identifier = self.legacy(); main = self.provider.main
        self.act('freeze-rehearsal-legacy'); self.act('restore-rehearsal-legacy')
        current = self.observe()['isolated']
        self.assertEqual(policy.selected(current, 'legacy')['id'], identifier)
        policy.image(policy.selected(current, 'legacy'), self.provider.repository, 'legacy')
        self.assertEqual(self.provider.main, main)
        self.assertEqual(len(list((self.host.operator / 'intents').glob('*.intent.json'))), 4)

    def test_expired_decision_cannot_mutate_and_new_decision_freezes_preserved_new_history(self):
        identifier = self.legacy(); self.act('freeze-rehearsal-legacy')
        self.act('install-rehearsal-native'); self.act('retire-rehearsal-legacy')
        old = self.fixture.request; current = self.fixture.current
        historical = rehearsal.retained(self.host.operator, old['sha256'], self.provider.repository,
                                         operator=current['operator'])
        self.provider.head = 'f' * 40; self.fixture.now = 225
        with self.assertRaises(ValueError): self.act('freeze-rehearsal-native')
        current['retained_custody'] = historical; before = self.observe()
        value = copy.deepcopy(old); value.pop('sha256')
        value.update(request_id='2' * 32, issued_at=210, expires_at=310, before=before)
        self.fixture.request = requests.seal(value, now=225); self.write_decision(215, 300)
        self.act('freeze-rehearsal-native')
        result = self.observe()['isolated']; native = policy.selected(result, 'native')
        policy.image(native, self.provider.repository, 'native', frozen=True)
        self.assertEqual(native['id'], policy.selected(historical['facts']['native_after_retirement'], 'native')['id'])
        self.assertEqual(result['branch_sha'], 'f' * 40)
        self.assertNotIn(identifier, {row['id'] for row in result['rulesets']})
        self.assertFalse(self.fixture.broker.write_enabled)

    def test_missing_real_decision_and_changed_main_refuse_before_write(self):
        path = self.host.operator / 'decisions' / (self.fixture.request['sha256'] + '.decision.json')
        body = path.read_bytes(); path.unlink()
        with self.assertRaises(ValueError): self.act('install-rehearsal-history')
        path.write_bytes(body); path.chmod(0o600); self.provider.main = 'd' * 40
        with self.assertRaises(ValueError): self.act('install-rehearsal-history')
        self.assertEqual(self.provider.writes, [])
