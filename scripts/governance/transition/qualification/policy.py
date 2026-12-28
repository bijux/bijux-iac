"""Read private production trust only through a fresh external user decision."""
from __future__ import annotations
import copy
import os
import stat
import re
from pathlib import Path

from scripts.governance.transition import requests
from scripts.governance.transition.custody import IntentStore
from scripts.governance.transition.github.admission import require
from scripts.governance.transition.github.native_policy import contract
from scripts.inventory.repositories import ROOT
from scripts.io.json import strict_json

OPERATION='admit-production-proof-policy'
ROLES={'bijux/bijux-std':{'standards','review'},
       'bijux/bijux-iac':{'common','review','infrastructure'}}
FIELDS={'schema','repository','repository_id','owner_id','standard','contract_sha256',
        'trusted_root_sha256','parser','roles'}
ROLE_FIELDS={'workflow_id','root_path','root_sha256','signer_path','signer_revision',
             'signer_sha256','signer_job_name','closure','config'}


def sha(value):
    require(isinstance(value,str) and re.fullmatch('[a-f0-9]{64}',value),'Exact reviewed byte digest required')


def validate(value):
    require(isinstance(value,dict) and set(value)==FIELDS and type(value['schema']) is int
            and value['schema']==1 and value['repository'] in ROLES,'Closed production proof policy required')
    repository=value['repository'];declared=contract(repository);bindings=declared['declaration']['producer_bindings']
    require(type(value['repository_id']) is int and value['repository_id']==bindings['repository_id']
            and type(value['owner_id']) is int and value['owner_id']==222414480
            and value['standard']==declared['standard'] and value['contract_sha256']==declared['contract_sha256'],
            'Production proof policy differs from the accepted owning declaration')
    sha(value['trusted_root_sha256'])
    from scripts.governance.transition.qualification.parser import FIELDS as PARSER_FIELDS
    require(isinstance(value['parser'],dict) and set(value['parser'])==PARSER_FIELDS,
            'Reviewed structural parser identity is unavailable')
    require(isinstance(value['parser'],dict) and isinstance(value['roles'],dict)
            and set(value['roles'])==ROLES[repository],'All separately owned production roles required')
    for name,row in value['roles'].items():
        require(isinstance(row,dict) and set(row)==ROLE_FIELDS,'Closed reviewed producer role required')
        owned=bindings['roles'][name]
        require(type(row['workflow_id']) is int and row['workflow_id']>0
            and row['root_path']==owned['root'] and row['signer_path']==owned['callee']
            and owned['callee_repository']==repository and row['signer_job_name']==owned['signer_context'],
            'Production role must retain its actual owning root and callee')
        requests.revision(row['signer_revision']);sha(row['root_sha256']);sha(row['signer_sha256'])
        graph=row['closure']
        require(isinstance(graph,dict) and set(graph)=={'nodes','edges'}
                and isinstance(graph['nodes'],list) and 0<len(graph['nodes'])<=128
                and isinstance(graph['edges'],list) and len(graph['edges'])<=512,
                'Complete independently reviewed execution closure required')
        require(isinstance(row['config'],dict),'Closed source-owned producer configuration required')
    return copy.deepcopy(value)


class Admitted:
    """An invocation-local decision reader, never a serializable verified flag."""
    def __init__(self,operator_root,repository,*,ledger,runner,standard,sources,operator,clock):
        require(repository in ROLES,'Production policy namespace is unavailable')
        self.root=Path(operator_root).absolute()
        require(self.root.resolve()==self.root and not self.root.is_relative_to(ROOT.resolve()),
                'Production proof policy must be outside candidate custody')
        self.repository=repository;self.ledger=ledger;self.runner=runner;self.standard=standard
        self.sources=sources;self.operator=operator;self.clock=clock
        self.initial=None;self.context=None
        self.current()

    def current(self,*,observed=None):
        return self._check(observed=observed,fresh=True)

    def recheck(self):
        """Consent/bytes/runner/clock only; this does not assert a fresh provider census."""
        require(self.context is not None,'Initial independent source and operator observation required')
        return self._check(observed=self.context,fresh=False)

    def _check(self,*,observed,fresh):
        with IntentStore(self.root),IntentStore(self.root/'policies') as store:
            name=str(contract(self.repository)['declaration']['identities']['github']['id'])+'.policy.json'
            descriptor=os.open(name,os.O_RDONLY|os.O_NOFOLLOW,dir_fd=store.directory)
            with os.fdopen(descriptor,'rb') as stream:
                meta=os.fstat(stream.fileno())
                require(stat.S_ISREG(meta.st_mode) and meta.st_uid==os.getuid()
                    and meta.st_mode&0o777==0o600 and meta.st_nlink==1 and meta.st_size<=2*1024*1024,
                    'Private ordinary production policy required')
                body=stream.read(2*1024*1024+1);after=os.fstat(stream.fileno())
                require(len(body)<=2*1024*1024 and (meta.st_size,meta.st_mtime_ns,meta.st_ctime_ns)==
                    (after.st_size,after.st_mtime_ns,after.st_ctime_ns),
                    'Production policy changed during observation')
        envelope=strict_json(body)
        require(isinstance(envelope,dict) and set(envelope)=={'policy','admission_request'},
                'Private policy and authentic external admission request required')
        value=validate(envelope['policy']);request=envelope['admission_request']
        runner=self.runner();standard=self.standard()
        if observed is None:
            require(fresh,'Initial provider source/actor callbacks cannot be omitted')
            sources=self.sources();operator=self.operator()
        else:
            require(isinstance(observed,dict) and isinstance(observed.get('sources'),dict)
                    and isinstance(observed.get('operator'),dict),
                    'Complete trusted fresh source/operator frame required')
            sources=observed['sources'];operator=observed['operator']
        now=int(self.clock())
        checked=requests.require_current(request,runner=runner,standard=standard,sources=sources,now=now)
        require(checked['repository']['name']==self.repository
            and checked['scope']=='foundation-qualification' and checked['standard']['revision']==value['standard'] and checked['allowed_operations']==[OPERATION]
            and checked['before']=={'production_policy':value},
            'Policy bytes are not bound to this exact independent admission request')
        decision=self.ledger.verify(checked,operator=operator,now=now)
        result={'policy':value,'request_sha256':checked['sha256'],'decision':decision,
                'policy_sha256':requests.digest(value)}
        require(self.initial is None or self.initial==result,'Production proof policy or external decision changed')
        self.initial=copy.deepcopy(result)
        if fresh:self.context={'sources':copy.deepcopy(sources),'operator':copy.deepcopy(operator)}
        return copy.deepcopy(result)
