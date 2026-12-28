"""Bind durable operation intents and ordered observations to one reviewed request."""
from __future__ import annotations
import copy
import hashlib
import os
import re
import stat

from scripts.governance.transition.custody import encoded
from scripts.governance.transition.github.admission import canonical, require
from scripts.governance.transition.requests import digest, validate
from scripts.io.json import strict_json


def private_read(store,name,*,maximum=2*1024*1024):
    require(re.fullmatch(r'[a-f0-9]{64}\.(?:intent|request|decision|observation|unresolved)\.json',name),
            'Ordinary private custody member required')
    descriptor=os.open(name,os.O_RDONLY|os.O_NOFOLLOW,dir_fd=store.directory)
    with os.fdopen(descriptor,'rb') as stream:
        meta=os.fstat(stream.fileno())
        require(stat.S_ISREG(meta.st_mode) and meta.st_uid==os.getuid()
                and meta.st_mode&0o777==0o600 and meta.st_nlink==1 and meta.st_size<=maximum,
                'Private ordinary operator custody required')
        body=stream.read(maximum+1);after=os.fstat(stream.fileno())
        require(len(body)<=maximum and (meta.st_size,meta.st_mtime_ns,meta.st_ctime_ns)==
                (after.st_size,after.st_mtime_ns,after.st_ctime_ns),
                'Operator custody changed during read')
    return body


class RequestStore:
    """Used only while execution holds the repository's exclusive store lock."""
    def __init__(self,store,request,*,now):
        self.store=store
        self.request=validate(request,now=now)

    @property
    def directory(self):return self.store.directory

    def descriptor(self,operation):
        require(isinstance(operation,dict),'Complete operation descriptor required')
        value=copy.deepcopy(operation);claimed=value.pop('sha256',None)
        require(isinstance(claimed,str) and claimed==digest(value),
                'Operation descriptor digest changed')
        require(operation.get('repository')==self.request['repository']['name'],
                'Operation belongs to another reviewed repository')
        body={'schema':1,'request_sha256':self.request['sha256'],'operation':copy.deepcopy(operation)}
        return {**body,'sha256':digest(body)}

    def claim(self,operation):return self.store.claim(self.descriptor(operation))

    def require_intent(self,operation):
        bound=self.descriptor(operation)
        require(private_read(self.store,bound['sha256']+'.intent.json')==
                encoded({'state':'claimed','descriptor':bound}),
                'Request-bound durable intent is missing or changed')

    def retain_admission(self,decision):
        require(isinstance(decision,dict) and decision.get('request_sha256')==self.request['sha256']
                and isinstance(decision.get('decision_sha256'),str)
                and re.fullmatch('[a-f0-9]{64}',decision['decision_sha256']),
                'Authentic external decision receipt required')
        name=self.request['sha256']+'.request.json'
        body=encoded({'schema':1,'kind':'admitted-review-request',
                      'request':self.request,'decision':copy.deepcopy(decision)})
        try:
            descriptor=os.open(name,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,
                               0o600,dir_fd=self.directory)
        except FileExistsError:
            require(private_read(self.store,name)==body,
                    'Prior retained request or decision changed; a new request is required')
            return
        with os.fdopen(descriptor,'wb') as stream:
            stream.write(body);stream.flush();os.fsync(stream.fileno())
        os.fsync(self.directory)

    def observations(self):
        names=os.listdir(self.directory)
        require(len(names)<=10000,'Operator custody exceeds its review bound')
        rows=[];size=0
        for name in sorted(names):
            if not re.fullmatch('[a-f0-9]{64}\\.observation\\.json',name):continue
            descriptor=os.open(name,os.O_RDONLY|os.O_NOFOLLOW,dir_fd=self.directory)
            with os.fdopen(descriptor,'rb') as stream:
                meta=os.fstat(stream.fileno())
                require(stat.S_ISREG(meta.st_mode) and meta.st_uid==os.getuid()
                        and meta.st_mode&0o777==0o600 and meta.st_nlink==1
                        and meta.st_size<=1024*1024,'Private ordinary observation required')
                body=stream.read(1024*1024+1)
                after=os.fstat(stream.fileno())
                require((meta.st_size,meta.st_mtime_ns,meta.st_ctime_ns)==
                        (after.st_size,after.st_mtime_ns,after.st_ctime_ns),
                        'Retained observation changed during read')
            size+=len(body)
            require(size<=64*1024*1024 and hashlib.sha256(body).hexdigest()==name[:64],
                    'Retained observation bytes or population bound differs')
            value=strict_json(body)
            require(isinstance(value,dict) and encoded(value)==body,'Noncanonical retained observation')
            if value.get('request_sha256')!=self.request['sha256']:continue
            require(set(value)=={'schema','request_sha256','sequence','operation_sha256','record'}
                    and type(value['schema']) is int and value['schema']==1
                    and type(value['sequence']) is int and value['sequence']>0
                    and isinstance(value['operation_sha256'],str)
                    and re.fullmatch('[a-f0-9]{64}',value['operation_sha256'])
                    and isinstance(value['record'],dict),
                    'Request observation provenance is incomplete')
            rows.append(value)
        rows.sort(key=lambda row:row['sequence'])
        require([row['sequence'] for row in rows]==list(range(1,len(rows)+1)),
                'Request observation sequence is duplicated or incomplete')
        return rows

    def retain(self,record):
        require(isinstance(record,dict) and record.get('state') in {'intent','observed','unknown'},
                'Unknown operation observation state')
        rows=self.observations()
        if record['state']=='intent':
            require(set(record)=={'state','descriptor'},'Exact intent observation required')
            operation=record.get('descriptor')
            self.descriptor(operation)
            operation_digest=operation['sha256']
            require(not any(row['operation_sha256']==operation_digest for row in rows),
                    'This request already records the operation')
            # An observation cannot replace the exclusively retained intent.
            self.require_intent(operation)
        else:
            require((record['state']=='observed' and set(record)=={'state','sha256','after'}
                     and isinstance(record['after'],dict))
                    or (record['state']=='unknown' and set(record)=={'state','sha256','retry_allowed'}
                        and record['retry_allowed'] is False),
                    'Exact outcome disposition required')
            operation_digest=record.get('sha256')
            prior=[row for row in rows if row['operation_sha256']==operation_digest]
            require(len(prior)==1 and prior[0]['record']['state']=='intent',
                    'Operation outcome lacks its unique preceding intent')
        self.store.retain({'schema':1,'request_sha256':self.request['sha256'],
                          'sequence':len(rows)+1,'operation_sha256':operation_digest,
                          'record':copy.deepcopy(record)})

    def completed(self):
        rows=self.observations();intents={};completed=[]
        for row in rows:
            record=row['record'];key=row['operation_sha256']
            if record['state']=='intent':
                operation=record.get('descriptor');self.descriptor(operation)
                self.require_intent(operation)
                require(key==operation['sha256'] and key not in intents,
                        'Repeated or inconsistent operation intent')
                intents[key]=operation
            else:
                require(key in intents,'Operation outcome lacks its retained intent')
                require(record['state']=='observed','Uncertain operation requires external reconciliation')
                completed.append({'descriptor':copy.deepcopy(intents.pop(key)),
                                  'after':copy.deepcopy(record.get('after'))})
        require(not intents,'Incomplete operation intent requires external reconciliation')
        return completed
