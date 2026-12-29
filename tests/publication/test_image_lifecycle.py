"""Actual durable receipt states keep dispatch and publication claims separate."""
import copy
import json
from pathlib import Path
import tempfile
import unittest

from scripts.publication import requests
from scripts.publication.controller import Request
from scripts.publication.images import claims, exclusion, lifecycle
from tests.publication import test_image_claims as claim_fixtures
from tests.publication import test_image_history as history_fixtures


class ImageLifecycleTests(unittest.TestCase):
    def setUp(self):
        fixture = claim_fixtures.ImageClaimTests(); fixture.setUp()
        self.image = fixture.image; self.contract = fixture.contract
        self.publisher = fixture.publisher; self.now = fixture.now
        self.controller = {'status': 'admitted', 'provider': 'github', 'scope': 'controller',
            'commit_sha': 'c' * 40, 'run_id': 51, 'attempt': 2, 'job_id': 61}
        self.source = {'status': 'admitted', 'repository': 'bijux/bijux-std', 'commit': 'a' * 40}
        self.rows = []; self.states = []; self.calls = []; self.published = []
        self.history = history_fixtures.ImageHistoryTests(); self.history.setUp()
        self.temporary = tempfile.TemporaryDirectory(dir=Path('artifacts'))
        self.path = Path(self.temporary.name) / 'controller.json'
        self.addCleanup(self.temporary.cleanup)
        self.journal = lifecycle.Journal(self.path)

    def retain(self, value):
        self.calls.append(('retain', value['status']))
        self.journal(value); self.states.append(copy.deepcopy(value))
        return True

    def dispatch(self, inputs):
        self.calls.append(('POST', inputs))
        stored = json.loads(self.path.read_bytes())
        self.assertEqual(stored['status'], 'dispatching')
        self.assertIsNone(stored['remote_writes'])
        self.assertTrue(stored['remote_write_attempted'])
        return {'workflow_run_id': 71}

    def publish(self, claim, name):
        self.calls.append(('publish', name)); self.published.append(copy.deepcopy(claim))
        stored = json.loads(self.path.read_bytes())
        self.assertEqual(stored['publication_claim'], claim)
        self.assertEqual(stored['dispatch'], {'workflow_run_id': 71})
        return True

    def run_image(self, **changes):
        arguments = dict(contract=self.contract, operation='dispatch',
            read_controller=lambda: copy.deepcopy(self.controller),
            admit_source=lambda subject: copy.deepcopy(self.source),
            admit_publisher=lambda subject: copy.deepcopy(self.source),
            read_history=lambda: {'complete': True, 'executions': copy.deepcopy(self.rows)},
            dispatch=self.dispatch, observe_publisher=lambda identifier: copy.deepcopy(self.publisher),
            retain=self.retain, publish_claim=self.publish, clock=lambda: self.now)
        arguments.update(changes)
        return lifecycle.execute(self.image, **arguments)

    def test_fsynced_intent_precedes_one_post_and_claim_finishes_without_waiting_for_publisher(self):
        result = self.run_image()
        self.assertEqual(result['status'], 'claim-issued')
        self.assertEqual(result['package_exclusion'], 'retained')
        self.assertEqual(len([row for row in self.calls if row[0] == 'POST']), 1)
        self.assertEqual(result['publication_claim']['publisher'], self.publisher)
        history = list((self.path.parent / 'receipt-history').glob('*.json'))
        self.assertEqual(len(history), 4)
        self.assertEqual({json.loads(path.read_bytes())['status'] for path in history},
                         {'admitted', 'dispatching', 'dispatched', 'claim-issued'})
        self.assertEqual(self.published, [result['publication_claim']])

    def test_preflight_and_exact_acknowledgment_never_dispatch_or_issue_a_second_claim(self):
        preflight = self.run_image(operation='preflight')
        self.assertEqual(preflight['status'], 'admitted')
        self.assertEqual(preflight['operation_identity']['intent']['operation'], 'preflight')
        self.rows = [self.history.row()]
        self.assertEqual(self.run_image()['status'], 'already-dispatched')
        self.assertFalse(any(row[0] in {'POST', 'publish'} for row in self.calls))

    def test_late_source_change_or_history_change_stops_before_provider_write(self):
        reads = 0
        def source(subject):
            nonlocal reads
            reads += 1
            return {**self.source, **({'commit': 'f' * 40} if reads == 2 else {})}
        with self.assertRaises(lifecycle.Failure): self.run_image(admit_source=source)
        self.assertFalse(any(row[0] == 'POST' for row in self.calls))
        reads = 0
        def census():
            nonlocal reads
            reads += 1
            return {'complete': True, 'executions': [] if reads == 1 else [self.history.row(outcome='unknown')]}
        with self.assertRaises(lifecycle.Failure): self.run_image(read_history=census)
        self.assertFalse(any(row[0] == 'POST' for row in self.calls))

    def test_unknown_dispatch_and_interruption_retain_intent_without_replay(self):
        for error in (OSError, KeyboardInterrupt):
            def dispatch(inputs):
                self.dispatch(inputs)
                raise error()
            expected = KeyboardInterrupt if error is KeyboardInterrupt else lifecycle.Failure
            with self.subTest(error=error.__name__), self.assertRaises(expected):
                self.run_image(dispatch=dispatch)
            value = json.loads(self.path.read_bytes())
            self.assertIsNone(value['remote_writes'])
            self.assertEqual(value['package_exclusion'], 'retained')
            self.assertTrue(value['remote_write_attempted'])
            self.assertEqual(self.published, [])
            self.rows = [{'execution': 'github:51:2', 'receipt': value}]
            with self.assertRaises(lifecycle.Failure): self.run_image()
            self.rows = []

    def test_final_history_latency_cannot_borrow_old_controller_source_or_publisher(self):
        for changed in ('controller', 'source', 'publisher'):
            controller = copy.deepcopy(self.controller); source = copy.deepcopy(self.source)
            publisher = copy.deepcopy(self.source); reads = 0; posts = []
            def census():
                nonlocal reads
                reads += 1
                if reads == 2:
                    target = {'controller': controller, 'source': source, 'publisher': publisher}[changed]
                    target['commit_sha' if changed == 'controller' else 'commit'] = 'f' * 40
                return {'complete': True, 'executions': []}
            with self.subTest(changed=changed), self.assertRaises(lifecycle.Failure) as caught:
                self.run_image(read_history=census, read_controller=lambda: copy.deepcopy(controller),
                    admit_source=lambda subject: copy.deepcopy(source),
                    admit_publisher=lambda subject: copy.deepcopy(publisher),
                    dispatch=lambda inputs: posts.append(inputs))
            self.assertEqual(posts, [])
            self.assertFalse(caught.exception.receipt['remote_writes'])
            self.assertEqual(caught.exception.receipt['failed_stage'], 'write-boundary-refresh')
            self.assertEqual(self.published, [])

    def test_lost_acknowledgment_retention_or_claim_upload_does_not_clear_package(self):
        for stage in ('dispatched', 'claim-issued', 'publish'):
            def retain(value):
                if value['status'] == stage: raise OSError()
                return self.retain(value)
            def publish(claim, name):
                if stage == 'publish': raise OSError()
                return self.publish(claim, name)
            with self.subTest(stage=stage), self.assertRaises(lifecycle.Failure) as caught:
                self.run_image(retain=retain, publish_claim=publish)
            value = caught.exception.receipt
            self.assertIs(value['remote_writes'], True)
            self.assertEqual(value['dispatch'], {'workflow_run_id': 71})
            self.assertEqual(value['package_exclusion'], 'retained')
            self.assertEqual(value['status'], 'dispatch-receipt-failed')

    def test_invalid_acknowledgment_or_target_rerun_never_issues_claim(self):
        for ack in ({}, {'workflow_run_id': True}, {'workflow_run_id': 71, 'other': 1}):
            with self.subTest(ack=ack), self.assertRaises(lifecycle.Failure):
                self.run_image(dispatch=lambda inputs: ack)
        for publisher in ({**self.publisher, 'run_id': 72}, {**self.publisher, 'attempt': 2}):
            with self.subTest(publisher=publisher), self.assertRaises(lifecycle.Failure):
                self.run_image(observe_publisher=lambda run: publisher)
        self.assertEqual(self.published, [])

    def test_failed_intent_fsync_never_posts_or_reclassifies_hold_as_no_write(self):
        def retain(value):
            if value['status'] == 'dispatching': raise OSError()
            return self.retain(value)
        with self.assertRaises(lifecycle.Failure) as caught: self.run_image(retain=retain)
        self.assertIsNone(caught.exception.receipt['remote_writes'])
        self.assertEqual(caught.exception.receipt['package_exclusion'], 'retained')
        self.assertFalse(any(row[0] == 'POST' for row in self.calls))

    def test_other_version_ack_holds_whole_package_until_live_verified_publication(self):
        previous = self.history.bind(release_tag='v0.0.1')
        row = self.history.row(previous)
        self.rows = [row]
        with self.assertRaises(lifecycle.Failure): self.run_image()
        seen = []
        def settled(value):
            seen.append(value)
            intent = value['receipt']['operation_identity']
            return {'status': 'verified', 'operation_sha256': intent['sha256'],
                'workflow_run_id': 41, 'repository': 'bijux/bijux-std',
                'workflow': self.contract.WORKFLOW, 'source_revision': 'a' * 40,
                'completion': 'published', 'origin_subject_sha256': 'e' * 64}
        result = self.run_image(verify_completed=settled)
        self.assertEqual(result['status'], 'claim-issued')
        self.assertEqual(len(seen), 2)
        for key, value in [('workflow_run_id', True), ('completion', 'dispatched'),
                           ('operation_sha256', 'f' * 64), ('origin_subject_sha256', 'missing')]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                exclusion.available(self.image, {'complete': True, 'executions': [row]},
                    contract=self.contract, verify_completed=lambda row: {**settled(row), key: value})

    def test_old_oras_other_version_is_still_an_occupied_package(self):
        row = self.history.row(); row['receipt'].pop('foundation_image_request')
        request = Request('dispatch', 'bijux-std', 'release-ghcr', 'a' * 40, 'v0.0.1')
        row['receipt']['operation_identity'] = requests.operation_identity(request,
            {'repository': 'bijux-std', 'commit': 'a' * 40, 'path': None})
        with self.assertRaisesRegex(ValueError, 'Prior package publisher'):
            exclusion.available(self.image, {'complete': True, 'executions': [row]}, contract=self.contract)
        row['receipt'].update(status='dispatch-failed', remote_writes=None)
        invoked = []
        with self.assertRaises(ValueError):
            exclusion.available(self.image, {'complete': True, 'executions': [row]}, contract=self.contract,
                verify_completed=lambda row: invoked.append(row))
        self.assertEqual(invoked, [])


if __name__ == '__main__':
    unittest.main()
