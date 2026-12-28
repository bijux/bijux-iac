"""Exercise real broker, census and operator callbacks inside the unchanged finite budget."""
import copy
import json
import subprocess
import unittest
from unittest.mock import patch

from scripts.governance.transition import controller,operator,preflight,requests
from scripts.governance.transition.observations import Census,operator_census
from scripts.governance.transition.providers import Broker,InvocationBudget
from tests.governance.transition import test_preflight as observations
from tests.governance.transition import test_providers as transport
from tests.governance.transition import test_recovery_custody as custody
from tests.governance.transition.isolated import test_protocol as isolated
from scripts.governance.transition.outcomes import controller as outcome_controller
from scripts.governance.transition.outcomes import custody as outcome_custody


class Clock:
    value=0.0
    def __call__(self):return self.value


class ProviderCLI:
    """Only process execution is represented; broker parsing and accounting stay live."""
    def __init__(self):
        self.tools=transport.OperatorCliTests();self.tools.setUp()
        self.public=observations.Fixture();self.qualification=isolated.RehearsalProvider()
        self.clock=Clock();self.overrides={};self.before_guard=None;self.broker=None
        self.mutations=[];self.calls=[]

    def response(self,provider,path):
        if (provider,path.split('?')[0]) in self.overrides:
            return {'status':200,'pagination':{},'body':self.overrides[(provider,path.split('?')[0])]}
        prefix=self.qualification.prefix;suffix=path.split('?')[0].removeprefix(prefix)
        if provider=='github' and path.split('?')[0]==prefix+'/rules/branches/main':
            rows=[{**copy.deepcopy(rule),'ruleset_id':row['id'],
                   'ruleset_source':self.qualification.repository,'ruleset_source_type':'Repository'}
                  for row in self.qualification.rulesets
                  if row.get('conditions',{}).get('ref_name',{}).get('include')==['~DEFAULT_BRANCH']
                  for rule in row['rules']]
            return {'status':200,'pagination':{},'body':rows}
        if provider=='github' and path.startswith(prefix) and (suffix in {
                '', '/git/ref/heads/main','/git/ref/heads/authority-rehearsal',
                '/rulesets','/rules/branches/authority-rehearsal','/actions/permissions',
                '/actions/permissions/workflow','/actions/workflows'} or suffix.startswith('/rulesets/')):
            return self.qualification.read_response(provider,path)
        return self.public.read_response(provider,path)

    def execute(self,argv,**keywords):
        if argv[1]!='api':return self.tools.executor(argv,**keywords)
        self.clock.value+=1.3
        provider='github' if argv[0]==self.tools.pins['github']['path'] else 'gitlab'
        path=next(value for value in argv[2:] if value=='user' or value.startswith(('repos/','projects/')))
        method=argv[argv.index('--method')+1];self.calls.append((provider,method,path))
        if self.before_guard is not None and self.broker.write_enabled and path=='user':
            callback=self.before_guard;self.before_guard=None;callback()
        if method!='GET':
            body=json.loads(keywords['input']);self.mutations.append((provider,method,path,body))
            value={'status':200,'pagination':{},'body':self.qualification.write(method,path,body)}
        else:value=self.response(provider,path)
        headers=''.join(key+': '+('' if number is None else str(number))+'\r\n'
                        for key,number in value['pagination'].items())
        return subprocess.CompletedProcess(argv,0,transport.envelope(value['body'],headers),b'')

    def connect(self):
        self.clock.value=0.0
        self.budget=InvocationBudget(execute=self.execute,clock=self.clock)
        self.broker=Broker(self.tools.pins,execute=self.budget,environment={})
        return self.broker


class OperatorBudgetTests(unittest.TestCase):
    def setUp(self):
        self.server=ProviderCLI();self.addCleanup(self.server.tools.doCleanups)
        self.host=custody.HistoricalCustodyTests();self.host.setUp();self.addCleanup(self.host.doCleanups)
        broker=self.server.connect();repository=self.server.qualification.repository
        current=preflight.observe(Census(broker),repository)
        value=copy.deepcopy(self.host.fixture.request);value.pop('sha256')
        value.update(repository={'name':repository,'id':1513781568,'owner_id':222414480,
                                 'ref':'refs/heads/authority-rehearsal'},
                     scope='isolated-rehearsal',before=current,sources=current['sources'],
                     expires_at=1000,allowed_operations=['install-rehearsal-history'])
        self.request=requests.seal(value,now=150)
        record={**copy.deepcopy(self.host.record),'request_sha256':self.request['sha256'],
                'repository_id':1513781568,'expires_at':900}
        path=self.host.operator/'decisions'/(self.request['sha256']+'.decision.json')
        path.write_text(json.dumps(record));path.chmod(0o600)
        self.server.connect()

    def apply(self,apply=controller.apply):
        callbacks=operator.execution_observers(self.server.broker,self.request,self.host.operator)
        return apply(self.request,'install-rehearsal-history',store=self.host.fixture.store,
            ledger=self.host.ledger,broker=self.server.broker,**callbacks,
            runner=lambda:self.request['runner'],standard=lambda:self.request['standard'],
            clock=lambda:150+int(self.server.clock.value))

    def test_complete_real_callback_graph_converges_within_the_original_budget(self):
        result=self.apply();usage=self.server.budget.observation()
        self.assertTrue(result['remote_writes']);self.assertEqual(len(self.server.mutations),1)
        self.assertLess(usage['seconds'],300);self.assertLess(usage['api_invocations'],512)
        self.assertLess(usage['captured_bytes'],64*1024*1024)
        self.assertEqual(usage['mutation_invocations'],1)
        self.assertFalse(self.server.broker.write_enabled)
        self.assertFalse(list((self.host.operator/'intents').glob('*.unresolved.json')))
        self.usage=usage

    def assert_late_drift(self,field):
        if field=='source':
            def changed():self.server.overrides[('github','repos/bijux/bijux-iac/git/ref/heads/main')]={'object':{'sha':'f'*40}}
        else:
            def changed():self.server.overrides[('github',self.server.qualification.prefix+'/collaborators')]=[{'id':7,'role_name':'admin'}]
        self.server.before_guard=changed
        with self.assertRaises(ValueError):self.apply()
        self.assertEqual(self.server.mutations,[])
        self.assertFalse(self.server.broker.write_enabled)
        self.assertEqual(len(list((self.host.operator/'intents').glob('*.unresolved.json'))),1)

    def test_late_source_drift_still_blocks_before_the_actual_api_mutation(self):
        self.assert_late_drift('source')

    def test_late_role_drift_still_blocks_before_the_actual_api_mutation(self):
        self.assert_late_drift('role')


class StagingCensusBudgetTests(unittest.TestCase):
    def setUp(self):
        self.server=ProviderCLI();self.addCleanup(self.server.tools.doCleanups)
        self.server.connect()

    def test_source_inspection_spans_two_complete_equal_censuses_and_counts_elapsed_time(self):
        repository='bijux/bijux-iac';prefix='repos/'+repository
        rows=[{'id':index,'source':repository,'source_type':'Repository','name':'retained '+str(index),
               'target':'branch','enforcement':'active',
               'conditions':{'ref_name':{'include':['refs/heads/retained-'+str(index)],'exclude':[]}},
               'bypass_actors':[],'rules':[{'type':'deletion'}]} for index in range(1,9)]
        self.server.overrides[('github',prefix+'/rulesets')]=rows
        for row in rows:self.server.overrides[('github',prefix+'/rulesets/'+str(row['id']))]=row
        reader=operator_census(self.server.broker)
        def inspect(repository,revision):
            self.server.clock.value+=80
            return {'repository':repository,'revision':revision,'files':{}}
        with patch('scripts.governance.transition.github.validation_source.observe',side_effect=inspect):
            value=preflight.observe(reader,'bijux/bijux-iac',validation_source=True)
        self.assertEqual(value['unavailable'],[])
        self.assertLessEqual(reader.reads,160)
        self.assertAlmostEqual(self.server.budget.observation()['seconds'],reader.reads*1.3+80,places=3)
        self.assertGreater(self.server.budget.observation()['seconds'],180)
        self.assertLess(self.server.budget.observation()['seconds'],300)
        self.assertEqual(self.server.mutations,[])


    def test_changed_roles_during_source_inspection_do_not_qualify(self):
        def inspect(*args):
            self.server.overrides[('github','repos/bijux/bijux-iac/collaborators')]=[{'id':7,'role_name':'admin'}]
            return {}
        with patch('scripts.governance.transition.github.validation_source.observe',side_effect=inspect):
            with self.assertRaises(ValueError):
                preflight.observe(Census(self.server.broker),'bijux/bijux-iac',validation_source=True)
        self.assertEqual(self.server.mutations,[])

    def test_operator_census_uses_the_same_invocation_deadline_not_a_hidden_shorter_cap(self):
        reader=operator_census(self.server.broker)
        self.assertEqual(reader.maximum_reads,160)
        self.assertEqual(reader.maximum_bytes,32*1024*1024)
        self.assertEqual(reader.deadline,self.server.budget.started+300)
        self.server.clock.value=181
        self.assertIsInstance(reader.read('github','user'),dict)
        self.server.clock.value=300
        with self.assertRaises(ValueError):reader.read('github','user')
        self.assertEqual(self.server.mutations,[])

class OutcomeBudgetTests(unittest.TestCase):
    def setUp(self):
        self.server=ProviderCLI();self.addCleanup(self.server.tools.doCleanups)
        self.host=custody.HistoricalCustodyTests();self.host.setUp();self.addCleanup(self.host.doCleanups)
        self.base=150;self.repository=self.server.qualification.repository
        self.server.connect();current=preflight.observe(Census(self.server.broker),self.repository)
        payload=copy.deepcopy(self.host.fixture.request);payload.pop('sha256')
        payload.update(repository={'name':self.repository,'id':1513781568,'owner_id':222414480,
                                   'ref':'refs/heads/authority-rehearsal'},
            scope='isolated-rehearsal',before=current,sources=current['sources'],expires_at=10000,
            allowed_operations=sorted(isolated.protocol.OPERATIONS))
        self.original=requests.seal(payload,now=150)
        self.approve(self.original,120,9900)
        for operation in ('install-rehearsal-history','install-rehearsal-legacy','freeze-rehearsal-legacy'):
            self.operation(operation)
        self.server.qualification.fail_after_write=True
        with self.assertRaises(ValueError):self.operation('install-rehearsal-native')
        self.server.qualification.fail_after_write=False
        (self.host.operator/'outcomes').mkdir(mode=0o700)
        (self.host.operator/'outcomes'/'1513781568').mkdir(mode=0o700)
        patcher=patch.object(outcome_controller,'ROOT',self.host.candidate)
        patcher.start();self.addCleanup(patcher.stop)
        self.server.connect()
        self.observe=operator.observers(self.server.broker,self.original,self.host.operator)[0]
        self.request,_=outcome_controller.prepare(self.host.operator,self.original['sha256'],self.repository,
            observe=self.observe,runner=lambda:self.original['runner'],standard=lambda:self.original['standard'],
            clock=self.clock,lifetime=1000)
        self.approve(self.request,self.request['issued_at']+1,self.request['expires_at']-1)
        self.base=self.request['issued_at']+2;self.server.connect()
        self.observe=operator.observers(self.server.broker,self.original,self.host.operator)[0]

    def approve(self,request,issued,expiry):
        record={**copy.deepcopy(self.host.record),'request_sha256':request['sha256'],
                'repository_id':1513781568,'recorded_at':issued,'expires_at':expiry}
        path=self.host.operator/'decisions'/(request['sha256']+'.decision.json')
        path.write_text(json.dumps(record));path.chmod(0o600)

    def clock(self):return self.base+int(self.server.clock.value)

    def operation(self,operation):
        self.server.connect()
        try:
            return controller.apply(self.original,operation,store=self.host.fixture.store,ledger=self.host.ledger,
                broker=self.server.broker,**operator.execution_observers(self.server.broker,self.original,self.host.operator),
                runner=lambda:self.original['runner'],standard=lambda:self.original['standard'],clock=self.clock)
        finally:self.base+=int(self.server.clock.value)+1

    def adopt(self):
        return outcome_controller.adopt(self.request,self.host.operator,broker=self.server.broker,
            observe=self.observe,runner=lambda:self.original['runner'],standard=lambda:self.original['standard'],
            clock=self.clock)

    def test_complete_reconciliation_callback_graph_stays_read_only_and_within_original_bounds(self):
        writes=len(self.server.mutations);result=self.adopt();usage=self.server.budget.observation()
        self.assertEqual(result['status'],'reconciled-current-effect')
        self.assertEqual(len(self.server.mutations),writes);self.assertEqual(usage['mutation_invocations'],0)
        self.assertLess(usage['seconds'],300);self.assertLess(usage['api_invocations'],512)
        self.assertLess(usage['captured_bytes'],64*1024*1024)
        self.assertFalse(list((self.host.operator/'intents').glob('*.unresolved.json')))
        self.usage=usage

    def test_source_drift_after_later_record_keeps_the_original_hold(self):
        retain=outcome_custody.retain
        def delayed(*args):
            value=retain(*args)
            self.server.overrides[('github','repos/bijux/bijux-iac/git/ref/heads/main')]={'object':{'sha':'f'*40}}
            return value
        with patch.object(outcome_custody,'retain',side_effect=delayed):
            with self.assertRaises(ValueError):self.adopt()
        self.assertEqual(self.server.budget.mutations,0)
        self.assertTrue(list((self.host.operator/'intents').glob('*.unresolved.json')))
