"""Retries cannot duplicate or erase ambiguous publication intent."""
import copy
import unittest

from scripts.publication.controller import Request
from scripts.publication.requests import operation_identity, reconcile, require_drained


class PublicationReconciliationTests(unittest.TestCase):
    def identity(self, name='bijux-std', operation='dispatch'):
        return operation_identity(Request(operation, name, 'deploy-docs', 'a' * 40, source_pipeline_id=88),
                                  {'repository': 'bijux.github.io', 'commit': 'b' * 40, 'path': '/standards/'})

    def history(self, **fields):
        return {'complete': True, 'executions': [{'execution': 'gitlab:1:2', 'receipt': {
            'operation_identity': self.identity(), 'status': 'dispatched',
            'remote_write_attempted': True, 'remote_writes': True,
            'dispatch': {'workflow_run_id': 9}, **fields}}]}

    def test_source_and_operation_remain_distinct_at_same_hub(self):
        self.assertNotEqual(self.identity()['sha256'], self.identity('bijux-iac')['sha256'])
        self.assertNotEqual(self.identity()['sha256'], self.identity(operation='preflight')['sha256'])
        self.assertFalse(reconcile(self.identity(), self.history())['dispatch_allowed'])
        self.assertTrue(reconcile(self.identity('bijux-iac'), self.history())['dispatch_allowed'])

    def test_evidence_retry_does_not_create_a_new_publication(self):
        first = Request('dispatch', 'bijux-std', 'deploy-docs', 'a' * 40, source_pipeline_id=88)
        retry = Request('dispatch', 'bijux-std', 'deploy-docs', 'a' * 40, source_pipeline_id=99)
        destination = self.identity()['intent']['destination']
        self.assertEqual(operation_identity(first, destination), operation_identity(retry, destination))
        self.assertEqual(reconcile(self.identity(), self.history()),
                         {'status': 'already-dispatched', 'dispatch_allowed': False, 'workflow_run_id': 9})

    def test_lost_acknowledgement_requires_readback_and_blocks_transfer(self):
        history = self.history(status='dispatch-failed', remote_writes=None, dispatch=None)
        self.assertEqual(reconcile(self.identity(), history)['status'], 'readback-required')
        self.assertFalse(reconcile(self.identity(), history)['dispatch_allowed'])
        with self.assertRaisesRegex(ValueError, 'uncertain'):
            require_drained(history)

    def test_pending_before_dispatch_also_blocks_transfer(self):
        history = self.history(status='operation-not-completed', remote_write_attempted=False,
                               remote_writes=False, dispatch=None)
        with self.assertRaisesRegex(ValueError, 'Pending'):
            require_drained(history)

    def test_missing_or_duplicate_receipts_and_incomplete_census_refuse(self):
        for mutate in [lambda x: x.update(complete=False),
                       lambda x: x['executions'].append(copy.deepcopy(x['executions'][0])),
                       lambda x: x['executions'][0].update(receipt={}),
                       lambda x: x['executions'][0]['receipt']['operation_identity'].update(sha256='f' * 64),
                       lambda x: x['executions'][0]['receipt'].update(dispatch={})]:
            history = self.history(); mutate(history)
            with self.subTest(history=history), self.assertRaises(ValueError):
                reconcile(self.identity(), history)

    def test_confirmed_no_write_can_retry_but_acknowledged_result_cannot(self):
        history = self.history(status='blocked', remote_write_attempted=False, remote_writes=False, dispatch=None)
        self.assertTrue(reconcile(self.identity(), history)['dispatch_allowed'])
        require_drained(history)
        require_drained(self.history())

    def test_conflicting_acknowledged_runs_refuse(self):
        history = self.history(); second = copy.deepcopy(history['executions'][0]); second['execution'] = 'github:3:1'
        second['receipt']['dispatch']['workflow_run_id'] = 10; history['executions'].append(second)
        with self.assertRaisesRegex(ValueError, 'Multiple'):
            reconcile(self.identity(), history)

    def test_contradictory_acknowledgement_status_or_post_stage_never_clears_history(self):
        for fields in ({'status': 'dispatched'}, {'status': 'dispatching'}, {'status': 'dispatch-failed'},
                       {'status': 'blocked', 'dispatch': {'workflow_run_id': 9}},
                       {'status': 'blocked', 'dispatch': None, 'failed_stage': 'dispatch'},
                       {'status': 'blocked', 'dispatch': None, 'failed_stage': 'receipt'}):
            history = self.history(remote_writes=False, remote_write_attempted=False, dispatch=None)
            history['executions'][0]['receipt'].update(fields)
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                reconcile(self.identity(), history)
