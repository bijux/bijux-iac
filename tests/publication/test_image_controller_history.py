"""Preserve actual current intents without substituting unavailable legacy history."""
import copy
import hashlib
import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from scripts.publication.images import controller_history
from tests.publication.fixtures import zip_files
from tests.publication import test_image_history as history_fixtures
from tests.validation.fixtures import modules


class ControllerHistoryTests(unittest.TestCase):
    def setUp(self):
        fixture = history_fixtures.ImageHistoryTests(); fixture.setUp(); self.fixture = fixture
        self.run = {'id': 51, 'run_attempt': 1, 'head_sha': 'a' * 40, 'event': 'workflow_dispatch',
                    'head_branch': 'main', 'path': controller_history.CONTROLLER['workflow']}
        self.caller = {'id': 61, 'run_id': 51, 'run_attempt': 1, 'head_sha': 'a' * 40,
                       'name': 'publication / control', 'status': 'completed', 'conclusion': 'success',
                       'started_at': '2026-12-28T12:00:00Z'}
        self.receipt = fixture.row()['receipt']
        self.receipt['controller'] = {'provider': 'github', 'commit_sha': 'a' * 40,
                                     'run_id': 51, 'attempt': 1, 'job_id': 61}
        self.intent = {**copy.deepcopy(self.receipt), 'status': 'dispatching',
                       'remote_write_attempted': True, 'remote_writes': None}
        self.intent.pop('dispatch')
        self.artifacts = modules()[3]; self.body = self.archive(self.receipt, self.intent)
        self.meta = {'id': 71, 'name': 'publication-control-51-1', 'expired': False}
        self.rows = [copy.deepcopy(self.run)]; self.downloads = 0; self.pages_count = 0
        self.sources = {'a' * 40: json.dumps({'env': {
            'PUBLICATION_FOUNDATION_IMAGE_REQUEST': '${{ inputs.foundation_image_request }}'}}).encode(),
            'b' * 40: b'{"env":{}}'}
        self.history = controller_history.History(api=self,
            controller={'workflow_id': 41, 'run_id': 52, 'attempt': 1},
            source_bytes=lambda repo, sha, path: self.sources[sha], parser=json.loads, artifacts=self.artifacts)

    def test_explicit_controller_epoch_excludes_old_source_without_reading_receipts(self):
        self.history.source_filter = lambda revision: False
        self.assertEqual(self.history(), {'complete': True, 'executions': []})
        self.assertEqual(self.downloads, 0)
        self.assertEqual(self.history.observation()['legacy_controller_runs'][0]['receipt_observation'],
                         'outside current controller epoch')

    def archive(self, *states, final=None, extra=None):
        final = states[0] if final is None else final
        encode = lambda value: (json.dumps(value, sort_keys=True, indent=2) + '\n').encode()
        files = {'github-51-1.json': encode(final)}
        for state in states:
            raw = encode(state); files['receipt-history/' + hashlib.sha256(raw).hexdigest() + '.json'] = raw
        files.update(extra or {})
        return zip_files(files)

    def request(self, route):
        self.assertEqual(route, '/actions/runs/51/attempts/1')
        return copy.deepcopy(self.run)

    def pages(self, route, collection):
        if collection == 'workflow_runs':
            self.pages_count += 1
            return {'workflow_runs': copy.deepcopy(self.rows)}
        if collection == 'jobs': return {'jobs': [copy.deepcopy(self.caller)]}
        if collection == 'artifacts': return {'artifacts': [copy.deepcopy(self.meta)] if self.meta else []}
        raise AssertionError(route)

    def artifact(self, identifier, **kwargs):
        self.assertEqual(identifier, 71); self.downloads += 1
        return self.meta, self.body

    def reserve_expansion(self, size): pass

    def test_current_ack_retains_original_intent_and_only_immutable_bytes_are_cached(self):
        result = self.history()
        self.assertEqual(result['executions'], [{'execution': 'github:51:1', 'receipt': self.receipt}])
        self.assertEqual(self.history(), result)
        self.assertEqual(self.downloads, 1); self.assertEqual(self.pages_count, 4)
        self.meta['expired'] = True
        with self.assertRaisesRegex(ValueError, 'artifact changed'): self.history()

    def test_original_unknown_cannot_be_erased_by_confirmed_no_write(self):
        erased = {**copy.deepcopy(self.receipt), 'status': 'blocked',
                  'remote_write_attempted': False, 'remote_writes': False}
        erased.pop('dispatch')
        self.body = self.archive(erased, self.intent)
        with self.assertRaisesRegex(ValueError, 'erases its original possible write'): self.history()
        self.body = self.archive(self.intent)
        result = self.history()
        with self.assertRaisesRegex(ValueError, 'independent readback'):
            self.fixture.reduce(*result['executions'])

    def test_missing_current_receipt_active_caller_and_foreign_owner_refuse(self):
        for corruption in ('missing', 'active', 'foreign'):
            with self.subTest(corruption=corruption):
                self.setUp()
                if corruption == 'missing': self.meta = None
                elif corruption == 'active': self.caller['status'] = 'in_progress'
                else:
                    wrong = copy.deepcopy(self.receipt); wrong['controller']['job_id'] = 62
                    self.body = self.archive(wrong)
                with self.assertRaises(ValueError): self.history()

    def test_legacy_source_is_explicit_unavailable_and_never_a_successful_execution(self):
        self.rows = [{**self.run, 'id': 40, 'head_sha': 'b' * 40}]
        self.assertEqual(self.history(), {'complete': True, 'executions': []})
        observation = self.history.observation()
        self.assertEqual(observation['legacy_history'], 'unavailable')
        self.assertEqual(observation['legacy_controller_runs'][0]['run_id'], 40)
        self.assertEqual(self.downloads, 0)
        self.sources['b' * 40] = b'{"workflow":"release-foundation-image"}'
        self.history.sources.clear()
        with self.assertRaisesRegex(ValueError, 'unrecognized foundation'): self.history()

    def test_whole_run_census_drift_duplicate_or_omitted_original_history_refuses(self):
        for corruption in ('duplicate', 'drift', 'unretained', 'unknown-member', 'changed-ack'):
            with self.subTest(corruption=corruption):
                self.setUp()
                if corruption == 'duplicate': self.rows.append(copy.deepcopy(self.run))
                elif corruption == 'drift':
                    original = self.pages
                    def changed(route, collection):
                        result = original(route, collection)
                        if collection == 'workflow_runs' and self.pages_count == 2:
                            result['workflow_runs'][0]['run_attempt'] = 2
                        return result
                    self.history.api = SimpleNamespace(pages=changed, request=self.request,
                        artifact=self.artifact, reserve_expansion=self.reserve_expansion)
                elif corruption == 'unretained': self.body = self.archive(self.intent, final=self.receipt)
                elif corruption == 'unknown-member': self.body = self.archive(self.receipt, extra={'credentials': b'forbidden'})
                else:
                    wrong = copy.deepcopy(self.receipt); wrong['dispatch']['workflow_run_id'] = 42
                    self.body = self.archive(self.receipt, wrong)
                with self.assertRaises(ValueError): self.history()


class CancelledBeforeOperationTests(unittest.TestCase):
    def setUp(self):
        self.frame = {'head_sha': controller_history.VERIFIER_CANCELLATION_SOURCE,
                      'status': 'completed', 'conclusion': 'cancelled',
                      'repository': {'id': 1223469411, 'full_name': 'bijux/bijux-iac',
                                     'owner': {'id': 222414480}},
                      'actor': {'id': 222414480, 'login': 'bijux'},
                      'triggering_actor': {'id': 222414480, 'login': 'bijux'}}
        self.caller = {'conclusion': 'cancelled', 'steps': [
            {'number': number, 'name': name, 'status': 'completed', 'conclusion': conclusion}
            for number, name, conclusion in (
                (2, 'Checkout accepted controller source and history', 'success'),
                (3, 'Require maintained proof verifier', 'cancelled'),
                (4, 'Execute the selected operation through the exclusive controller', 'skipped'),
                (5, 'Attest exact retained foundation publication claim', 'skipped'),
                (6, 'Retain maintained foundation claim bundle', 'skipped'),
                (7, 'Retain exact public foundation claim members', 'skipped'))]}

    def test_exact_cancelled_verifier_never_entered_the_publisher(self):
        self.assertTrue(controller_history.cancelled_before_operation(self.frame, self.caller))

    def test_census_records_stop_without_inventing_a_receipt(self):
        fixture = ControllerHistoryTests()
        fixture.setUp()
        sha = controller_history.VERIFIER_CANCELLATION_SOURCE
        fixture.run['head_sha'] = sha
        fixture.rows = [copy.deepcopy(fixture.run)]
        fixture.caller.update(copy.deepcopy(self.caller), head_sha=sha)
        fixture.sources[sha] = fixture.sources['a' * 40]
        original = fixture.request
        fixture.history.api = SimpleNamespace(
            pages=fixture.pages,
            request=lambda route: {**original(route), **copy.deepcopy(self.frame)},
            artifact=fixture.artifact, reserve_expansion=fixture.reserve_expansion)
        fixture.meta = None
        self.assertEqual(fixture.history(), {'complete': True, 'executions': []})
        self.assertEqual(fixture.downloads, 0)
        self.assertEqual(fixture.history.observation()['legacy_controller_runs'][0]['receipt_observation'],
                         'provider-confirmed stop before publisher execution')

    def test_other_revisions_actors_and_executed_publishers_require_custody(self):
        for corruption in ('source', 'actor', 'publisher', 'attestation', 'duplicate', 'step-name'):
            with self.subTest(corruption=corruption):
                frame, caller = copy.deepcopy(self.frame), copy.deepcopy(self.caller)
                if corruption == 'source': frame['head_sha'] = 'b' * 40
                elif corruption == 'actor': frame['triggering_actor']['id'] = 1
                elif corruption == 'publisher': caller['steps'][2]['conclusion'] = 'success'
                elif corruption == 'attestation': caller['steps'][3]['conclusion'] = 'success'
                elif corruption == 'duplicate': caller['steps'].append(copy.deepcopy(caller['steps'][2]))
                else: caller['steps'][2]['name'] = 'another operation'
                self.assertFalse(controller_history.cancelled_before_operation(frame, caller))


class RecordedPreCredentialStopTests(unittest.TestCase):
    def setUp(self):
        record = controller_history.RECORDED_PRE_CREDENTIAL_STOP
        self.frame = {'id': record['run_id'], 'run_attempt': record['attempt'], 'head_sha': record['source'],
                      'path': controller_history.CONTROLLER['workflow'], 'event': 'workflow_dispatch',
                      'head_branch': 'main', 'status': 'completed', 'conclusion': 'failure',
                      'repository': {'id': 1223469411, 'full_name': 'bijux/bijux-iac',
                                     'owner': {'id': 222414480}},
                      'actor': {'id': 222414480, 'login': 'bijux'},
                      'triggering_actor': {'id': 222414480, 'login': 'bijux'}}
        self.caller = {'id': record['job_id'], 'run_id': record['run_id'], 'run_attempt': record['attempt'],
                       'head_sha': record['source'], 'status': 'completed', 'conclusion': 'failure',
                       'steps': [{'number': number, 'name': name, 'status': 'completed', 'conclusion': outcome}
                                 for number, name, outcome in (
                                     (2, 'Checkout accepted controller source and history', 'success'),
                                     (3, 'Require maintained proof verifier', 'success'),
                                     (4, 'Execute the selected operation through the exclusive controller', 'failure'),
                                     (5, 'Attest exact retained foundation publication claim', 'skipped'),
                                     (6, 'Retain maintained foundation claim bundle', 'skipped'),
                                     (7, 'Retain exact public foundation claim members', 'skipped'),
                                     (8, 'Retain physical controller receipt without credentials', 'failure'))]}
        self.log = (b'PUBLICATION_OPERATION: preflight\ncontext = Controller(ROOT, os.environ)\n'
                    b'Complete native controller frame changed during admission\n')
        self.record = {**record, 'log_size': len(self.log), 'log_sha256': hashlib.sha256(self.log).hexdigest()}

    def invoke(self, frame=None, caller=None, log=None, source_valid=True):
        body = self.log if log is None else log
        with patch.object(controller_history, 'RECORDED_PRE_CREDENTIAL_STOP', self.record), \
                patch.object(controller_history, 'trusted_preparation_source', return_value=source_valid):
            return controller_history.recorded_pre_credential_stop(
                self.frame if frame is None else frame, self.caller if caller is None else caller,
                source_bytes=Mock(), read_log=lambda: body)

    def test_exact_source_bound_native_failure_uses_the_original_log(self):
        self.assertTrue(self.invoke())
        other = {**self.frame, 'id': 123}
        self.assertFalse(self.invoke(frame=other))

    def test_changed_actor_source_step_or_log_cannot_infer_no_write(self):
        for change in ('actor', 'source', 'job', 'step', 'duplicate', 'log', 'source-bytes'):
            frame, caller, body = copy.deepcopy(self.frame), copy.deepcopy(self.caller), self.log
            if change == 'actor': frame['triggering_actor']['id'] = 1
            if change == 'source': frame['head_sha'] = 'a' * 40
            if change == 'job': caller['id'] = 1
            if change == 'step': caller['steps'][2]['conclusion'] = 'success'
            if change == 'duplicate': caller['steps'].append(copy.deepcopy(caller['steps'][0]))
            if change == 'log': body += b'changed'
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.invoke(frame, caller, body, source_valid=change != 'source-bytes')

    def test_history_uses_fixed_read_only_log_and_retains_no_synthetic_receipt(self):
        fixture = ControllerHistoryTests(); fixture.setUp()
        fixture.run = copy.deepcopy(self.frame)
        fixture.rows = [copy.deepcopy(self.frame)]
        fixture.caller = {'name': 'publication / control', 'started_at': '2026-12-30T05:17:06Z', **self.caller}
        fixture.sources[self.record['source']] = fixture.sources['a' * 40]
        fixture.meta = None
        log = Mock(return_value=self.log)
        fixture.history.api = SimpleNamespace(pages=fixture.pages, request=lambda route: copy.deepcopy(self.frame),
            artifact=fixture.artifact, reserve_expansion=fixture.reserve_expansion, command=log)
        with patch.object(controller_history, 'RECORDED_PRE_CREDENTIAL_STOP', self.record), \
                patch.object(controller_history, 'trusted_preparation_source', return_value=True):
            self.assertEqual(fixture.history(), {'complete': True, 'executions': []})
        self.assertEqual(fixture.downloads, 0)
        self.assertEqual(fixture.history.observation()['legacy_controller_runs'][0]['receipt_observation'],
                         'source-bound failure before App key file creation')
        self.assertEqual(log.call_args.args[0], ['--allow-escape-sequences',
                         'repos/bijux/bijux-iac/actions/jobs/163049285329/logs'])
        fixture.meta = {'name': 'publication-control-52685398274-1'}
        with patch.object(controller_history, 'RECORDED_PRE_CREDENTIAL_STOP', self.record), \
                patch.object(controller_history, 'trusted_preparation_source', return_value=True), \
                self.assertRaisesRegex(ValueError, 'conflicting retained custody'):
            fixture.history()


class RecordedPreflightTests(unittest.TestCase):
    def setUp(self):
        record = controller_history.OBSERVED_CORE_PREFLIGHT
        self.record = record
        self.frame = {'id': record['run_id'], 'run_attempt': record['attempt'],
                      'head_sha': record['source'], 'status': 'completed', 'conclusion': 'failure',
                      'repository': {'id': 1223469411, 'full_name': 'bijux/bijux-iac',
                                     'owner': {'id': 222414480}},
                      'actor': {'id': 222414480, 'login': 'bijux'},
                      'triggering_actor': {'id': 222414480, 'login': 'bijux'}}
        self.caller = {'id': record['job_id'], 'status': 'completed', 'conclusion': 'failure',
                       'steps': [{'number': number, 'name': name, 'status': 'completed', 'conclusion': conclusion}
                                 for number, name, conclusion in (
                                     (2, 'Checkout accepted controller source and history', 'success'),
                                     (3, 'Require maintained proof verifier', 'success'),
                                     (4, 'Execute the selected operation through the exclusive controller', 'failure'),
                                     (5, 'Attest exact retained foundation publication claim', 'skipped'),
                                     (6, 'Retain maintained foundation claim bundle', 'skipped'),
                                     (7, 'Retain exact public foundation claim members', 'skipped'),
                                     (8, 'Retain physical controller receipt without credentials', 'success'))]}
        self.meta = {'id': record['artifact_id'], 'expired': False}
        self.raw = (json.dumps({'version': 1, 'authority': 'manual-publication-request',
                                'status': 'blocked', 'error_type': 'ValueError'}, indent=2) + '\n').encode()
        self.body = zip_files({record['member']: self.raw})
        self.artifacts = modules()[3]

    def check(self, frame, caller, meta, body):
        return controller_history.recorded_preflight(frame, caller, meta, body,
            artifacts=self.artifacts, reserve=lambda size: None)

    def test_exact_observed_preflight_retains_no_admission_claim(self):
        self.assertEqual(hashlib.sha256(self.raw).hexdigest(), self.record['sha256'])
        self.assertTrue(self.check(self.frame, self.caller, self.meta, self.body))

    def test_history_keeps_the_observed_invocation_without_fabricating_receipt(self):
        record = self.record
        run = {**self.frame, 'event': 'workflow_dispatch', 'head_branch': 'main',
               'path': controller_history.CONTROLLER['workflow']}
        caller = {**self.caller, 'run_id': record['run_id'], 'run_attempt': record['attempt'],
                  'head_sha': record['source'], 'name': 'publication / control',
                  'started_at': '2026-12-29T16:30:02Z'}
        meta = {**self.meta, 'name': f"publication-control-{record['run_id']}-{record['attempt']}"}
        api = SimpleNamespace(
            pages=lambda route, collection: {collection: ([run] if collection == 'workflow_runs'
                else [caller] if collection == 'jobs' else [meta])},
            request=lambda route: copy.deepcopy(run),
            artifact=lambda *args, **kwargs: (meta, self.body), reserve_expansion=lambda size: None)
        workflow = json.dumps({'env': {'PUBLICATION_FOUNDATION_IMAGE_REQUEST':
                                       '${{ inputs.foundation_image_request }}'}}).encode()
        history = controller_history.History(api=api,
            controller={'workflow_id': 41, 'run_id': 999, 'attempt': 1},
            source_bytes=lambda *args: workflow, parser=json.loads, artifacts=self.artifacts)
        self.assertEqual(history(), {'complete': True, 'executions': []})
        self.assertEqual(history.observation()['legacy_controller_runs'][0]['receipt_observation'],
                         'recorded preflight; admission not established')

    def test_any_other_run_or_changed_custody_is_not_recognized(self):
        for corruption in ('run', 'attempt', 'source', 'job', 'actor', 'artifact',
                           'expired', 'step', 'body', 'member', 'extra'):
            with self.subTest(corruption=corruption):
                frame, caller, meta = copy.deepcopy(self.frame), copy.deepcopy(self.caller), copy.deepcopy(self.meta)
                body = self.body
                if corruption == 'run': frame['id'] += 1
                elif corruption == 'attempt': frame['run_attempt'] += 1
                elif corruption == 'source': frame['head_sha'] = 'a' * 40
                elif corruption == 'job': caller['id'] += 1
                elif corruption == 'actor': frame['actor']['id'] += 1
                elif corruption == 'artifact': meta['id'] += 1
                elif corruption == 'expired': meta['expired'] = True
                elif corruption == 'step': caller['steps'][2]['conclusion'] = 'success'
                elif corruption == 'body': body = zip_files({self.record['member']: self.raw + b' '})
                elif corruption == 'member': body = zip_files({'other.json': self.raw})
                else: body = zip_files({self.record['member']: self.raw, 'other.json': b'{}'})
                self.assertFalse(self.check(frame, caller, meta, body))
