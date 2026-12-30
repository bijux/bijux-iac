"""Retain safe failure boundaries without changing uncertain provider custody."""
from contextlib import redirect_stdout
import io
import json
from unittest.mock import patch
from types import SimpleNamespace
import unittest

from scripts.publication.images import application, client, diagnostics
from scripts.governance.transition.providers import InvocationBudget
from tests.publication import test_image_controller_history as history_fixtures
from tests.publication import test_image_lifecycle as fixtures


class ImageFailureDiagnosticsTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.ImageLifecycleTests(); self.fixture.setUp(); self.addCleanup(self.fixture.doCleanups)
        self.before = {'version': 1, 'authority': 'manual-publication-request',
            'status': 'operation-not-completed', 'operation': 'preflight',
            'remote_write_attempted': False, 'remote_writes': False,
            'controller': self.fixture.controller,
            'foundation_image_request': self.fixture.image.identity(contract=self.fixture.contract)}
        self.journal = application.lifecycle.Journal(self.fixture.path)
        self.journal(self.before)

    def invoke(self, error):
        def run(key): raise error
        context = SimpleNamespace(run=run, journal=self.journal, failure_phase='app-credential',
            last_app_request={'operation': 'repository-installation', 'state': 'response-verified', 'status': 200})
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(application.main(context, environment={}), 1)
        return json.loads(output.getvalue())

    def test_static_credential_guard_is_reported_without_provider_response_or_token(self):
        value = self.invoke(ValueError('Dispatch installation identity or exact permissions differ'))
        self.assertEqual(value['failure']['phase'], 'app-credential')
        self.assertEqual(value['failure']['guard'], 'installation-identity')
        self.assertEqual(value['failure']['app_request']['status'], 200)
        retained = json.loads(self.fixture.path.read_bytes())
        self.assertEqual(retained['failure_diagnostics'], value['failure'])
        self.assertEqual({key: retained[key] for key in self.before}, self.before)

    def test_unknown_error_text_never_escapes_and_original_unknown_is_preserved(self):
        self.before.update(status='unknown', remote_write_attempted=True, remote_writes=None)
        self.journal(self.before)
        value = self.invoke(ValueError('credential-sentinel https://example.invalid/?token=credential-sentinel'))
        self.assertNotIn('credential-sentinel', json.dumps(value))
        self.assertEqual(value['failure']['guard'], 'unclassified')
        retained = json.loads(self.fixture.path.read_bytes())
        self.assertEqual({key: retained[key] for key in self.before}, self.before)
        states = [json.loads(path.read_bytes()) for path in
                  (self.fixture.path.parent / 'receipt-history').glob('*.json')]
        self.assertIn(self.before, states)

    def test_source_family_guard_has_a_finite_diagnostic(self):
        message = 'Owning production Std workloads must include their complete GitHub policy family'
        self.assertEqual(diagnostics.guard(ValueError(message)), 'std-source-owner-family')
        self.assertEqual(diagnostics.guard(ValueError(message + ' secret')), 'unclassified')

    def test_bounded_app_transport_reports_only_closed_operations_and_actual_status(self):
        events=[]
        class Failure(ValueError):
            code=403
        delegate=SimpleNamespace(request=lambda *args,**kwargs: (_ for _ in ()).throw(Failure('credential-sentinel')))
        api=client.bounded_factory(InvocationBudget(clock=lambda:0),factory=lambda token:delegate,
                                  account_http=lambda:None,observe=events.append)('credential-sentinel')
        with self.assertRaises(Failure):api.request('GET','/repos/bijux/bijux-std/installation')
        self.assertEqual(events,[{'operation':'repository-installation','state':'started','status':None},
                                 {'operation':'repository-installation','state':'failed','status':403}])
        self.assertNotIn('credential-sentinel',json.dumps(events))
        hidden=diagnostics.request('GET','/path?token=credential-sentinel','failed',True)
        self.assertEqual(hidden,{'operation':'unclassified','state':'failed','status':None})

    def test_history_consumer_accepts_diagnostic_metadata_without_settling_unknown(self):
        host=history_fixtures.ControllerHistoryTests();host.setUp()
        final={**host.intent,'failure_diagnostics':diagnostics.failure(ValueError('credential-sentinel'))}
        host.body=host.archive(final,host.intent)
        result=host.history()
        retained=result['executions'][0]['receipt']
        self.assertTrue(retained['remote_write_attempted']);self.assertIsNone(retained['remote_writes'])
        with self.assertRaisesRegex(ValueError,'independent readback'):
            host.fixture.reduce(*result['executions'])

    def test_failed_diagnostic_storage_still_reports_blocked_without_fabricating_custody(self):
        context=SimpleNamespace(run=lambda key:(_ for _ in ()).throw(ValueError('credential-sentinel')),
                                journal=self.journal,failure_phase='source-proof',last_app_request=None)
        output=io.StringIO()
        with patch.object(diagnostics,'retain',side_effect=OSError('private-path-sentinel')),redirect_stdout(output):
            self.assertEqual(application.main(context,environment={}),1)
        value=json.loads(output.getvalue());self.assertFalse(value['diagnostics_retained'])
        self.assertNotIn('sentinel',output.getvalue());self.assertEqual(json.loads(self.fixture.path.read_bytes()),self.before)

    def test_inner_static_guard_survives_lifecycle_wrapping_with_numeric_counters(self):
        def unavailable(): raise ValueError('Native family observation budget exhausted')
        with self.assertRaises(application.lifecycle.Failure) as caught:
            self.fixture.run_image(read_history=unavailable)
        error = caught.exception
        self.assertEqual(error.receipt['failed_guard'], 'native-family-budget')
        self.assertFalse(error.receipt['remote_write_attempted']); self.assertFalse(error.receipt['remote_writes'])
        native = SimpleNamespace(requests=160, request_limit=160, bytes=12345, bytes_limit=64*1024*1024,
                                 private_token='credential-sentinel')
        context = SimpleNamespace(run=lambda key: (_ for _ in ()).throw(error), journal=self.journal,
            failure_phase='recovery-origin', last_app_request=None,
            failure_readers={'controller':SimpleNamespace(native=native), 'credential-sentinel':native},
            budget=InvocationBudget(clock=lambda:0.0))
        output=io.StringIO()
        with redirect_stdout(output): self.assertEqual(application.main(context,environment={}),1)
        value=json.loads(output.getvalue())
        self.assertEqual(value['failure']['phase'],'recovery-origin')
        self.assertEqual(value['failure']['guard'],'native-family-budget')
        retained=json.loads(self.fixture.path.read_bytes())
        self.assertEqual(retained['failure_observations']['source_readers'],{'controller':{
            'api_invocations':160,'maximum_api_invocations':160,'captured_bytes':12345,
            'maximum_captured_bytes':64*1024*1024}})
        self.assertEqual(retained['failure_observations']['invocation']['maximum_milliseconds'],300000)
        self.assertNotIn('credential-sentinel',json.dumps(retained))
        self.assertFalse(retained['remote_write_attempted']); self.assertFalse(retained['remote_writes'])

    def test_diagnostics_never_turn_wrapped_unknown_write_into_no_request(self):
        def ambiguous(inputs): raise ValueError('credential-sentinel')
        with self.assertRaises(application.lifecycle.Failure) as caught:
            self.fixture.run_image(dispatch=ambiguous)
        context=SimpleNamespace(journal=self.journal,failure_phase='recovery-origin',last_app_request=None,
            failure_readers={'controller':SimpleNamespace(native=SimpleNamespace(
                requests=True,request_limit=160,bytes=1,bytes_limit=64*1024*1024))})
        failure=diagnostics.failure(caught.exception,context)
        self.assertEqual(failure['guard'],'unclassified')
        self.assertTrue(diagnostics.retain(context,failure))
        retained=json.loads(self.fixture.path.read_bytes())
        self.assertTrue(retained['remote_write_attempted']); self.assertIsNone(retained['remote_writes'])
        self.assertEqual(retained['failure_observations']['source_readers']['controller'],{'status':'unavailable'})
        self.assertNotIn('credential-sentinel',json.dumps(retained))

    def test_unrecognized_exception_class_name_is_not_a_public_field(self):
        secret_type=type('credential_sentinel',(ValueError,),{})
        self.assertEqual(diagnostics.error_type(secret_type('private-sentinel')),'Exception')
