"""Authenticate infrastructure scopes through immutable source hashes."""
import copy
import hashlib
import json
import unittest

from scripts.validation.github import collector, receipts, completion
from scripts.validation.github.contracts import SCOPE_TRANSITIONS, DUTIES, GOVERNANCE
from tests.validation.test_collector import CollectorTests, encoded


class ScopeTransitionTests(unittest.TestCase):
    def setUp(self):
        fixture = CollectorTests()
        fixture.setUp()
        self.config = {**fixture.config, 'schema': 3,
                       'public_read_authentication': 'native-job-token-public-read',
                       'standard': SCOPE_TRANSITIONS[0]['standard'],
                       'plan_scope': list(SCOPE_TRANSITIONS[0]['plan_scope']),
                       'scope_transitions': copy.deepcopy(list(SCOPE_TRANSITIONS))}
        self.identity = {'tested_source': {'revision': 'd' * 40}}
        self.inputs = {'inventory/repositories.json': '', '.github/standards/bijux-std.sha': ''}

    def source(self, contract):
        return {'inventory/repositories.json': contract['inventory_sha256'],
                '.github/standards/bijux-std.sha': contract['standard_pin_sha256']}

    def test_accepted_standard_refresh_retains_the_unregistered_product_scope(self):
        refreshed = SCOPE_TRANSITIONS[-1]
        expected = '86ab3958f2a10bde9f8dcddaf7045247f811cd8e'
        self.assertEqual(refreshed['standard'], expected)
        self.assertEqual(refreshed['standard_pin_sha256'], hashlib.sha256((expected+'\n').encode()).hexdigest())
        self.assertEqual(refreshed['inventory_sha256'], SCOPE_TRANSITIONS[-2]['inventory_sha256'])
        self.assertEqual(refreshed['plan_scope'], SCOPE_TRANSITIONS[-2]['plan_scope'])
        self.assertNotIn('bijux-ro-crate-node', refreshed['plan_scope'])

    def test_only_exact_source_bound_contracts_are_selected(self):
        collector.contract(self.config)
        for contract in SCOPE_TRANSITIONS:
            with self.subTest(standard=contract['standard']):
                selected = collector.select_transition(self.config, self.source(contract))
                self.assertEqual(selected['standard'], contract['standard'])
                self.assertEqual(selected['plan_scope'], contract['plan_scope'])
        for inputs in ({}, {'inventory/repositories.json': SCOPE_TRANSITIONS[0]['inventory_sha256'],
                            '.github/standards/bijux-std.sha': SCOPE_TRANSITIONS[1]['standard_pin_sha256']},
                       {**self.source(SCOPE_TRANSITIONS[1]), 'inventory/repositories.json': 'a' * 64}):
            with self.subTest(inputs=inputs), self.assertRaises(ValueError):
                collector.select_transition(self.config, inputs)

    def test_collector_binds_selected_scopes_to_original_duty_receipts(self):
        for transition in SCOPE_TRANSITIONS:
            with self.subTest(standard=transition['standard']):
                fixture = CollectorTests()
                fixture.setUp()
                fixture.config = copy.deepcopy(self.config)
                fixture.identity['standard'] = transition['standard']
                fixture.inputs = self.source(transition)
                fixture.plan['scope'] = list(transition['plan_scope'])
                fixture.plan['github_authentication'] = 'native-job-token-public-read'
                fixture.plan['public_reads'] = {'version': 2, 'authentication': 'native-job-token-public-read',
                                                'failures': 0, 'remote_writes': False}
                fixture.plan['plan']['input_digests'] = fixture.inputs
                fixture.plan['plan']['authority_roles']['github_development'] = list(transition['plan_scope'])
                for duty, value in fixture.records.items():
                    value['native']['standard'] = transition['standard']
                    value['input_digests'] = fixture.inputs
                    if duty == 'plan': value['plan'] = fixture.plan
                    fixture.put(duty, value)
                sidecars = []
                for duty, owner in DUTIES.items():
                    item = next(row for row in fixture.inventory if row['name'] == 'iac-duty-' + duty + '-9-1')
                    job = next(row for row in fixture.frame['jobs']['jobs'] if row['name'] == owner)
                    sidecars.append({'duty': duty, 'owner': owner, 'job_id': job['id'],
                        'check_run_url': job['check_run_url'], 'artifact_id': item['id'],
                        'archive_sha256': item['digest'][7:], 'member': duty + '.json',
                        'member_sha256': hashlib.sha256(encoded(fixture.records[duty])).hexdigest()})
                fixture.governance.update(native=fixture.native(GOVERNANCE), artifacts=sidecars,
                                          input_digests=fixture.inputs, plan_summary=fixture.plan)
                fixture.put('governance', fixture.governance)
                result = fixture.collect()
                self.assertEqual(result['native']['standard'], transition['standard'])
                self.assertEqual(result['plan_summary']['scope'], transition['plan_scope'])
                self.assertFalse(result['remote_writes'])

    def test_signed_completion_uses_only_its_authenticated_source_pair(self):
        from tests.validation.test_completion import CompletionTests
        fixture = CompletionTests()
        fixture.setUp()
        for transition in SCOPE_TRANSITIONS:
            with self.subTest(standard=transition['standard']):
                value = copy.deepcopy(fixture.value)
                inputs = self.source(transition)
                value['input_digests'] = inputs
                value['native']['standard'] = transition['standard']
                plan = value['plan_summary']
                plan['scope'] = list(transition['plan_scope'])
                plan['github_authentication'] = 'native-job-token-public-read'
                plan['public_reads'] = {'version': 2, 'authentication': 'native-job-token-public-read',
                                        'failures': 0, 'remote_writes': False}
                plan['plan']['input_digests'] = inputs
                plan['plan']['authority_roles']['github_development'] = list(transition['plan_scope'])
                body = json.dumps(value).encode()
                origin = {**fixture.origin, 'subject_sha256': hashlib.sha256(body).hexdigest()}
                result = completion.completed(body, fixture.native, origin, self.config,
                                              population=fixture.fixture.modules[0])
                self.assertEqual(result['validation'], 'passed')
                value['input_digests']['inventory/repositories.json'] = '0' * 64
                body = json.dumps(value).encode()
                origin['subject_sha256'] = hashlib.sha256(body).hexdigest()
                with self.assertRaisesRegex(ValueError, 'reviewed transition'):
                    completion.completed(body, fixture.native, origin, self.config,
                                         population=fixture.fixture.modules[0])

    def test_changed_allowed_contract_or_scope_is_rejected(self):
        for mutate in (lambda x: x['scope_transitions'].pop(),
                       lambda x: x['scope_transitions'][1]['plan_scope'].append('replacement'),
                       lambda x: x.update(standard=SCOPE_TRANSITIONS[1]['standard']),
                       lambda x: x['plan_scope'].pop()):
            config = copy.deepcopy(self.config)
            mutate(config)
            with self.subTest(config=config), self.assertRaises(ValueError):
                collector.contract(config)

    def test_both_exact_plan_receipts_keep_read_only_and_identity_constraints(self):
        for transition in SCOPE_TRANSITIONS:
            scope = transition['plan_scope']
            plan = {'github_authentication': 'anonymous', 'application_ready': False,
                    'remote_writes': False, 'scope': scope, 'public_reads': {'failures': 0},
                    'plan': {'status': 'planned', 'privileged': False, 'remote_writes': False,
                             'commit': 'd' * 40, 'input_digests': self.inputs,
                             'authority_roles': {'github_development': scope,
                                                 'gitlab_development': ['bijux-iac', 'bijux-std']}}}
            value = {'plan': plan, 'input_digests': self.inputs}
            with self.subTest(count=len(scope)):
                receipts.validate_plan(value, self.identity, plan_scope=scope)
                reordered = copy.deepcopy(value)
                reordered['plan']['plan']['authority_roles']['github_development'] = list(reversed(scope))
                receipts.validate_plan(reordered, self.identity, plan_scope=scope)
                for change in ('foreign', 'duplicate', 'writes', 'role'):
                    broken = copy.deepcopy(value)
                    if change == 'foreign': broken['plan']['scope'][0] = 'replacement'
                    elif change == 'duplicate': broken['plan']['scope'][0] = broken['plan']['scope'][1]
                    elif change == 'writes': broken['plan']['remote_writes'] = True
                    else: broken['plan']['plan']['authority_roles']['github_development'].pop()
                    with self.subTest(change=change), self.assertRaises(ValueError):
                        receipts.validate_plan(broken, self.identity, plan_scope=scope)
