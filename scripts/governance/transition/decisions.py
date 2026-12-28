"""Read independent user decisions from trusted operator custody, never requests."""
from __future__ import annotations
import copy
import hashlib
import os
from pathlib import Path
import stat
from scripts.governance.transition.custody import IntentStore
from scripts.governance.transition import requests
from scripts.governance.transition.github.admission import require
from scripts.governance.transition.providers import ACTORS
from scripts.inventory.repositories import ROOT
from scripts.io.json import strict_json

FIELDS={'schema','request_sha256','runner_revision','repository_id','decision',
        'reviewer','operator','provenance','recorded_at','expires_at'}


class DecisionLedger:
    """Only the external authenticated operator-session adapter populates records.

    This reader does not authenticate a conversation or create approvals. Its
    private host directory is a trusted boundary outside candidate checkout.
    Source review, self-signoff and request fields cannot populate this ledger.
    """
    def __init__(self, root):
        path=Path(root).absolute()
        require(not path.is_relative_to(ROOT.resolve()),
                'External decisions must be outside candidate checkout custody')
        self.store=IntentStore(path)

    def close(self):self.store.close()
    def __enter__(self):self.store.__enter__();return self
    def __exit__(self,*unused):self.close()

    def verify(self, request, *, operator, now):
        checked=requests.validate(request,now=now)
        expected={name:{'id':actor[0],'login':actor[1]} for name,actor in ACTORS.items()}
        require(isinstance(operator,dict) and requests.canonical(operator)==requests.canonical(expected),
                'Authenticated operator identities are unavailable')
        name=checked['sha256']+'.decision.json'
        try:
            descriptor=os.open(name,os.O_RDONLY|os.O_NOFOLLOW,dir_fd=self.store.directory)
        except OSError:
            raise ValueError('Trusted external user decision is unavailable') from None
        with os.fdopen(descriptor,'rb') as stream:
            meta=os.fstat(stream.fileno())
            require(stat.S_ISREG(meta.st_mode) and meta.st_uid==os.getuid()
                    and meta.st_mode&0o777==0o600 and meta.st_nlink==1 and meta.st_size<=64*1024,
                    'Decision record must be private, ordinary and operator owned')
            body=stream.read(64*1024+1)
            after=os.fstat(stream.fileno())
            require((meta.st_size,meta.st_mtime_ns,meta.st_ctime_ns)==
                    (after.st_size,after.st_mtime_ns,after.st_ctime_ns),
                    'External decision changed during observation')
        require(len(body)<=64*1024,'External decision record exceeds its bound')
        value=strict_json(body)
        require(isinstance(value,dict) and set(value)==FIELDS
                and type(value['schema']) is int and value['schema']==1,
                'Exact external decision evidence is unavailable')
        require(value['request_sha256']==checked['sha256']
                and value['runner_revision']==checked['runner']['revision']
                and type(value['repository_id']) is int
                and value['repository_id']==checked['repository']['id']
                and value['decision']=='approve-protected-request',
                'External decision belongs to another request, runner or repository')
        reviewer=value['reviewer'];provenance=value['provenance']
        require(isinstance(reviewer,dict) and set(reviewer)=={'kind','identity'}
                and reviewer['kind']=='authenticated-user'
                and isinstance(reviewer['identity'],str) and 0<len(reviewer['identity'])<=256
                and all(ord(char)>=32 and ord(char)!=127 for char in reviewer['identity']),
                'Actual user reviewer identity is unavailable')
        require(isinstance(provenance,dict) and set(provenance)=={'surface','reference'}
                and provenance['surface']=='authenticated-user-conversation'
                and isinstance(provenance['reference'],str) and 0<len(provenance['reference'])<=1024
                and all(ord(char)>=32 and ord(char)!=127 for char in provenance['reference']),
                'Decision must originate from the authenticated external user surface')
        require(requests.canonical(value['operator'])==requests.canonical(operator),
                'Authenticated operator identities changed')
        issued,expiry=value['recorded_at'],value['expires_at']
        require(type(issued) is int and type(expiry) is int
                and checked['issued_at']<=issued<=now<expiry<=checked['expires_at'],
                'External decision is future-dated, expired or exceeds the reviewed request')
        return {'request_sha256':checked['sha256'],'decision_sha256':hashlib.sha256(body).hexdigest(),
                'reviewer':copy.deepcopy(reviewer),'operator':copy.deepcopy(operator),
                'provenance':copy.deepcopy(provenance),'expires_at':expiry,
                'trust_boundary':'external operator-session ledger'}
