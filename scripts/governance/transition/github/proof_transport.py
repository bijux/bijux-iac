"""Read exact public production proof sources through the existing pinned CLI.

This transport observes bytes and native relationships. Its closure hashes are
observations to compare against independently admitted policy, never new trust.
"""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import PurePosixPath
import re
import subprocess
import time
import urllib.parse

from scripts.governance.transition.providers import InvocationBudget,require
from scripts.io.json import strict_json

FOUNDATIONS={'bijux/bijux-std':1212849789,'bijux/bijux-iac':1223469411}
OWNER=222414480


class Reader:
    """Delegate maintained NativeAPI methods to bounded, fixed-origin CLI reads."""
    def __init__(self,repository,*,broker,native_class,closure,actions=()):
        require(repository in FOUNDATIONS and broker.write_enabled is False
                and isinstance(broker.execute,InvocationBudget),
                'Read-only fixed production foundation and shared finite budget required')
        require(isinstance(actions,(list,tuple,set,frozenset)) and len(actions)<=128
                and all(isinstance(name,str) and re.fullmatch(r'actions/[A-Za-z0-9_.-]+',name)
                        for name in actions) and len(set(actions))==len(actions),
                'Exact distinct reviewed official action names required')
        self.repository,self.broker,self.closure=repository,broker,closure
        self.actions=frozenset(actions);self.read_query_posts=0
        # This is the explicit combined-production-family bound. The shared
        # operator budget remains authoritative across every nested observer.
        self.native=native_class(repository,'cli-brokered-read-only',requests=160,
                                 seconds=300,bytes_limit=64*1024*1024)
        self.native.request=self.request
        self._sources=None
        broker.check_origin('github')
        self.repository_identity(repository,self.metadata(repository))

    def __getattr__(self,name):
        return getattr(self.native,name)

    def namespace(self,repository):
        require(repository in FOUNDATIONS or repository in self.actions,
                'Public source repository is outside the admitted foundation/action namespace')

    def source_identity(self,repository,revision,path):
        self.namespace(repository)
        return self.closure.identity(repository,revision,path)

    def repository_identity(self,repository,value):
        self.namespace(repository)
        require(isinstance(value,dict),'Repository identity is unavailable')
        owner=value.get('owner');number=value.get('databaseId',value.get('id'))
        name=value.get('nameWithOwner',value.get('full_name'))
        require(isinstance(owner,dict) and name==repository
                and value.get('isPrivate',value.get('private')) is False,
                'Public source repository name or visibility differs')
        if repository in FOUNDATIONS:
            require(type(number) is int and number==FOUNDATIONS[repository]
                    and owner.get('login')=='bijux'
                    and type(owner.get('databaseId',owner.get('id'))) is int
                    and owner.get('databaseId',owner.get('id'))==OWNER,
                    'Production foundation numeric identity differs')
        else:
            require(type(number) is int and number>0 and owner.get('login')=='actions',
                    'Official action repository identity differs')

    def command(self,arguments,*,payload=None,maximum=16*1024*1024,reservations=1):
        require(type(maximum) is int and 0<maximum<=32*1024*1024
                and type(reservations) is int and reservations in {1,2},'Finite public response required')
        for _ in range(reservations):self.native.reserve()
        require(self.broker.write_enabled is False,'Proof transport cannot acquire a provider writer')
        self.broker.check_environment();self.broker.check_binary('github')
        budget=self.broker.execute
        seconds=min(30,self.native.seconds-(time.monotonic()-self.native.started),
                    budget.seconds-(budget.clock()-budget.started))
        require(seconds>0,'Shared public proof transport deadline exhausted')
        try:
            result=self.broker.execute([self.broker.pins['github']['path'],'api','--hostname','github.com',
                *arguments],input=payload,env=self.broker.environment,capture_output=True,
                timeout=seconds,check=False)
        except (OSError,subprocess.TimeoutExpired):
            raise ValueError('Public proof transport is unavailable') from None
        require(result.returncode==0,'Complete public proof response is unavailable')
        body=result.stdout
        require(isinstance(body,bytes),'Physical public response bytes required')
        self.native.bytes+=len(body)
        require(len(body)<=maximum and self.native.bytes<=self.native.bytes_limit
                and time.monotonic()-self.native.started<self.native.seconds,
                'Public proof response exceeds the combined-family byte/time bound')
        return body

    def route(self,repository,suffix):
        self.namespace(repository)
        require(isinstance(suffix,str) and len(suffix)<=2048
                and (not suffix or suffix.startswith('/'))
                and not any(value in suffix for value in ('\\','%','\r','\n','#')),
                'Public proof route must stay under its fixed repository')
        parsed=urllib.parse.urlsplit(suffix)
        require(not parsed.scheme and not parsed.netloc
                and all(part not in {'.','..'} for part in parsed.path.split('/')),
                'Public proof route cannot leave its fixed origin')
        pairs=urllib.parse.parse_qsl(parsed.query,strict_parsing=True)
        require(len(pairs)==len(dict(pairs)) and all(
            (key=='per_page' and value.isdecimal() and 1<=int(value)<=100)
            or (key=='page' and value.isdecimal() and 1<=int(value)<=10)
            or (key=='filter' and value=='all') for key,value in pairs),
            'Public proof collection query is outside its finite boundary')
        return 'repos/'+repository+suffix

    def rest(self,repository,suffix=''):
        return strict_json(self.command(['--method','GET',self.route(repository,suffix)]),
                           max_bytes=16*1024*1024)

    def metadata(self,repository):
        value=self.rest(repository)
        self.repository_identity(repository,value)
        return value

    def raw_blob(self,repository,oid):
        require(isinstance(oid,str) and re.fullmatch('[a-f0-9]{40}',oid),'Exact public Git blob required')
        return self.command(['--method','GET',self.route(repository,'/git/blobs/'+oid),
            '--header','Accept: application/vnd.github.raw+json','--allow-escape-sequences'])

    def request(self,suffix,*,maximum=8*1024*1024,binary=False,redirect=False):
        body=self.command(['--method','GET',self.route(self.repository,suffix)],
                          maximum=maximum,reservations=2 if redirect else 1)
        self.native.paths.append(suffix.split('?')[0])
        return body if binary else strict_json(body,max_bytes=maximum)

    def graphql(self,items,*,text):
        # Accept source identities, never arbitrary GraphQL supplied by a caller.
        require(isinstance(items,list) and 0<len(items)<=128 and type(text) is bool,
                'A finite exact source population is required')
        fields=[]
        for index,(repository,revision,path) in enumerate(items):
            self.source_identity(repository,revision,path)
            owner,name=repository.split('/');parent=PurePosixPath(path).parent.as_posix()
            expression=revision+(':'+parent if parent!='.' else ':')
            blob_fields='oid byteSize isBinary isTruncated'+(' text' if text else '')
            fields.append('r'+str(index)+':repository(owner:'+json.dumps(owner)+',name:'+json.dumps(name)+'){'+
                'databaseId nameWithOwner isPrivate owner{login ... on User{databaseId} ... on Organization{databaseId}} '+
                'commit:object(expression:'+json.dumps(revision)+'){__typename oid} '+
                'blob:object(expression:'+json.dumps(revision+':'+path)+'){...on Blob{'+blob_fields+'}} '+
                'parent:object(expression:'+json.dumps(expression)+'){...on Tree{entries{name mode oid type}}}}')
        payload=json.dumps({'query':'query {'+' '.join(fields)+'}'}).encode()
        self.read_query_posts+=1
        value=strict_json(self.command(['graphql','--method','POST','--input','-'],payload=payload),
                          max_bytes=16*1024*1024)
        require(isinstance(value,dict) and not value.get('errors') and isinstance(value.get('data'),dict),
                'Complete immutable public source graph is unavailable')
        return value['data']

    def source_bytes(self,repository,revision,path):
        if self._sources is None:self._sources=Sources(self)
        return self._sources(repository,revision,path)

    def observation(self):
        return {**self.native.observation(),'read_query_posts':self.read_query_posts,
                'remote_writes':False,'writer_grants':False,
                'claim':'GET and generated immutable-source GraphQL queries only; non-GET queries are not provider mutations'}


class Sources:
    """Batch exact Git blob and directory-mode reads; identical immutable bytes are cached."""
    def __init__(self,reader):self.reader=reader;self.cache={};self.meta={}
    def query(self,items,*,text):
        data=self.reader.graphql(items,text=text)
        for index,key in enumerate(items):
            row=data.get('r'+str(index));repository,revision,path=key
            self.reader.repository_identity(repository,row)
            require(isinstance(row,dict) and row.get('commit')=={'__typename':'Commit','oid':revision},'Source revision is not an exact commit')
            blob=row.get('blob');parent=row.get('parent');require(isinstance(blob,dict) and isinstance(parent,dict),'Exact source blob/parent is unavailable')
            entries=parent.get('entries');require(isinstance(entries,list),'Source parent is not a physical Git tree')
            require(all(isinstance(entry,dict) and isinstance(entry.get('name'),str) for entry in entries)
                and len({entry['name'] for entry in entries})==len(entries),'Duplicate or malformed physical tree entry')
            matches=[entry for entry in entries if entry.get('name')==PurePosixPath(path).name]
            require(isinstance(blob.get('oid'),str) and re.fullmatch(r'[a-f0-9]{40}',blob['oid'])
                and len(matches)==1 and matches[0].get('mode') in {33188,33261,'100644','100755'}
                and matches[0].get('type')=='blob' and matches[0].get('oid')==blob.get('oid')
                and blob.get('isBinary') is False and type(blob.get('isTruncated')) is bool
                and type(blob.get('byteSize')) is int and 0<blob['byteSize']<=16*1024*1024,'Source alias/type/size is unqualified')
            self.meta[key]={'oid':blob['oid'],'bytes':blob['byteSize'],'mode':matches[0]['mode'],'truncated':blob['isTruncated']}
            if text:
                require(blob.get('isTruncated') is False,'Truncated GraphQL source requires exact Git blob transport')
                require(isinstance(blob.get('text'),str),'Complete source text is unavailable');body=blob['text'].encode()
                require(len(body)==blob['byteSize'] and hashlib.sha1(b'blob '+str(len(body)).encode()+b'\0'+body).hexdigest()==blob['oid'],
                        'Physical source bytes differ from their Git object')
                self.cache[key]=body
    def many(self,items,*,large=False):
        items=list(dict.fromkeys(tuple(value) for value in items if tuple(value) not in self.cache))
        if not items:return
        if not large:self.query(items,text=True);return
        self.query(items,text=False)
        batch=[];size=0
        for key in items:
            meta=self.meta[key]
            if meta['truncated']:
                repository,revision,path=key
                body=self.reader.raw_blob(repository,meta['oid'])
                require(len(body)==meta['bytes'] and hashlib.sha1(b'blob '+str(len(body)).encode()+b'\0'+body).hexdigest()==meta['oid'],
                        'Physical Git blob bytes differ from exact source metadata')
                self.cache[key]=body
                continue
            amount=meta['bytes']
            if batch and size+amount>4*1024*1024:self.query(batch,text=True);batch=[];size=0
            batch.append(key);size+=amount
        if batch:self.query(batch,text=True)
    def __call__(self,repository,revision,path):
        key=(repository,revision,path)
        if key not in self.cache:self.many([key],large=True)
        return self.cache[key]


def key_parts(value):
    repository,tail=value.split('@',1);revision,path=tail.split(':',1);return repository,revision,path


def build_closure(source,parse,root_node,signer_node):
    closure=source.reader.closure
    nodes={};edges=set();queue=[copy.deepcopy(root_node),copy.deepcopy(signer_node)];processed=set()
    while queue:
        wave=[]
        for row in queue:
            key=closure.identity(row['repository'],row['revision'],row['path'])
            require(key not in nodes or nodes[key]['kind']==row['kind'],'Conflicting source node kinds')
            nodes.setdefault(key,row)
            if key not in processed:wave.append(key);processed.add(key)
        queue=[];require(len(nodes)<=128 and len(edges)<=512,'Execution closure exceeds its population bound')
        source.many([key_parts(key) for key in wave])
        implementations=[]
        for key in wave:
            row=nodes[key];body=source(*key_parts(key));row['sha256']=hashlib.sha256(body).hexdigest();document=parse(body)
            require(isinstance(document,dict),'Structural source parser must return an object')
            steps=[]
            if row['kind'] in {'root','workflow'}:
                jobs=document.get('jobs');require(isinstance(jobs,dict) and 0<len(jobs)<=256,'Complete workflow job graph is unavailable')
                for job in jobs.values():
                    require(isinstance(job,dict),'Malformed workflow job')
                    if 'uses' in job:
                        callee=closure.reference(job['uses'],row,workflow=True);edges.add((key,callee));repo,revision,path=key_parts(callee)
                        queue.append(dict(kind='workflow',repository=repo,revision=revision,path=path))
                    else:
                        values=job.get('steps',[])
                        require(isinstance(values,list) and len(values)<=128,'Unbounded workflow steps')
                        steps.extend(values)
            else:
                runs=document.get('runs',{});require(isinstance(runs,dict),'Action runtime is unavailable')
                if runs.get('using')=='composite':
                    values=runs.get('steps',[])
                    require(isinstance(values,list) and len(values)<=128,'Unbounded composite steps')
                    steps.extend(values)
                else:
                    require(runs.get('using') in {'node20','node24'},'Unqualified action runtime')
                    row['implementation']={}
                    require('main' in runs and all(isinstance(runs[name],str) for name in ('main','pre','post') if name in runs),
                            'Node action requires its exact implementation entrypoints')
                    for entrypoint in {runs[name] for name in ('main','pre','post') if name in runs}:
                        path=closure.implementation_path(row['path'],entrypoint)
                        implementations.append((key,entrypoint,(row['repository'],row['revision'],path)))
            for step in steps:
                require(isinstance(step,dict),'Malformed execution step')
                if 'uses' in step:
                    callee=closure.reference(step['uses'],row,workflow=False);edges.add((key,callee));repo,revision,path=key_parts(callee)
                    queue.append(dict(kind='action',repository=repo,revision=revision,path=path))
        source.many([entry[2] for entry in implementations],large=True)
        for key,entrypoint,path in implementations:nodes[key]['implementation'][entrypoint]=hashlib.sha256(source(*path)).hexdigest()
    root_key=closure.identity(root_node['repository'],root_node['revision'],root_node['path'])
    return dict(nodes=list(nodes.values()),edges=[['$root' if a==root_key else a,'$root' if b==root_key else b] for a,b in sorted(edges)])
