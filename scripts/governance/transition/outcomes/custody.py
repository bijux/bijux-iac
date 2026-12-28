"""Retain authentic later observations separately from the original unknown journal."""
from __future__ import annotations

import copy
import hashlib
import os
import re

from scripts.governance.transition import requests
from scripts.governance.transition.custody import encoded
from scripts.governance.transition.github.admission import require
from scripts.governance.transition.github import native_creation
from scripts.governance.transition.journal import private_read
from scripts.io.json import strict_json

OPERATION='reconcile-native-policy-effect'
MAX_RECORD=16*1024*1024
BEFORE={'uncertain_request_sha256','uncertain_custody_sha256','previous_reconciliation',
        'outcome_files','observations'}
FIELDS={'schema','kind','repository','original_request_sha256','request','decision',
        'inspection','original_marker','observations','effect','recorded_at','previous_reconciliation'}


def manifest(store,repository):
    names=os.listdir(store.directory)
    require(len(names)<=1000,'Outcome custody exceeds its file population bound')
    values={};total=0
    for name in sorted(names):
        require(re.fullmatch(r'[a-f0-9]{64}\.(?:intent|observation)\.json',name),
                'Unrecognized outcome custody member requires external accounting')
        body=private_read(store,name,maximum=MAX_RECORD);total+=len(body)
        require(total<=64*1024*1024,'Outcome custody exceeds its retained byte bound')
        value=strict_json(body,max_bytes=MAX_RECORD)
        require(encoded(value)==body,'Outcome custody is not canonical')
        if name.endswith('.observation.json'):
            require(hashlib.sha256(body).hexdigest()==name[:64],'Outcome record bytes changed')
        else:
            require(isinstance(value,dict) and set(value)=={'state','descriptor'}
                    and value['state']=='claimed' and isinstance(value['descriptor'],dict),
                    'Outcome claim provenance is unavailable')
            claimed=value['descriptor']
            require(type(claimed.get('issued_at')) is int,'Actual reconciliation claim chronology required')
            requests.validate(claimed,now=claimed['issued_at'])
            reviewed(claimed)
            require(claimed['sha256']==name[:64] and claimed['repository']['name']==repository,
                    'Outcome claim belongs to another operation')
        values[name]=hashlib.sha256(body).hexdigest()
    return values


def reviewed(request):
    require(request['allowed_operations']==[OPERATION] and isinstance(request['before'],dict)
            and set(request['before'])==BEFORE,'Exact independent reconciliation request required')
    value=request['before']
    for key in ('uncertain_request_sha256','uncertain_custody_sha256'):
        require(isinstance(value[key],str) and re.fullmatch('[a-f0-9]{64}',value[key]),
                'Exact original uncertainty identity required')
    require(value['previous_reconciliation'] is None or
            (isinstance(value['previous_reconciliation'],str)
             and re.fullmatch('[a-f0-9]{64}',value['previous_reconciliation'])),
            'Exact preceding reconciliation identity required')
    require(isinstance(value['outcome_files'],dict) and len(value['outcome_files'])<=1000
            and all(isinstance(name,str) and re.fullmatch(r'[a-f0-9]{64}\.(?:intent|observation)\.json',name)
                    and isinstance(digest,str) and re.fullmatch('[a-f0-9]{64}',digest)
                    for name,digest in value['outcome_files'].items()),
            'Complete reviewed outcome-file census required')
    rows=value['observations']
    require(isinstance(rows,list) and len(rows)==2 and all(isinstance(row,dict) for row in rows)
            and encoded(rows[0])==encoded(rows[1]),
            'Two complete equal independently observed provider frames are required')
    return value


def records(store,ledger,inspection,*,operator):
    repository=inspection['repository'];files=manifest(store,repository);found={}
    for name in files:
        if name.endswith('.intent.json'):
            claim=strict_json(private_read(store,name,maximum=MAX_RECORD),max_bytes=MAX_RECORD)['descriptor']
            decision=strict_json(private_read(ledger.store,claim['sha256']+'.decision.json',maximum=64*1024))
            require(isinstance(decision,dict) and type(decision.get('recorded_at')) is int,
                    'Claimed reconciliation lacks actual user chronology')
            ledger.verify(claim,operator=operator,now=decision['recorded_at'])
            continue
        record=strict_json(private_read(store,name,maximum=MAX_RECORD),max_bytes=MAX_RECORD)
        require(isinstance(record,dict) and set(record)==FIELDS
                and type(record['schema']) is int and record['schema']==1
                and record['kind']=='observed-native-effect'
                and record['repository']==repository and isinstance(record['original_request_sha256'],str)
                and re.fullmatch('[a-f0-9]{64}',record['original_request_sha256']),
                'Exact source-owned outcome provenance required')
        require(type(record['recorded_at']) is int,'Actual reconciliation chronology required')
        request=requests.validate(record['request'],now=record['recorded_at']);before=reviewed(request)
        require(request['repository']['name']==repository
                and before['uncertain_request_sha256']==record['original_request_sha256']
                and record['previous_reconciliation']==before['previous_reconciliation']
                and record['observations']==before['observations'],
                'Reconciliation changed its independently reviewed uncertainty or observations')
        require(ledger.verify(request,operator=operator,now=record['recorded_at'])==record['decision'],
                'Reconciliation lacks its genuine new external user decision')
        claim=private_read(store,request['sha256']+'.intent.json')
        require(claim==encoded({'state':'claimed','descriptor':request}),
                'Reconciliation lost its surviving exclusive request claim')
        require(all(files.get(member)==digest for member,digest in before['outcome_files'].items()),
                'Reviewed preceding outcome custody is missing or changed')
        if record['original_request_sha256']!=inspection['request']['sha256']:continue
        require(before['uncertain_custody_sha256']==inspection['sha256'] and record['inspection']==inspection
                and hashlib.sha256(encoded(record['original_marker'])).hexdigest()==inspection['marker_sha256']
                and record['original_marker']=={'state':'unresolved','descriptor':inspection['operation'],
                                                'request_sha256':inspection['request']['sha256']},
                'Original inspected uncertainty differs from the later authentic record')
        effect=native_creation.effect(inspection,record['observations'][0],sources=request['sources'])
        require(record['effect']==effect,'Observed current native effect changed')
        found[name[:64]]=copy.deepcopy(record)
    if not found:return files,[],None
    children={};roots=[]
    for digest,record in found.items():
        parent=record['previous_reconciliation']
        if parent is None:roots.append(digest)
        else:
            require(parent in found,'Preceding reconciliation evidence is missing')
            previous=found[parent]
            require(record['request']['issued_at']>=previous['recorded_at']
                    and record['recorded_at']>=previous['recorded_at']
                    and record['request']['before']['outcome_files'].get(parent+'.observation.json')==parent,
                    'Reconciliation chronology or preceding file census differs')
        require(parent not in children,'Reconciliation history has conflicting successors')
        children[parent]=digest
    require(len(roots)==1,'Reconciliation history has ambiguous roots')
    ordered=[];selected=roots[0];visited=set()
    while selected is not None:
        require(selected not in visited,'Reconciliation history contains a loop')
        visited.add(selected);ordered.append({'sha256':selected,'record':found[selected]})
        selected=children.get(selected)
    require(len(visited)==len(found),'Reconciliation history omits a retained member')
    return files,ordered,ordered[-1]['sha256']


def retain(store,value):
    require(isinstance(value,dict) and set(value)==FIELDS and len(encoded(value))<=MAX_RECORD,
            'Complete bounded later observation record required')
    digest=hashlib.sha256(encoded(value)).hexdigest()
    store.retain(value)
    require(private_read(store,digest+'.observation.json',maximum=MAX_RECORD)==encoded(value),
            'Durable later observation did not survive exact readback')
    return digest
