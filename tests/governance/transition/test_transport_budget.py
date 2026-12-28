"""Charge nested authenticated metadata and actual CLI bodies to one bounded transport."""
import subprocess
import unittest
from scripts.governance.transition.providers import InvocationBudget,Broker
from tests.governance.transition import test_providers as fixtures


class SharedTransportBudgetTests(unittest.TestCase):
    def test_nested_actor_and_target_reads_exhaust_the_same_prewrite_budget(self):
        fixture=fixtures.OperatorCliTests();fixture.setUp();self.addCleanup(fixture.doCleanups)
        budget=InvocationBudget(execute=fixture.executor,maximum_calls=2)
        broker=Broker(fixture.pins,write_enabled=True,execute=budget,environment={})
        with self.assertRaisesRegex(ValueError,'API invocation budget'):
            broker.write('github','PUT','repos/bijux/bijux-std/actions/permissions',{'enabled':False})
        actual=[argv for argv,_ in fixture.calls if len(argv)>1 and argv[1]=='api']
        self.assertEqual(len(actual),2);self.assertEqual(budget.calls,2)
        self.assertFalse(any(argv[argv.index('--method')+1]!='GET' for argv in actual))
        self.assertEqual(budget.observation()['mutation_invocations'],0)

    def test_captured_private_error_bytes_count_without_retaining_them(self):
        budget=InvocationBudget(execute=lambda argv,**keywords:subprocess.CompletedProcess(argv,1,b'',b'private-error'),
                                maximum_bytes=1)
        with self.assertRaisesRegex(ValueError,'captured-byte'):
            budget(['gh','api','--method','GET','user'])
        receipt=budget.observation()
        self.assertEqual(receipt['captured_bytes'],len(b'private-error'))
        self.assertNotIn('private-error',str(receipt))

    def test_elapsed_limit_covers_nested_non_api_configuration_commands(self):
        times=iter([0,0,2])
        budget=InvocationBudget(execute=lambda argv,**keywords:subprocess.CompletedProcess(argv,0,b'host',b''),
                                seconds=1,clock=lambda:next(times))
        with self.assertRaisesRegex(ValueError,'elapsed'):
            budget(['gh','config','get','api_host'])
        self.assertEqual(budget.calls,0)

    def test_confirmed_mutation_invocation_is_counted_even_if_its_body_exceeds_budget(self):
        budget=InvocationBudget(execute=lambda argv,**keywords:subprocess.CompletedProcess(argv,0,b'{}',b''),maximum_bytes=1)
        with self.assertRaises(ValueError):budget(['gh','api','--method','PUT','repos/bijux/bijux-iac/actions/permissions'])
        self.assertEqual(budget.mutations,1)
