"""Shared subprocess accounting never replaces maintained signature semantics."""
import subprocess
import types
import unittest
from scripts.governance.transition.providers import InvocationBudget
from scripts.governance.transition.qualification.process import Processes


def verifier(subject,*,parser=None):
    version=subprocess.check_output(['gh','--version'],text=True)
    if not version.startswith('gh version 2.107.0 '):raise ValueError('version differs')
    result=subprocess.run(['gh','attestation','verify',subject],capture_output=True,check=False,timeout=90)
    if result.returncode:raise ValueError('signature refused')
    return result.stdout


class ProcessBudgetTests(unittest.TestCase):
    def setUp(self):
        self.now=0.;self.calls=[];self.code=0
        def execute(argv,**kwargs):
            self.calls.append((argv,kwargs));self.now+=.1
            return subprocess.CompletedProcess(argv,self.code,b'gh version 2.107.0 accepted\n' if '--version' in argv else b'{}',b'')
        self.budget=InvocationBudget(execute=execute,clock=lambda:self.now)
        owner=self
        class Broker:
            write_enabled=False;environment={};pins={'github':{'path':'/pinned/gh'}}
            execute=owner.budget
            def check_environment(self):pass
            def check_binary(self,provider):pass
        self.broker=Broker();self.process=Processes(self.broker)

    def test_exact_maintained_code_runs_both_commands_through_shared_accounting(self):
        original_globals=verifier.__globals__['subprocess']
        self.assertEqual(self.process.maintained(types.SimpleNamespace(verify=verifier),'subject.json'),b'{}')
        self.assertIs(verifier.__globals__['subprocess'],original_globals)
        self.assertEqual(self.process.calls['maintained-verifier'],2)
        self.assertEqual(self.budget.bytes,len(b'gh version 2.107.0 accepted\n{}'))
        self.assertTrue(all(argv[0]=='/pinned/gh' for argv,_ in self.calls))
        self.code=1
        with self.assertRaises(ValueError):self.process.maintained(types.SimpleNamespace(verify=verifier),'subject.json')

    def test_verifier_and_parser_clamp_to_remaining_deadline_and_stop_on_exhaustion(self):
        self.now=299.5
        self.process.maintained(types.SimpleNamespace(verify=verifier),'subject.json')
        self.assertLessEqual(self.calls[-1][1]['timeout'],.4+.0001)
        self.process.parser(['/pinned/python','-B','-I','-S','-c','controlled'],env={},capture_output=True)
        self.assertLessEqual(self.calls[-1][1]['timeout'],.3+.0001)
        self.now=300;calls=len(self.calls)
        with self.assertRaises(ValueError):self.process.parser(['/pinned/python','-B','-I','-S','-c','controlled'],env={})
        self.assertEqual(len(self.calls),calls)

    def test_proof_writer_and_ambient_parser_environment_refuse(self):
        with self.assertRaises(ValueError):self.process.parser(['/pinned/python','-B','-I','-S','-c','controlled'],env={'PYTHONPATH':'candidate'})
        self.broker.write_enabled=True
        with self.assertRaises(ValueError):self.process.maintained(types.SimpleNamespace(verify=verifier),'subject.json')
        self.assertEqual(self.calls,[])


class SharedInvocationDeadlineTests(unittest.TestCase):
    def test_all_cli_processes_use_remaining_shared_deadline_including_settings_calls(self):
        now=[0.];calls=[]
        def execute(argv,**kwargs):
            calls.append(kwargs);return subprocess.CompletedProcess(argv,0,b'{}',b'')
        budget=InvocationBudget(execute=execute,clock=lambda:now[0])
        now[0]=299.75
        budget(['/pinned/gh','api','--method','GET','repos/bijux/bijux-iac'],timeout=30)
        self.assertEqual(calls[-1]['timeout'],.25)
        budget(['/pinned/gh','config','get','api_host'],timeout=30)
        self.assertEqual(calls[-1]['timeout'],.25)
        now[0]=300
        with self.assertRaises(ValueError):budget(['/pinned/gh','--version'],timeout=30)
        self.assertEqual(len(calls),2)
