from __future__ import annotations

import copy
from contextlib import ExitStack
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts.execution import application, receipts
from scripts.execution.decision_binding import canonical_digest, create_review
from scripts.github import ruleset_transport
from scripts.github.identity import require_repository_identity
from scripts.inventory.authority import GITHUB_IDENTITIES
from tests.execution.test_decision_binding import SOURCE
from tests.github.test_ruleset_transport import before_image, inventory


class ApplicationOutcomeTests(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        directory = self.stack.enter_context(tempfile.TemporaryDirectory(dir=application.ROOT / 'artifacts'))
        self.directory = Path(directory)
        self.inv = inventory()
        self.inv['repositories'].append({**copy.deepcopy(self.inv['repositories'][0]), 'name': 'bijux-core'})
        self.inv['repository_settings_defaults'] = {'has_wiki': True}
        for repo in self.inv['repositories']:
            repo['settings'] = {}
        self.images = {name: before_image(name) for name in ('bijux-canon', 'bijux-core')}
        self.live_rules = copy.deepcopy(self.images)
        self.live_settings = {name: {'id': GITHUB_IDENTITIES[name], 'full_name': 'bijux/' + name,
                                    'default_branch': 'main', 'has_wiki': True} for name in self.images}
        self.written = []
        self.snapshots = []
        self.after_write = lambda name: None
        self.interrupt_readback = False
        for name, value in [('validated_inventory', self.inv), ('require_governance_main', None),
                            ('require_ruleset_snapshot', None), ('git_head', SOURCE['sha']),
                            ('input_digests', {'inventory': 'b' * 64}), ('audit', [])]:
            self.stack.enter_context(patch.object(application, name, return_value=value))
        self.stack.enter_context(patch.object(application, 'RECEIPT', self.directory / 'receipt.json'))
        self.stack.enter_context(patch.object(application, 'API_PLAN', self.directory / 'rulesets.json'))
        self.stack.enter_context(patch.object(application, 'gh_api_json', side_effect=self.read_settings))
        self.stack.enter_context(patch.object(ruleset_transport, 'gh_api_json', side_effect=self.read_rules))
        self.stack.enter_context(patch.object(ruleset_transport.subprocess, 'run', side_effect=self.put))
        receipt_writer = application.write_receipt
        def record(receipt):
            receipt_writer(receipt)
            self.snapshots.append(copy.deepcopy(receipt))
        self.stack.enter_context(patch.object(application, 'write_receipt', side_effect=record))
        self.fresh = self.plan(self.images)
        self.review = create_review(copy.deepcopy(self.fresh), SOURCE)
        self.stack.enter_context(patch.object(application, 'read_review_artifact', create=True,
            side_effect=lambda *args, **kwargs: (copy.deepcopy(self.review), {'source': SOURCE, 'artifact_id': 33})))

    def plan(self, images):
        operations = ruleset_transport.api_plan(self.inv, images)
        application.API_PLAN.write_text(json.dumps(operations))
        return {'status': 'planned', 'privileged': True, 'commit': SOURCE['sha'],
                'input_digests': {'inventory': 'b' * 64}, 'transport': 'github-api',
                'api_version': ruleset_transport.API_VERSION, 'settings': application.settings_plan(self.inv),
                'ruleset_before_images': copy.deepcopy(images), 'ruleset_plan': operations,
                'plan_digest': hashlib.sha256(application.API_PLAN.read_bytes()).hexdigest(), 'completed': []}

    def read_settings(self, path):
        return copy.deepcopy(self.live_settings[path.rsplit('/', 1)[1]])

    def read_rules(self, path):
        name = path.split('/')[2]
        if self.interrupt_readback and name in self.written:
            raise KeyboardInterrupt('readback interrupted')
        return copy.deepcopy(self.live_rules[name])

    def put(self, command, **kwargs):
        self.assertIn('PUT', command)
        name = next(part.split('/')[2] for part in command if part.startswith('repos/'))
        # A durable operation intent must precede anything that could send a PUT.
        self.assertIn('operations', self.snapshots[-1], 'remote PUT lacks a durable operation intent')
        self.assertEqual(self.snapshots[-1]['operations']['ruleset:' + name]['state'], 'intent-recorded')
        self.live_rules[name].update(json.loads(kwargs['input']))
        self.live_rules[name]['updated_at'] = 'observed-server-time'
        self.written.append(name)
        self.after_write(name)

    def apply(self, receipt=None):
        application.apply(self.fresh if receipt is None else receipt, reviewed_run='101', reviewed_attempt='1',
                          reviewed_digest=canonical_digest(self.review))

    def test_unchanged_reviewed_baseline_converges_after_each_full_readback(self):
        self.apply()
        self.assertEqual(self.written, ['bijux-canon', 'bijux-core'])
        self.assertEqual(self.fresh['status'], 'applied')
        self.assertEqual(self.fresh['outstanding'], [])
        for name in self.written:
            self.assertEqual(self.fresh['operations']['ruleset:' + name]['state'], 'observed-converged')
        self.assertEqual(self.fresh['attempted'], ['ruleset:bijux-canon', 'ruleset:bijux-core'])

    def test_reviewed_settings_drift_persists_refusal_before_any_operation(self):
        application.write_receipt(self.fresh)
        self.live_settings['bijux-canon']['has_wiki'] = False
        with self.assertRaisesRegex(ValueError, 'live settings changed'):
            self.apply()
        final = json.loads(application.RECEIPT.read_bytes())
        self.assertEqual(final['status'], 'application-refused')
        self.assertIn('live settings changed', final['error'])
        self.assertEqual(final['attempted'], [])
        self.assertIs(final['remote_writes'], False)
        self.assertEqual(self.written, [])

    def test_reviewed_ruleset_drift_persists_refusal_before_any_operation(self):
        application.write_receipt(self.fresh)
        with patch.object(application, 'require_ruleset_snapshot', side_effect=ValueError('ruleset changed after review')):
            with self.assertRaisesRegex(ValueError, 'ruleset changed after review'):
                self.apply()
        final = json.loads(application.RECEIPT.read_bytes())
        self.assertEqual(final['status'], 'application-refused')
        self.assertIn('ruleset changed', final['error'])
        self.assertEqual(final['attempted'], [])
        self.assertIs(final['remote_writes'], False)
        self.assertEqual(self.written, [])

    def test_interrupted_preoperation_read_is_terminal_without_attempts(self):
        with patch.object(application, 'settings_plan', side_effect=KeyboardInterrupt('settings interrupted')):
            with self.assertRaises(KeyboardInterrupt):
                self.apply()
        final = json.loads(application.RECEIPT.read_bytes())
        self.assertEqual(final['status'], 'interrupted')
        self.assertEqual(final['attempted'], [])
        self.assertIs(final['remote_writes'], False)
        self.assertEqual(self.written, [])

    def test_entry_capacity_refuses_before_remote_write(self):
        application.write_receipt(self.fresh)
        # Two further states can retain applying/intent but cannot retain readback.
        with patch.object(receipts, 'MAX_HISTORY_ENTRIES', 3):
            with self.assertRaisesRegex(ValueError, 'bound|capacity'):
                self.apply()
        self.assertEqual(self.written, [])

    def test_byte_capacity_refuses_before_remote_write(self):
        from scripts.execution.receipt_outcomes import prepare_outcomes, record_intent
        application.write_receipt(self.fresh)
        projected = copy.deepcopy(self.fresh)
        application.bind_review(projected, self.review, canonical_digest(self.review), SOURCE)
        projected['review_artifact'] = {'source': SOURCE, 'artifact_id': 33}
        prepare_outcomes(projected, projected['ruleset_plan'])
        def size(value):
            return len((json.dumps(value, indent=2, sort_keys=True) + '\n').encode())
        available = size(projected)
        record_intent(projected, projected['ruleset_plan'][0])
        available += size(projected)
        existing = sum(p.stat().st_size for p in (self.directory / 'receipt-history').iterdir())
        with patch.object(receipts, 'MAX_HISTORY_BYTES', existing + available):
            with self.assertRaisesRegex(ValueError, 'bound|capacity'):
                self.apply()
        self.assertEqual(self.written, [])

    def test_reserved_capacity_preserves_intent_and_terminal_failure(self):
        application.write_receipt(self.fresh)
        history = self.directory / 'receipt-history'
        count = len(list(history.iterdir()))
        size = sum(p.stat().st_size for p in history.iterdir())
        publications = 2 * len(self.fresh['ruleset_plan']) + 2
        def fail_after_write(name):
            raise ValueError('simulated lost acknowledgement')
        self.after_write = fail_after_write
        with patch.object(receipts, 'MAX_HISTORY_ENTRIES', count + publications), \
                patch.object(receipts, 'MAX_HISTORY_BYTES', size + publications * receipts.MAX_JSON_BYTES):
            with self.assertRaisesRegex(ValueError, 'lost acknowledgement'):
                self.apply()
        final = json.loads(application.RECEIPT.read_bytes())
        self.assertEqual(final['status'], 'failed')
        self.assertEqual(final['operations']['ruleset:bijux-canon']['state'], 'uncertain')
        self.assertEqual(self.written, ['bijux-canon'])
        retained = [json.loads(p.read_bytes()) for p in history.iterdir()]
        self.assertTrue(any(v.get('operations', {}).get('ruleset:bijux-canon', {}).get('state') == 'intent-recorded'
                            for v in retained))

    def test_later_target_drift_stops_its_write_and_preserves_uncertainty_despite_green_audit(self):
        def drift(name):
            if name == 'bijux-canon':
                self.live_rules['bijux-core']['enforcement'] = 'disabled'
        self.after_write = drift
        with self.assertRaisesRegex(ValueError, 'immediately before'):
            self.apply()
        self.assertEqual(self.written, ['bijux-canon'])
        self.assertIn('ruleset:bijux-canon', self.fresh['completed'])
        self.assertIn('ruleset:bijux-core', self.fresh['outstanding'])
        self.assertEqual(self.fresh['operations']['ruleset:bijux-core']['state'], 'uncertain')
        self.assertEqual(self.snapshots[-1]['operations']['ruleset:bijux-core']['state'], 'uncertain')

    def test_each_target_settings_are_reread_after_earlier_operations(self):
        def drift(name):
            if name == 'bijux-canon':
                self.live_settings['bijux-core']['has_wiki'] = False
        self.after_write = drift
        with self.assertRaisesRegex(ValueError, 'settings changed immediately before'):
            self.apply()
        self.assertEqual(self.written, ['bijux-canon'])
        self.assertNotIn('ruleset:bijux-core', self.fresh['attempted'])
        self.assertIn('ruleset:bijux-core', self.fresh['outstanding'])

    def test_interrupted_readback_is_retained_and_restart_needs_a_new_review(self):
        self.interrupt_readback = True
        with self.assertRaises(KeyboardInterrupt):
            self.apply()
        self.assertEqual(self.written, ['bijux-canon'])
        self.assertEqual(self.fresh['operations']['ruleset:bijux-canon']['state'], 'uncertain')
        self.assertNotIn('ruleset:bijux-canon', self.fresh['completed'])
        with self.assertRaisesRegex(ValueError, 'successful privileged preflight'):
            self.apply()
        self.interrupt_readback = False
        fresh = self.plan(self.live_rules)
        application.write_receipt(fresh)
        with self.assertRaisesRegex(ValueError, 'new reviewed decision'):
            self.apply(fresh)
        history = [json.loads(path.read_text()) for path in (self.directory / 'receipt-history').glob('*.json')]
        self.assertTrue(any(item.get('status') == 'interrupted' for item in history))
        self.assertTrue(any(item.get('operations', {}).get('ruleset:bijux-canon', {}).get('state') == 'intent-recorded'
                            for item in history))
        self.assertEqual(self.written, ['bijux-canon'])

    def test_observed_no_ops_never_claim_possible_remote_writes(self):
        self.live_rules = {operation['repository']: copy.deepcopy(operation['after']) for operation in self.fresh['ruleset_plan']}
        fresh = self.plan(self.live_rules)
        self.review = create_review(copy.deepcopy(fresh), SOURCE)
        self.apply(fresh)
        self.assertEqual(self.written, [])
        self.assertEqual(fresh['outstanding'], [])
        for outcome in fresh['operations'].values():
            self.assertEqual(outcome, {'state': 'observed-converged', 'write_may_have_occurred': False})

    def test_abrupt_process_exit_retains_prewrite_intent_without_claiming_convergence(self):
        import os
        import shutil
        import subprocess
        import sys
        program = '''
import os
from tests.execution.test_application_outcomes import ApplicationOutcomeTests
case = ApplicationOutcomeTests()
case.setUp()
print(case.directory, flush=True)
case.after_write = lambda name: os._exit(73)
case.apply()
'''
        with subprocess.Popen([sys.executable, '-c', program], cwd=application.ROOT,
                              env={**os.environ, 'PYTHONPYCACHEPREFIX': str(application.ROOT / 'artifacts/python/pycache')},
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as process:
            output, errors = process.communicate(timeout=10)
        self.assertEqual(process.returncode, 73, errors)
        directory = Path(output.strip())
        self.assertEqual(directory.parent, application.ROOT / 'artifacts')
        try:
            receipt = json.loads((directory / 'receipt.json').read_text())
            self.assertEqual(receipt['status'], 'applying')
            self.assertEqual(receipt['operations']['ruleset:bijux-canon'],
                             {'state': 'intent-recorded', 'write_may_have_occurred': True})
            self.assertNotIn('ruleset:bijux-canon', receipt['completed'])
            self.assertIn('ruleset:bijux-canon', receipt['outstanding'])
            history = [json.loads(path.read_text()) for path in (directory / 'receipt-history').glob('*.json')]
            self.assertTrue(any(item.get('operations', {}).get('ruleset:bijux-canon', {}).get('state') == 'pending'
                                for item in history))
        finally:
            shutil.rmtree(directory)

    def test_interrupted_final_audit_cannot_publish_a_successful_application(self):
        with patch.object(application, 'audit', side_effect=KeyboardInterrupt('audit interrupted')):
            with self.assertRaises(KeyboardInterrupt):
                self.apply()
        self.assertEqual(self.fresh['status'], 'interrupted')
        self.assertIn('audit:family', self.fresh['outstanding'])
        self.assertEqual(self.snapshots[-1]['status'], 'interrupted')
        self.assertEqual(self.written, ['bijux-canon', 'bijux-core'])
