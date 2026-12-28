"""The actual late settings callback never gives proof transport a writer."""
import importlib
import json
import subprocess
import unittest
from unittest.mock import patch
from scripts.governance.transition.providers import Broker,InvocationBudget
from scripts.governance.transition.github.proof_transport import Reader
from scripts.governance.transition.qualification import session
from scripts.governance.transition.qualification.verification import Capability,_TOKEN
from scripts.governance.transition.preflight import broker_view
from tests.governance.transition import test_providers as tools_fixture
from tests.governance.transition import test_activation as activation_fixtures
from tests.validation.fixtures import modules


class LateReadOnlyProofTests(unittest.TestCase):
    def setUp(self):
        self.fixture=activation_fixtures.AdmittedActivationControllerTests();self.fixture.setUp();self.addCleanup(self.fixture.doCleanups)
        self.host=self.fixture.host;self.tools=tools_fixture.OperatorCliTests();self.tools.setUp();self.addCleanup(self.tools.doCleanups)
        self.calls=[];self.phases=[]
        def execute(argv,**kwargs):
            if argv[1]!='api':return self.tools.executor(argv,**kwargs)
            method=argv[argv.index('--method')+1]
            path=next(arg for arg in argv if arg=='user' or arg.startswith('repos/'))
            self.calls.append((method,path))
            if path=='user':value={'id':222414480,'login':'bijux'}
            elif path=='repos/bijux/bijux-iac':
                value={'id':1223469411,'full_name':'bijux/bijux-iac','default_branch':'main','private':False,
                       'owner':{'id':222414480,'login':'bijux'}}
                self.phases.append(self.settings.write_enabled)
            elif method=='DELETE':
                self.host.current['github']['rulesets']=[row for row in self.host.current['github']['rulesets']
                                                       if row['id']!=int(path.rsplit('/',1)[1])]
                value=None
            else:value=self.original.read('github',path)
            data=tools_fixture.envelope(value) if '--include' in argv else json.dumps(value).encode()
            return subprocess.CompletedProcess(argv,0,data,b'')
        self.budget=InvocationBudget(execute=execute)
        self.settings=Broker(self.tools.pins,execute=self.budget,environment={})
        self.original=self.host.broker;self.host.broker=self.settings
        self.host.current['operator_transport']=broker_view(self.settings)
        raw={key:value for key,value in self.host.request.items() if key!='sha256'}
        raw['before']=self.host.observe()
        from scripts.governance.transition.requests import seal
        self.host.request=seal(raw,now=150)
        actual=modules();native=actual[4].NativeAPI;closure=importlib.import_module(actual[1].__package__+'.closure')
        owner=self
        class Admission:
            def __init__(self,*args,**kwargs):pass
            def current(self,**kwargs):return None
        self.admission=Admission
        def proofs(admitted,*,broker,**kwargs):
            owner.readonly=broker
            reader=Reader('bijux/bijux-iac',broker=broker,native_class=native,closure=closure)
            class Observed:
                def __init__(self):self.admitted=admitted
                def fresh(self):
                    # This is the real Reader guard and pinned CLI transport,
                    # reached inside the real Broker's already-armed callback.
                    reader.metadata('bijux/bijux-iac')
                def observe(self):return Capability(self,owner.fixture.cap.summary(),_TOKEN)
            return Observed()
        self.proofs=proofs

    def collect(self):
        with patch.object(session,'Admitted',self.admission),patch.object(session,'Proofs',side_effect=self.proofs):
            return session.collect('represented-operator','bijux/bijux-iac',ledger=None,broker=self.settings,
                                   runs={},trusted_root='represented-root',clock=lambda:150)

    def test_separate_readonly_instance_shares_exact_budget_and_survives_armed_callback(self):
        capability=self.collect()
        self.assertIsNot(self.readonly,self.settings);self.assertIs(self.readonly.execute,self.settings.execute)
        self.assertEqual(self.readonly.pins,self.settings.pins)
        self.assertIsNot(self.readonly.environment,self.settings.environment)
        self.host.apply('retire-legacy-admission',qualification=capability)
        self.assertEqual(sum(method=='DELETE' for method,_ in self.calls),1)
        self.assertIn(True,self.phases)
        self.assertFalse(self.readonly.write_enabled);self.assertFalse(self.settings.write_enabled)

    def test_original_shared_writer_instance_reproduces_refusal_before_delete(self):
        with patch.object(session,'Broker',return_value=self.settings):capability=self.collect()
        with self.assertRaisesRegex(ValueError,'writer'):self.host.apply('retire-legacy-admission',qualification=capability)
        self.assertEqual(sum(method=='DELETE' for method,_ in self.calls),0)
        self.assertFalse(self.settings.write_enabled)
