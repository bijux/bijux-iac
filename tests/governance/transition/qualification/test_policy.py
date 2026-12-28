"""Private trust admission cannot be replaced by observed hashes or candidate flags."""
import copy
import json
from pathlib import Path
import unittest
from unittest.mock import patch
from scripts.governance.transition import decisions,requests
from scripts.governance.transition.qualification import policy,parser
from scripts.governance.transition.github.native_policy import contract
from tests.governance.transition import test_decisions as fixtures


def candidate(repository='bijux/bijux-iac'):
    declared=contract(repository);bindings=declared['declaration']['producer_bindings']
    roles={name:{'workflow_id':index+1,'root_path':row['root'],'root_sha256':'d'*64,
        'signer_path':row['callee'],'signer_revision':'e'*40,'signer_sha256':'f'*64,
        'signer_job_name':row['signer_context'],'closure':{'nodes':[{'represented':True}],'edges':[]},'config':{}}
        for index,(name,row) in enumerate(bindings['roles'].items())}
    return {'schema':1,'repository':repository,'repository_id':bindings['repository_id'],'owner_id':222414480,
        'standard':declared['standard'],'contract_sha256':declared['contract_sha256'],
        'trusted_root_sha256':'1'*64,'parser':dict.fromkeys(parser.FIELDS,'represented'),'roles':roles}


class ProductionPolicyTests(unittest.TestCase):
    def setUp(self):
        self.host=fixtures.ExternalDecisionTests();self.host.setUp();self.addCleanup(self.host.doCleanups)
        self.root=self.host.operator;(self.root/'policies').mkdir(mode=0o700)
        self.now=150;self.policy=candidate();payload=copy.deepcopy(self.host.request);payload.pop('sha256')
        payload.update(before={'production_policy':self.policy},allowed_operations=[policy.OPERATION])
        self.request=requests.seal(payload,now=self.now);self.host.request=self.request
        self.host.record.update(request_sha256=self.request['sha256'])
        self.path=self.root/'policies'/'1223469411.policy.json'
        self.path.write_text(json.dumps({'policy':self.policy,'admission_request':self.request}));self.path.chmod(0o600)
        patched=patch.object(policy,'ROOT',self.host.candidate);patched.start();self.addCleanup(patched.stop)
        self.ledger=decisions.DecisionLedger(self.root);self.addCleanup(self.ledger.close)

    def load(self):
        return policy.Admitted(self.root,'bijux/bijux-iac',ledger=self.ledger,
            runner=lambda:self.request['runner'],standard=lambda:self.request['standard'],
            sources=lambda:self.request['sources'],operator=lambda:self.host.actors,clock=lambda:self.now)

    def test_hashes_and_source_flags_never_supply_missing_external_user_consent(self):
        with self.assertRaises(ValueError):self.load()
        self.host.retain_fixture();loaded=self.load()
        self.assertEqual(loaded.current()['policy'],self.policy)
        self.assertEqual(list((self.root/'policies').iterdir()),[self.path])
        self.now=190
        with self.assertRaises(ValueError):loaded.current()

    def test_changed_policy_or_late_source_cannot_borrow_a_previous_decision(self):
        self.host.retain_fixture();loaded=self.load();value=json.loads(self.path.read_bytes())
        value['policy']['roles']['common']['root_sha256']='2'*64;self.path.write_text(json.dumps(value))
        with self.assertRaises(ValueError):loaded.current()
        self.path.write_text(json.dumps({'policy':self.policy,'admission_request':self.request}))
        self.request['sources']['bijux/bijux-std']['github']='3'*40
        with self.assertRaises(ValueError):loaded.current()

    def test_namespace_missing_role_or_changed_owned_root_refuses(self):
        for mutate in [lambda value:value.update(repository='bijux/bijux-iac-qualification'),
                       lambda value:value.update(owner_id=True),
                       lambda value:value['roles'].pop('review'),
                       lambda value:value['roles']['common'].update(root_path='.github/workflows/other.yml'),
                       lambda value:value.update(approved=True)]:
            value=copy.deepcopy(self.policy);mutate(value)
            with self.subTest(value=value),self.assertRaises(ValueError):policy.validate(value)

    def test_public_or_aliased_private_policy_refuses(self):
        self.host.retain_fixture();self.path.chmod(0o644)
        with self.assertRaises(ValueError):self.load()
        self.path.chmod(0o600);other=self.path.with_name('alias');other.hardlink_to(self.path)
        with self.assertRaises(ValueError):self.load()


class StructuralParserTests(unittest.TestCase):
    def setUp(self):
        self.host=fixtures.ExternalDecisionTests();self.host.setUp();self.addCleanup(self.host.doCleanups)
        self.runtime=self.host.root/'runtime';self.runtime.mkdir();self.python=self.runtime/'python'
        self.python.write_bytes(b'represented executable');self.yaml=self.host.root/'yaml';self.yaml.mkdir()
        (self.yaml/'__init__.py').write_text('represented package')
        import hashlib
        self.value={'python':str(self.python),'python_sha256':hashlib.sha256(self.python.read_bytes()).hexdigest(),
            'runtime':str(self.runtime),'runtime_sha256':parser.tree(self.runtime),
            'yaml':str(self.yaml),'yaml_sha256':parser.tree(self.yaml)}

    def test_exact_pins_isolation_and_version_contract_are_supplied_before_execution(self):
        import subprocess
        calls=[]
        def execute(argv,**kwargs):
            calls.append((argv,kwargs));return subprocess.CompletedProcess(argv,0,b'{"jobs":{}}',b'')
        parsed=parser.Parser(self.value,execute=execute)
        self.assertEqual(parsed(b'jobs: {}'),{'jobs':{}})
        argv,kwargs=calls[0];self.assertEqual(argv[1:4],['-B','-I','-S']);self.assertEqual(kwargs['env'],{})
        self.assertIn('3,14,4',argv[-1]);self.assertIn('6.0.3',argv[-1])
        (self.yaml/'__init__.py').write_text('changed')
        with self.assertRaises(ValueError):parsed(b'jobs: {}')
        self.assertEqual(len(calls),1)

    def test_symlink_escape_hardlink_and_changed_runtime_refuse(self):
        (self.runtime/'escape').symlink_to(self.yaml)
        with self.assertRaises(ValueError):parser.tree(self.runtime)
        (self.runtime/'escape').unlink();self.python.write_bytes(b'changed')
        with self.assertRaises(ValueError):parser.Parser(self.value)
