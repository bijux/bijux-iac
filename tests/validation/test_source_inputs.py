"""Independent immutable input census rejects missing or substituted bytes."""
import hashlib
import io
import tarfile
import unittest
from unittest.mock import patch
from scripts.validation.github import source_inputs
from scripts.execution.inputs import selected


class Budget:
    def __init__(self,limit=1024):self.bytes=0;self.limit=limit
    def reserve_expansion(self,count):
        self.bytes+=count
        if self.bytes>self.limit:raise ValueError('budget')


def archive(rows):
    stream=io.BytesIO()
    with tarfile.open(fileobj=stream,mode='w:gz') as value:
        for name,body,kind in rows:
            row=tarfile.TarInfo('source/'+name);row.size=len(body);row.type=kind
            value.addfile(row,io.BytesIO(body))
    return stream.getvalue()


class SourceInputsTests(unittest.TestCase):
    def setUp(self):
        self.name='scripts/owned.py';self.body=b'reviewed ordinary input\n'
        self.expected={self.name:{'sha':hashlib.sha1(b'blob '+str(len(self.body)).encode()+b'\0'+self.body).hexdigest()}}

    def read(self,rows,expected=None,budget=None):
        return source_inputs.archive_inputs(budget or Budget(),archive(rows),self.expected if expected is None else expected)

    def test_exact_git_blob_bytes_qualify(self):
        self.assertEqual(self.read([(self.name,self.body,tarfile.REGTYPE)]),{self.name:hashlib.sha256(self.body).hexdigest()})

    def test_changed_bytes_refuse(self):
        with self.assertRaises(ValueError):self.read([(self.name,b'substitute',tarfile.REGTYPE)])

    def test_missing_input_refuses(self):
        with self.assertRaises(ValueError):self.read([])

    def test_extra_selected_input_refuses(self):
        with self.assertRaises(ValueError):self.read([(self.name,self.body,tarfile.REGTYPE),('scripts/extra.py',b'x',tarfile.REGTYPE)])

    def test_link_input_refuses(self):
        with self.assertRaises(ValueError):self.read([(self.name,b'',tarfile.SYMTYPE)])

    def test_duplicate_input_refuses(self):
        with self.assertRaises(ValueError):self.read([(self.name,self.body,tarfile.REGTYPE)]*2)

    def test_path_escape_refuses(self):
        with self.assertRaises(ValueError):self.read([('../scripts/owned.py',self.body,tarfile.REGTYPE)])

    def test_expansion_budget_refuses_even_unselected_bytes(self):
        with self.assertRaises(ValueError):self.read([('README.md',b'x'*100,tarfile.REGTYPE)],budget=Budget(50))

    def test_source_origin_and_redirect_refuse_before_body(self):
        class API:
            def reserve(self):raise AssertionError('unadmitted request opened')
        with self.assertRaises(ValueError):source_inputs.read(API(),'https://example.invalid/source')

    def test_inventory_selects_same_owned_boundaries(self):
        self.assertTrue(selected('.github/workflows/owned.yml'));self.assertTrue(selected('scripts/execution/inputs.py'))
        self.assertFalse(selected('infra/github/repository-rulesets/.terraform/state'))
        self.assertFalse(selected('artifacts/candidate.json'))
        with self.assertRaises(ValueError):selected('scripts/../other.py')
