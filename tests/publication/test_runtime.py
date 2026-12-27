"""Proof tooling is admitted by archive, executable and runtime identities."""
import copy
import hashlib
import io
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch
import zipfile
from scripts.inventory.repositories import ROOT
from scripts.publication import runtime

class VerifierRuntimeTests(unittest.TestCase):
    def setUp(self):
        folder=ROOT/'artifacts/publication-handover/tests';folder.mkdir(parents=True,exist_ok=True)
        self.storage=tempfile.TemporaryDirectory(dir=folder);self.addCleanup(self.storage.cleanup)
        self.root=Path(self.storage.name);self.lock=runtime.release();self.binary=b'controlled verifier\n';self.payloads={};self.calls=[]
        for target,row in self.lock['platforms'].items():
            stream=io.BytesIO()
            if target=='linux_amd64':
                with tarfile.open(fileobj=stream,mode='w:gz') as archive:
                    item=tarfile.TarInfo(row['member']);item.size=len(self.binary);archive.addfile(item,io.BytesIO(self.binary))
            else:
                with zipfile.ZipFile(stream,'w') as archive:archive.writestr(row['member'],self.binary)
            self.payloads[row['url']]=stream.getvalue();row['archive_sha256']=hashlib.sha256(stream.getvalue()).hexdigest();row['executable_sha256']=hashlib.sha256(self.binary).hexdigest()
    def download(self,url,path):path.write_bytes(self.payloads[url])
    def execute(self,path):
        self.assertEqual(path.read_bytes(),self.binary);self.calls.append(path);return 'gh version 2.107.0 (controlled)'
    def install(self,target='linux_amd64',**kwargs):return runtime.install(self.root,self.lock,target,download=self.download,execute=self.execute,**kwargs)
    def test_each_platform_fresh_and_offline_reuse(self):
        for target in runtime.PLATFORMS:self.install(target);self.install(target,offline=True)
        self.assertEqual(len(self.calls),4)
    def test_missing_offline_and_unsupported_platform(self):
        for target,options in [('linux_amd64',dict(offline=True)),('linux_arm64',{})]:
            with self.subTest(target=target),self.assertRaises(ValueError):self.install(target,**options)
        self.assertFalse(self.calls)
    def test_corrupt_supply_refuses_before_parser_and_execution(self):
        self.payloads[self.lock['platforms']['linux_amd64']['url']]=b'poison'
        with patch.object(tarfile,'open',side_effect=AssertionError('parser reached')),self.assertRaisesRegex(ValueError,'archive differs'):self.install()
        self.assertFalse(self.calls)
    def test_cached_poison_is_preserved(self):
        for name in ('archive','gh','installation.json'):
            original=self.root;self.root=original/name;self.root.mkdir()
            executable=self.install();path=executable.parent/(self.lock['platforms']['linux_amd64']['archive'] if name=='archive' else name)
            path.write_bytes(b'poison');self.calls.clear()
            with self.subTest(name=name),self.assertRaises(ValueError):self.install(offline=True)
            self.assertFalse(self.calls);self.assertEqual(path.read_bytes(),b'poison');self.root=original
    def test_executable_and_version_mismatch(self):
        self.lock['platforms']['linux_amd64']['executable_sha256']='a'*64
        with self.assertRaisesRegex(ValueError,'executable differs'):self.install()
        self.assertFalse(self.calls)
        self.lock['platforms']['linux_amd64']['executable_sha256']=hashlib.sha256(self.binary).hexdigest()
        with self.assertRaisesRegex(ValueError,'version differs'):runtime.install(self.root,self.lock,'linux_amd64',download=self.download,execute=lambda _: 'gh version 2.106.0 (controlled)')
    def test_closed_lock_and_unsafe_inventory(self):
        for mutate in (lambda x:x.update(version='2.106.0'),lambda x:x['platforms'].update(linux_arm64={}),lambda x:x['platforms']['linux_amd64'].update(url='https://example.com/gh')):
            value=copy.deepcopy(runtime.release());mutate(value)
            with self.assertRaises(ValueError):runtime.release_value(value)
        row=self.lock['platforms']['linux_amd64']
        with self.assertRaises(ValueError):runtime.validate_members([('../escape',1,False),(row['member'],1,False)],row)
    def test_native_gate_and_controller_share_locked_runtime(self):
        from tests.publication.test_pipeline import documents
        for job in (documents(ROOT/'.gitlab-ci.yml')[-1]['contracts'],documents(ROOT/'.gitlab/publication-control.yml')[-1]['publication / control']):
            self.assertEqual(job['image'],runtime.BASE_IMAGE)
            self.assertIn('python3 -B -m scripts.publication.runtime',job['before_script'])
            self.assertIn('. artifacts/publication/runtime/env.sh',job['before_script'])
            self.assertNotIn('apt-get','\n'.join(job['before_script']))
