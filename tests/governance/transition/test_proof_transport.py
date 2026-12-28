"""Bounded proof observations do not admit writers, policies or candidate code."""
import copy
import hashlib
import importlib
import json
from pathlib import Path
import re
import subprocess
import unittest
from unittest.mock import patch

from scripts.governance.transition.github import proof_transport as transport
from scripts.governance.transition.providers import InvocationBudget
from scripts.inventory.repositories import ROOT
from scripts.standards.ci import load_ci

REPOSITORY='bijux/bijux-iac'
REVISION='a'*40


class ProofTransportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _,attestation,_,_,native=load_ci(ROOT)
        cls.native=native.NativeAPI
        cls.closure=importlib.import_module(attestation.__package__+'.closure')

    def setUp(self):
        self.files={(REPOSITORY,REVISION,'.github/workflows/root.yml'):b'{"jobs":{"test":{"steps":[{"run":"true"}]}}}'}
        self.transform=lambda row:row
        self.truncated=False
        self.error=False
        self.invocations=[]
        self.budget=InvocationBudget(execute=self.execute,clock=lambda:0.0)
        owner=self
        class Broker:
            write_enabled=False
            environment={}
            pins={'github':{'path':'/represented/gh'}}
            execute=owner.budget
            def check_origin(self,provider):owner.assertEqual(provider,'github')
            def check_environment(self):pass
            def check_binary(self,provider):owner.assertEqual(provider,'github')
        self.broker=Broker()
        self.reader=transport.Reader(REPOSITORY,broker=self.broker,native_class=self.native,
                                     closure=self.closure,actions=['actions/checkout'])

    def identity(self,repository):
        return {'databaseId':transport.FOUNDATIONS.get(repository,123),'nameWithOwner':repository,'isPrivate':False,
                'owner':{'databaseId':transport.OWNER if repository.startswith('bijux/') else 44036562,
                         'login':repository.split('/')[0]}}

    def execute(self,argv,**keywords):
        self.invocations.append((argv,keywords))
        if 'graphql' in argv:
            query=json.loads(keywords['input'])['query']
            self.assertTrue(query.startswith('query {'));self.assertNotIn('mutation',query)
            expressions=re.findall(r'blob:object\(expression:"([^"]+)"\)',query)
            repositories=re.findall(r'repository\(owner:"([^"]+)",name:"([^"]+)"\)',query)
            rows={}
            for index,((owner,name),expression) in enumerate(zip(repositories,expressions)):
                revision,path=expression.split(':',1);repository=owner+'/'+name
                body=self.files[(repository,revision,path)]
                oid=hashlib.sha1(b'blob '+str(len(body)).encode()+b'\0'+body).hexdigest()
                row={**self.identity(repository),'commit':{'__typename':'Commit','oid':revision},
                    'blob':{'oid':oid,'byteSize':len(body),'isBinary':False,'isTruncated':self.truncated,'text':body.decode()},
                    'parent':{'entries':[{'name':Path(path).name,'mode':33188,'type':'blob','oid':oid}]}}
                rows['r'+str(index)]=self.transform(row)
            value={'errors':['represented unavailable']} if self.error else {'data':rows}
            body=json.dumps(value).encode()
        else:
            route=next(value for value in argv if value.startswith('repos/'))
            _,owner,name,*tail=route.split('/');repository=owner+'/'+name
            if tail[:2]==['git','blobs']:
                oid=tail[2];body=next(body for body in self.files.values()
                    if hashlib.sha1(b'blob '+str(len(body)).encode()+b'\0'+body).hexdigest()==oid)
            elif tail and tail[0]=='actions':
                body=json.dumps({'total_count':1,'jobs':[{'id':9}]}).encode()
            else:
                value=self.identity(repository);value['id']=value.pop('databaseId');value['full_name']=value.pop('nameWithOwner');value['owner']['id']=value['owner'].pop('databaseId')
                body=json.dumps(value).encode()
        return subprocess.CompletedProcess(argv,0,body,b'')

    def test_exact_sources_cache_only_after_physical_commit_blob_and_tree_validation(self):
        source=transport.Sources(self.reader)
        expected=self.files[(REPOSITORY,REVISION,'.github/workflows/root.yml')]
        self.assertEqual(source(REPOSITORY,REVISION,'.github/workflows/root.yml'),expected)
        calls=self.budget.calls
        self.assertEqual(source(REPOSITORY,REVISION,'.github/workflows/root.yml'),expected)
        self.assertEqual(self.budget.calls,calls)
        self.assertEqual(self.reader.observation()['read_query_posts'],2)
        self.assertFalse(self.reader.observation()['remote_writes'])
        self.assertTrue(all(argv[argv.index('--hostname')+1]=='github.com' for argv,_ in self.invocations))
        self.assertEqual(self.reader.pages('/actions/runs/77/jobs','jobs')['jobs'],[{'id':9}])
        self.reader.reserve_expansion(100)
        self.assertGreater(self.reader.observation()['bytes'],100)

    def test_aliases_malformed_counts_wrong_owner_and_changed_bytes_refuse(self):
        for mutate in [lambda row:row['parent']['entries'][0].update(mode=40960),
                       lambda row:row['parent']['entries'].append(copy.deepcopy(row['parent']['entries'][0])),
                       lambda row:row['commit'].update(oid='b'*40),
                       lambda row:row['blob'].update(byteSize=True),
                       lambda row:row['blob'].update(oid='f'*40),
                       lambda row:row['blob'].update(oid=None),
                       lambda row:row['blob'].update(text='different bytes'),
                       lambda row:row['owner'].update(databaseId=1),
                       lambda row:row.update(isPrivate=True),
                       lambda row:row.update(databaseId=1)]:
            def modified(row):mutate(row);return row
            self.transform=modified
            with self.subTest(mutate=mutate),self.assertRaises(ValueError):
                transport.Sources(self.reader)(REPOSITORY,REVISION,'.github/workflows/root.yml')

    def test_truncated_graph_uses_verified_raw_git_blob(self):
        self.truncated=True
        source=transport.Sources(self.reader)
        expected=self.files[(REPOSITORY,REVISION,'.github/workflows/root.yml')]
        self.assertEqual(source(REPOSITORY,REVISION,'.github/workflows/root.yml'),expected)
        self.assertTrue(any('/git/blobs/' in value for argv,_ in self.invocations for value in argv))
        with self.assertRaisesRegex(ValueError,'Truncated'):
            transport.Sources(self.reader).many([(REPOSITORY,REVISION,'.github/workflows/root.yml')])

    def test_qualification_forks_dynamic_paths_arbitrary_queries_and_writers_refuse(self):
        for repository in ['bijux/bijux-iac-qualification','someone/bijux-iac','actions/unreviewed']:
            with self.subTest(repository=repository),self.assertRaises(ValueError):self.reader.metadata(repository)
        for path in ['//evil.example','/../contents','/actions/runs?page=1&page=2','/actions/runs?page=11','/actions/runs?token=secret','/%2e%2e']:
            with self.subTest(path=path),self.assertRaises(ValueError):self.reader.request(path)
        with self.assertRaises(ValueError):self.reader.graphql('query {viewer{login}}',text=True)
        self.broker.write_enabled=True
        with self.assertRaises(ValueError):self.reader.metadata(REPOSITORY)

    def test_shared_budget_graph_errors_and_expansion_limits_remain_authoritative(self):
        self.error=True
        with self.assertRaises(ValueError):transport.Sources(self.reader)(REPOSITORY,REVISION,'.github/workflows/root.yml')
        self.error=False;self.budget.maximum_calls=self.budget.calls
        with self.assertRaises(ValueError):self.reader.metadata(REPOSITORY)
        with self.assertRaises(ValueError):self.reader.reserve_expansion(64*1024*1024+1)

    def test_command_timeout_uses_the_remaining_shared_deadline(self):
        self.budget.clock=lambda:self.budget.started+299.8
        self.reader.metadata(REPOSITORY)
        self.assertGreater(self.invocations[-1][1]['timeout'],0)
        self.assertLessEqual(self.invocations[-1][1]['timeout'],.201)
        calls=len(self.invocations)
        self.budget.clock=lambda:self.budget.started+300
        with self.assertRaises(ValueError):self.reader.metadata(REPOSITORY)
        self.assertEqual(len(self.invocations),calls)

    def test_oversized_responses_and_native_request_exhaustion_refuse(self):
        with self.assertRaises(ValueError):self.reader.request('/actions/runs/77/jobs',maximum=1)
        calls=len(self.invocations)
        self.reader.native.requests=self.reader.native.request_limit
        with self.assertRaises(ValueError):self.reader.metadata(REPOSITORY)
        self.assertEqual(len(self.invocations),calls)

    def test_mutable_or_unreviewed_reusable_sources_refuse_a_closed_graph(self):
        root={'kind':'root','repository':REPOSITORY,'revision':REVISION,'path':'.github/workflows/root.yml'}
        for uses in ['actions/checkout@main','unreviewed/action@'+'c'*40]:
            self.files[(REPOSITORY,REVISION,root['path'])]=json.dumps({'jobs':{'test':{'steps':[{'uses':uses}]}}}).encode()
            with self.subTest(uses=uses),self.assertRaises(ValueError):
                transport.build_closure(transport.Sources(self.reader),json.loads,root,root)

    def test_closed_reusable_action_and_implementation_graph_does_not_mutate_review_inputs(self):
        callee=('bijux/bijux-std','b'*40,'.github/workflows/reusable.yml')
        action=('actions/checkout','c'*40,'action.yml')
        self.files[(REPOSITORY,REVISION,'.github/workflows/root.yml')]=json.dumps({'jobs':{'test':{'uses':callee[0]+'/'+callee[2]+'@'+callee[1]}}}).encode()
        self.files[callee]=json.dumps({'jobs':{'test':{'steps':[{'uses':action[0]+'@'+action[1]}]}}}).encode()
        self.files[action]=b'{"runs":{"using":"node24","main":"dist/index.js"}}'
        self.files[(action[0],action[1],'dist/index.js')]=b'console.log("represented action implementation");'
        root={'kind':'root','repository':REPOSITORY,'revision':REVISION,'path':'.github/workflows/root.yml'}
        signer={'kind':'workflow','repository':callee[0],'revision':callee[1],'path':callee[2]}
        before=copy.deepcopy((root,signer))
        graph=transport.build_closure(transport.Sources(self.reader),json.loads,root,signer)
        self.assertEqual((root,signer),before)
        self.assertEqual(len(graph['nodes']),3);self.assertEqual(len(graph['edges']),2)
        implementation=next(row for row in graph['nodes'] if row['kind']=='action')['implementation']
        self.assertEqual(implementation,{'dist/index.js':hashlib.sha256(self.files[(action[0],action[1],'dist/index.js')]).hexdigest()})
