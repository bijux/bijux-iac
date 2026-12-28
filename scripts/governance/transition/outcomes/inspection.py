"""Inspect an uncertain durable operation without clearing custody or renewing consent."""
from __future__ import annotations

import copy
import hashlib
import os
from pathlib import Path
import re

from scripts.governance.transition import recovery_custody,requests
from scripts.governance.transition.custody import IntentStore,encoded
from scripts.governance.transition.decisions import DecisionLedger
from scripts.governance.transition.execution import CURRENT_CUSTODY,repository_lock
from scripts.governance.transition.github.admission import require
from scripts.governance.transition.journal import RequestStore,private_read
from scripts.inventory.repositories import ROOT
from scripts.io.json import strict_json


def pending(journal):
    """Keep the verified completed prefix distinct from its final uncertain effect."""
    rows=journal.observations();completed=[];current=None;unknown=False
    for index,row in enumerate(rows):
        record=row['record'];state=record.get('state');key=row['operation_sha256']
        if state=='intent':
            require(current is None and not unknown and set(record)=={'state','descriptor'},
                    'Uncertain history has overlapping operation intents')
            current=record['descriptor'];journal.descriptor(current);journal.require_intent(current)
            require(key==current['sha256'],'Uncertain operation identity differs')
        elif state=='observed':
            require(current is not None and not unknown
                    and set(record)=={'state','sha256','after'} and isinstance(record['after'],dict)
                    and key==record['sha256']==current['sha256'],
                    'Observed prefix lacks its exact preceding intent')
            completed.append({'descriptor':copy.deepcopy(current),'after':copy.deepcopy(record['after'])})
            current=None
        else:
            require(state=='unknown' and current is not None and not unknown
                    and set(record)=={'state','sha256','retry_allowed'}
                    and record['retry_allowed'] is False
                    and key==record['sha256']==current['sha256'] and index==len(rows)-1,
                    'Unknown outcome must retain its unique terminal intent')
            unknown=True
    require(current is not None,'No uncertain operation is retained')
    return rows,completed,current


def inspect(operator_root,request_sha256,repository,*,operator):
    """Return historical facts only; neither outcome adoption nor hold removal is allowed."""
    require(isinstance(request_sha256,str) and re.fullmatch('[a-f0-9]{64}',request_sha256),
            'Exact uncertain request digest required')
    root=Path(operator_root).absolute()
    require(root.resolve()==root and not root.is_relative_to(ROOT.resolve()),
            'Uncertain operator custody must remain outside candidate checkout')
    with IntentStore(root),IntentStore(root/'intents') as store,DecisionLedger(root/'decisions') as ledger:
        with repository_lock(store,repository) as key:
            return capture(store,ledger,request_sha256,repository,operator=operator,key=key)


def capture(store,ledger,request_sha256,repository,*,operator,key):
    """Keep inspection inside the caller's continuously held repository lock."""
    context=CURRENT_CUSTODY.get();directory=os.fstat(store.directory)
    require(isinstance(context,dict) and context.get('repository')==repository
            and context.get('directory')==(directory.st_dev,directory.st_ino)
            and key==hashlib.sha256(repository.encode()).hexdigest(),
            'Actual process-held repository custody is required')
    marker=private_read(store,key+'.unresolved.json')
    value=facts(store,ledger,request_sha256,repository,operator=operator,marker=marker)
    require(private_read(store,key+'.unresolved.json')==marker
            and RequestStore(store,value['request'],now=value['request']['issued_at']).observations()==value['observations'],
            'Uncertain custody changed during inspection')
    return value


def facts(store,ledger,request_sha256,repository,*,operator,marker):
    """Authenticate historical facts; the caller separately proves any current hold."""
    marked=strict_json(marker)
    require(isinstance(marked,dict)
            and set(marked)=={'state','descriptor','request_sha256'}
            and marked['state']=='unresolved' and marked['request_sha256']==request_sha256
            and encoded(marked)==marker,'Unresolved repository marker differs')
    old,prior=recovery_custody.admitted_request(store,ledger,request_sha256,repository,operator=operator)
    journal=RequestStore(store,old,now=old['issued_at'])
    rows,completed,operation=pending(journal)
    require(marked['descriptor']==operation,'Unresolved marker belongs to another operation')
    intent=private_read(store,journal.descriptor(operation)['sha256']+'.intent.json')
    require(journal.observations()==rows,'Uncertain custody changed during inspection')
    journal.require_intent(operation)
    value={'schema':1,'kind':'unresolved-operation-custody','repository':repository,
           'request':old,'prior_decision':prior,'operation':operation,
           'completed_prefix':completed,'observations':rows,
           'marker_sha256':hashlib.sha256(marker).hexdigest(),
           'intent_sha256':hashlib.sha256(intent).hexdigest(),
           'status':'unresolved','retry_allowed':False,'application_ready':False,
           'claim':'historical custody only; no observed effect or renewed consent'}
    return {**value,'sha256':requests.digest(value)}


def bind_read_custody(store,value):
    """Permit historical reads under the positively held original native-create claim."""
    checked=copy.deepcopy(value);digest=checked.pop('sha256',None)
    require(digest==requests.digest(checked)
            and value['operation']['operation'] in {'install-native-policy','install-rehearsal-native'},
            'Only exact inspected native creation custody may be bound')
    repository=value['repository'];context=CURRENT_CUSTODY.get();directory=os.fstat(store.directory)
    require(isinstance(context,dict) and context.get('repository')==repository
            and context.get('directory')==(directory.st_dev,directory.st_ino)
            and context.get('claim') is None,'Exclusive unbound process custody is required')
    journal=RequestStore(store,value['request'],now=value['request']['issued_at'])
    journal.require_intent(value['operation'])
    marker=private_read(store,hashlib.sha256(repository.encode()).hexdigest()+'.unresolved.json')
    require(hashlib.sha256(marker).hexdigest()==value['marker_sha256']
            and strict_json(marker)=={'state':'unresolved','descriptor':value['operation'],
                                     'request_sha256':value['request']['sha256']},
            'The original unresolved native-create marker changed')
    CURRENT_CUSTODY.set({**context,'claim':{'store':journal,'operation':value['operation'],
        'request_sha256':value['request']['sha256'],'marker':marker}})
