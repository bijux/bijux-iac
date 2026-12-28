"""Exercise the explicit command through real private decision and intent files."""
import contextlib
import io
import json
from pathlib import Path
import unittest
from unittest.mock import patch
from scripts.governance.transition import decisions,operator
from tests.governance.transition import test_controller as fixtures


class OperatorCommandTests(unittest.TestCase):
    def setUp(self):
        self.fixture=fixtures.AdmittedControllerTests();self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.root=Path(self.fixture.directory.name)
        self.candidate=self.root/'candidate';self.candidate.mkdir()
        pin=self.candidate/'.github/standards/bijux-std.sha';pin.parent.mkdir(parents=True)
        pin.write_text(self.fixture.request['standard']['revision']+'\n')
        self.custody=self.root/'operator';self.custody.mkdir(mode=0o700)
        (self.custody/'decisions').mkdir(mode=0o700);(self.custody/'intents').mkdir(mode=0o700)
        self.packet=self.root/'request.json';self.packet.write_text(json.dumps({
            'request':self.fixture.request,'census':{},'transport':{},'application_ready':False,'external_decision_required':True}))
        self.args=['apply','--request',str(self.packet),'--operation','freeze-admission',
            '--operator-root',str(self.custody),'--broker-pins',str(self.root/'pins.json'),
            '--output',str(self.root/'result.json')]
        (self.root/'pins.json').write_text('{}')

    def command(self):
        output=io.StringIO()
        with patch.object(operator,'ROOT',self.candidate),patch.object(decisions,'ROOT',self.candidate),\
             patch.object(operator,'Broker',return_value=self.fixture.broker),\
             patch.object(operator.cli,'runner',return_value=self.fixture.request['runner']),\
             patch.object(operator,'observers',return_value=(self.fixture.observe,None,None)),\
             patch.object(operator.time,'time',return_value=150),\
             contextlib.redirect_stdout(output):
            # Controller's injected clock is bound at definition, so provide
            # its fixed test time through a wrapper around the real entrypoint.
            original=operator.controller.apply
            with patch.object(operator.controller,'apply',side_effect=lambda *args,**kwargs:original(*args,clock=lambda:150,**kwargs)):
                result=operator.main(self.args)
        return result,json.loads(output.getvalue())

    def test_missing_real_ledger_file_refuses_without_request_or_new_decision(self):
        code,value=self.command()
        self.assertEqual(code,1);self.assertEqual(value['status'],'unavailable')
        self.assertEqual(self.fixture.broker.writes,[])
        self.assertEqual(list((self.custody/'decisions').iterdir()),[])
        self.assertFalse((self.root/'result.json').exists())

    def test_explicit_external_fixture_is_read_and_exact_operation_is_retained(self):
        request=self.fixture.request
        record={'schema':1,'request_sha256':request['sha256'],
            'runner_revision':request['runner']['revision'],'repository_id':1223469411,
            'decision':'approve-protected-request','reviewer':{'kind':'authenticated-user','identity':'fixture-user'},
            'operator':self.fixture.current['operator'],
            'provenance':{'surface':'authenticated-user-conversation','reference':'fixture-decision'},
            'recorded_at':120,'expires_at':190}
        path=self.custody/'decisions'/(request['sha256']+'.decision.json')
        path.write_text(json.dumps(record));path.chmod(0o600)
        before=path.read_bytes();code,value=self.command()
        self.assertEqual((code,value['status']),(0,'verified-operation'))
        self.assertEqual(len(self.fixture.broker.writes),1)
        self.assertEqual(path.read_bytes(),before)
        self.assertEqual(len(list((self.custody/'intents').glob('*.intent.json'))),1)
        result=json.loads((self.root/'result.json').read_text())
        self.assertEqual(result['decision']['reviewer']['identity'],'fixture-user')
        self.assertFalse(self.fixture.broker.write_enabled)
