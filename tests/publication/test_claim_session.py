"""Exercise the fixed parent-pipe claim reader without provider traffic."""
import copy
import json
from pathlib import Path
import subprocess
import sys
import unittest

from scripts.governance.transition.providers import InvocationBudget
from scripts.publication.github import claims


ROOT = Path(__file__).resolve().parents[2]
DRIVER = '''
import json,sys
from scripts.publication.github import claims
from scripts.governance.transition.providers import InvocationBudget
value={'status':'verified','purpose':'copy','request_sha256':'a'*64}
session=claims.ClaimSession(value,recheck=lambda:None,fresh=lambda:None,
    budget=InvocationBudget(seconds=int(sys.argv[1])),token=claims._SESSION)
print(json.dumps({**value,'session_operation':'initial','freshness':'native-source-current'}),flush=True)
try: claims.serve(session,input_stream=sys.stdin.buffer,output_stream=sys.stdout)
except Exception as error:
    print(json.dumps({'status':'unavailable','purpose':'copy','error_type':type(error).__name__,
        'writer_grants':False}),flush=True)
    raise SystemExit(1)
'''


class ClaimSessionProcessTests(unittest.TestCase):
    def run_reader(self, commands, *, seconds=5):
        return subprocess.run([sys.executable, '-B', '-c', DRIVER, str(seconds)], input=commands,
            cwd=ROOT, env={'PATH': '/usr/bin:/bin', 'PYTHONDONTWRITEBYTECODE': '1'},
            capture_output=True, timeout=8)

    def test_real_owned_pipe_has_exact_operation_and_freshness_frames(self):
        result = self.run_reader(b'recheck\nfresh\nclose\n')
        self.assertEqual(result.returncode, 0, result.stderr)
        rows = [json.loads(line) for line in result.stdout.splitlines()]
        self.assertEqual([(row.get('session_operation'), row.get('freshness')) for row in rows[:3]],
            [('initial', 'native-source-current'), ('recheck', 'references-clock-current'),
             ('fresh', 'native-source-current')])
        self.assertEqual(rows[3], {'status': 'closed'})

    def test_arbitrary_commands_and_oversize_refuse_without_success_reply(self):
        for command in (b'POST\n', b'{"operation":"fresh"}\n', b'x' * 129):
            with self.subTest(command=command):
                result = self.run_reader(command)
                self.assertEqual(result.returncode, 1, result.stderr)
                rows = [json.loads(line) for line in result.stdout.splitlines()]
                self.assertEqual(len(rows), 2)
                self.assertEqual(rows[-1]['status'], 'unavailable')
                self.assertFalse(rows[-1]['writer_grants'])

    def test_eof_does_not_execute_partial_command(self):
        result = self.run_reader(b'fresh')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(result.stdout.splitlines()), 1)

    def test_idle_parent_cannot_extend_global_deadline(self):
        child = subprocess.Popen([sys.executable, '-B', '-c', DRIVER, '1'], cwd=ROOT,
            env={'PATH': '/usr/bin:/bin', 'PYTHONDONTWRITEBYTECODE': '1'},
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            self.assertEqual(json.loads(child.stdout.readline())['session_operation'], 'initial')
            self.assertEqual(child.wait(timeout=4), 1)
            self.assertEqual(json.loads(child.stdout.readline())['status'], 'unavailable')
        finally:
            if child.poll() is None: child.kill(); child.wait()
            for stream in (child.stdin, child.stdout, child.stderr): stream.close()

    def test_saved_verdict_cannot_construct_session_and_observations_are_finite(self):
        with self.assertRaises(ValueError):
            claims.ClaimSession({}, recheck=lambda: None, fresh=lambda: None,
                budget=InvocationBudget(), token=object())
        observations = []
        session = claims.ClaimSession({}, recheck=lambda: observations.append('recheck'),
            fresh=lambda: observations.append('fresh'), budget=InvocationBudget(), token=claims._SESSION)
        for _ in range(32): session.observe('fresh')
        with self.assertRaises(ValueError): session.observe('fresh')
        self.assertEqual(observations, ['fresh'] * 32)


class ClaimWaitTests(unittest.TestCase):
    def setUp(self):
        self.clock = [0.0]; self.calls = []; self.states = ['missing', 'in_progress', 'success']
        self.meta = {'workflow_run': {'id': 51, 'repository_id': 1223469411, 'head_sha': 'c' * 40}}
        self.run = {'id': 51, 'run_attempt': 1, 'head_sha': 'c' * 40, 'head_branch': 'main',
            'event': 'workflow_dispatch', 'path': claims.contract_claims.CONTROLLER['workflow'],
            'repository': {'id': 1223469411}, 'actor': {'id': 222414480}, 'triggering_actor': {'id': 222414480}}
        self.budget = InvocationBudget(clock=lambda: self.clock[0])

    def rows(self, *args):
        self.calls.append(self.clock[0])
        self.state = self.states.pop(0)
        return [] if self.state == 'missing' else [copy.deepcopy(self.meta)]

    def request(self, path):
        return {**self.run, 'status': 'completed' if self.state in {'success', 'failure'} else self.state,
            'conclusion': self.state if self.state in {'success', 'failure'} else None}

    def test_missing_then_nonterminal_waits_only_for_exact_successful_controller(self):
        from unittest.mock import patch
        with patch.object(claims.claim_reads, 'claim_artifacts', side_effect=self.rows):
            value = claims.await_claim(self, 'foundation-image-claim-' + 'a' * 64, 'c' * 40,
                self.budget, pause=lambda seconds: self.clock.__setitem__(0, self.clock[0] + seconds))
        self.assertEqual(value, [self.meta]); self.assertEqual(self.calls, [0, 3, 6])
        self.assertEqual(self.budget.mutations, 0)

    def test_failed_duplicate_unavailable_and_deadline_never_retry(self):
        from unittest.mock import patch
        for mode in ('failure', 'duplicate', 'unavailable', 'deadline'):
            with self.subTest(mode=mode):
                self.setUp(); pauses = []
                self.states = ['failure']
                if mode == 'deadline': self.clock[0] = 299; self.states = ['missing']
                def rows(*args):
                    if mode == 'duplicate': return [self.meta, self.meta]
                    if mode == 'unavailable': raise ValueError('represented unavailable API')
                    return self.rows()
                with patch.object(claims.claim_reads, 'claim_artifacts', side_effect=rows), self.assertRaises(ValueError):
                    claims.await_claim(self, 'fixed-name', 'c' * 40, self.budget, pause=pauses.append)
                self.assertEqual(pauses, [])
