"""Read positively retained historical custody without reusing expired consent."""
from __future__ import annotations
import copy
import hashlib
from pathlib import Path
import re

from scripts.governance.transition import requests
from scripts.governance.transition.execution import owns_current_hold
from scripts.governance.transition.custody import IntentStore,encoded
from scripts.governance.transition.decisions import DecisionLedger
from scripts.governance.transition.github.admission import require,image
from scripts.governance.transition.journal import RequestStore,private_read
from scripts.inventory.authority_governance import RULESETS
from scripts.inventory.repositories import ROOT
from scripts.io.json import strict_json


def admitted_request(store,ledger,request_sha256,repository,*,operator):
    """Authenticate historical admission without assigning an operation outcome."""
    body=private_read(store,request_sha256+'.request.json');value=strict_json(body)
    require(isinstance(value,dict) and set(value)=={'schema','kind','request','decision'}
            and type(value['schema']) is int and value['schema']==1
            and value['kind']=='admitted-review-request' and encoded(value)==body,
            'Complete canonical historical request custody required')
    old=value['request']
    require(isinstance(old,dict) and type(old.get('issued_at')) is int,
            'Historical request chronology required')
    # Recorded issuance validates historical facts without renewing consent.
    old=requests.validate(old,now=old['issued_at'])
    require(old['sha256']==request_sha256 and old['repository']['name']==repository,
            'Historical custody belongs to another request or repository')
    decision=strict_json(private_read(ledger.store,request_sha256+'.decision.json',maximum=64*1024))
    require(isinstance(decision,dict) and type(decision.get('recorded_at')) is int,
            'Actual historical external decision chronology required')
    prior=ledger.verify(old,operator=operator,now=decision['recorded_at'])
    require(prior==value['decision'],'Historical decision or its provenance changed')
    return old,prior


def read_history(operator_root,request_sha256,repository,*,operator):
    require(isinstance(request_sha256,str) and re.fullmatch('[a-f0-9]{64}',request_sha256),
            'Exact historical request digest required')
    root=Path(operator_root).absolute()
    require(root.resolve()==root and not root.is_relative_to(ROOT.resolve()),
            'Historical operator custody must remain outside candidate checkout')
    with IntentStore(root),IntentStore(root/'intents') as store,DecisionLedger(root/'decisions') as ledger:
        old,prior=admitted_request(store,ledger,request_sha256,repository,operator=operator)
        marker=hashlib.sha256(repository.encode()).hexdigest()+'.unresolved.json'
        try:private_read(store,marker)
        except FileNotFoundError:pass
        else:
            require(owns_current_hold(store,repository),
                    'Prior or unowned unresolved disposition requires external reconciliation')
        journal=RequestStore(store,old,now=old['issued_at'])
        try:completed=journal.completed()
        except ValueError:
            from scripts.governance.transition.outcomes.history import completed as reconciled
            completed=reconciled(root,store,ledger,journal,repository,operator=operator)
        return old,prior,completed


def observe(operator_root,request_sha256,repository,*,operator):
    old,prior,completed=read_history(operator_root,request_sha256,repository,operator=operator)
    name=repository.removeprefix('bijux/')
    require(name in RULESETS,'Only declared foundation recovery custody is admitted')
    original=[row for row in old['before']['github']['rulesets'] if row['id']==RULESETS[name][0]]
    require(len(original)==1,'Original retained legacy admission is unavailable')
    image(original[0],repository)
    require({row['type'] for row in original[0]['rules']}=={'pull_request','required_status_checks','update'}
            and any(row['descriptor']['operation']=='freeze-admission' for row in completed),
            'Historical request does not retain an observed legacy freeze')
    runtime={};native=None
    for row in completed:
        descriptor=row['descriptor'];operation=descriptor['operation']
        if operation=='fence-ci-runtime':
            runtime[str(descriptor['project_id'])]={'retained_environments':copy.deepcopy(descriptor['retained']),
                                                   'drained_queue':copy.deepcopy(descriptor['queue'])}
        elif operation=='install-native-policy':native=copy.deepcopy(row['after'])
        elif operation=='remove-prospective-native-policy':native=None
    require(runtime,'Observed retained pre-disable environment custody is unavailable')
    result={'schema':1,'repository':repository,'source_request_sha256':request_sha256,
            'source_revisions':copy.deepcopy(old['sources']),
            'retained_admission':copy.deepcopy(original[0]),'retained_gitlab':copy.deepcopy(old['before']['gitlab']),
            'runtime_custody':runtime,'native_policy':native,
            'completed_operations_sha256':requests.digest(completed),'prior_decision':prior,
            'claim':'historical provider custody; not current state or renewed consent',
            'application_ready':False,'writer_grants':False}
    return {**result,'sha256':requests.digest(result)}
