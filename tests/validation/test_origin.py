"""Reviewed transport preserves bytes and never executes candidate checkout code."""
import base64
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from scripts.validation.github import origin


class OriginTests(unittest.TestCase):
    def setUp(self):
        self.files={'scripts/validation/github/collector.py':b'reviewed collector\n','accepted-contract.json':b'{"schema":1}\n'}
        self.packet={'files':{name:base64.b64encode(body).decode() for name,body in self.files.items()},
            'sha256':{name:hashlib.sha256(body).hexdigest() for name,body in self.files.items()}}
        root=Path(__file__).resolve().parents[2]/'artifacts/native-infrastructure/origin-tests';root.mkdir(parents=True,exist_ok=True)
        self.directory=tempfile.TemporaryDirectory(dir=root);self.addCleanup(self.directory.cleanup)

    def workflow(self):return json.loads(origin.render(json.dumps(self.packet).encode()))

    def extract(self,value):
        for step in value['jobs']['origin']['steps']:
            if 'run' not in step or step['name']=='Independently collect complete infrastructure execution':break
            result=subprocess.run(['/bin/bash','-e','-o','pipefail','-c',step['run']],cwd=self.directory.name,capture_output=True)
            if result.returncode:return result
        return result

    def test_roundtrip_all_reviewed_bytes_before_execution(self):
        value=self.workflow();self.assertEqual(self.extract(value).returncode,0)
        source=Path(self.directory.name)/origin.OWNER/'source'
        for name,body in self.files.items():self.assertEqual((source/name).read_bytes(),body)
        self.assertTrue(all(len(step.get('run',''))<=18000 for step in value['jobs']['origin']['steps']))
        self.assertFalse(any('checkout@' in step.get('uses','') for step in value['jobs']['origin']['steps']))
        self.assertEqual(set(value['on']['workflow_call']['inputs']),{'tested-source-revision'})

    def test_corrupt_compressed_transport_refuses_before_source_extract(self):
        value=self.workflow();step=value['jobs']['origin']['steps'][0]
        body=step['run'];start=body.index("BIJUX_SOURCE'\n")+len("BIJUX_SOURCE'\n")
        step['run']=body[:start]+('A' if body[start]!='A' else 'B')+body[start+1:]
        self.assertNotEqual(self.extract(value).returncode,0)
        self.assertFalse((Path(self.directory.name)/origin.OWNER/'source').exists())

    def test_changed_individual_hash_and_unsafe_paths_refuse(self):
        for name in ['../outside','/absolute','a/../outside']:
            value=json.loads(json.dumps(self.packet));value['files'][name]=value['files'].pop('accepted-contract.json')
            value['sha256'][name]=value['sha256'].pop('accepted-contract.json')
            with self.subTest(name=name),self.assertRaises(AssertionError):origin.render(json.dumps(value).encode())
        self.packet['sha256']['accepted-contract.json']='0'*64
        with self.assertRaises(AssertionError):self.workflow()
