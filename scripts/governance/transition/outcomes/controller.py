"""Reconcile a later native-policy effect under new consent without replaying creation."""
from __future__ import annotations

from contextlib import contextmanager
import copy
import hashlib
import os
from pathlib import Path
import time

from scripts.governance.transition import cli,requests
from scripts.governance.transition.recovery_custody import admitted_request
from scripts.governance.transition.custody import IntentStore,encoded
from scripts.governance.transition.decisions import DecisionLedger
from scripts.governance.transition.execution import repository_lock
from scripts.governance.transition.github.admission import require
from scripts.governance.transition.github import native_creation
from scripts.governance.transition.journal import RequestStore,private_read
from scripts.governance.transition.outcomes import custody,inspection
from scripts.governance.transition.providers import ACTORS,TARGETS
from scripts.inventory.repositories import ROOT
from scripts.io.json import strict_json


@contextmanager
def host(operator_root,repository):
    root=Path(operator_root).absolute()
    require(root.resolve()==root and not root.is_relative_to(ROOT.resolve()) and repository in TARGETS,
            'Private ordinary outcome custody outside candidate checkout is required')
    with IntentStore(root),IntentStore(root/'intents') as intents,DecisionLedger(root/'decisions') as ledger:
        with IntentStore(root/'outcomes'),IntentStore(root/'outcomes'/str(TARGETS[repository])) as outcomes:
            yield intents,ledger,outcomes


def historical_operator():
    return {provider:{'id':value[0],'login':value[1]} for provider,value in ACTORS.items()}


def original_request(operator_root,request_sha256,repository):
    with host(operator_root,repository) as (intents,ledger,_):
        value,_=admitted_request(intents,ledger,request_sha256,repository,operator=historical_operator())
        return value


def begin(intents,ledger,request_sha256,repository,*,key):
    value=inspection.capture(intents,ledger,request_sha256,repository,
                             operator=historical_operator(),key=key)
    require(value['operation']['operation'] in native_creation.OPERATIONS,
            'Uncertain operation has no admitted automatic reconciliation route')
    inspection.bind_read_custody(intents,value)
    return value


def prepare(operator_root,request_sha256,repository,*,observe,runner,standard,clock=time.time,lifetime=3600):
    """Prepare two fresh frames and exact private history; never create a decision."""
    with host(operator_root,repository) as (intents,ledger,outcomes):
        with repository_lock(intents,repository) as key:
            old=begin(intents,ledger,request_sha256,repository,key=key)
            first=observe()
            files,_,previous=custody.records(outcomes,ledger,old,operator=first['operator'])
            second=observe()
            require(encoded(first)==encoded(second),'Provider custody changed during reconciliation preparation')
            for frame in (first,second):native_creation.effect(old,frame,sources=second['sources'])
            require(inspection.capture(intents,ledger,request_sha256,repository,
                    operator=second['operator'],key=key)==old,'Original uncertainty changed during observation')
            require(custody.manifest(outcomes,repository)==files,'Outcome custody changed during preparation')
            selected_runner=runner();selected_standard=standard();now=int(clock())
            request=cli.prepare(second,selected_runner=selected_runner,standard=selected_standard,
                scope='foundation-transition' if repository in requests.FOUNDATIONS else 'isolated-rehearsal',
                operations=[custody.OPERATION],now=now,lifetime=lifetime)
            payload=copy.deepcopy(request);payload.pop('sha256')
            payload['before']={'uncertain_request_sha256':request_sha256,'uncertain_custody_sha256':old['sha256'],
                'previous_reconciliation':previous,'outcome_files':files,'observations':[first,second]}
            return requests.seal(payload,now=now),old


def adopt(request,operator_root,*,broker,observe,runner,standard,clock=time.time):
    """Require new genuine consent; preserve old unknown records and never issue a POST."""
    request=requests.validate(request,now=int(clock()));before=custody.reviewed(request)
    repository=request['repository']['name'];old_sha=before['uncertain_request_sha256']
    require(broker.write_enabled is False,'Outcome reconciliation must remain provider-read-only')
    with host(operator_root,repository) as (intents,ledger,outcomes):
        with repository_lock(intents,repository) as key:
            old=begin(intents,ledger,old_sha,repository,key=key)
            require(old['sha256']==before['uncertain_custody_sha256'],
                    'Original request, intent, unknown or marker changed')
            files,_,previous=custody.records(outcomes,ledger,old,operator=historical_operator())
            require(files==before['outcome_files'] and previous==before['previous_reconciliation'],
                    'Private outcome history changed; a new external decision is required')
            decision=None
            def admitted(frame):
                nonlocal decision
                require(broker.write_enabled is False and encoded(frame)==encoded(before['observations'][0]),
                        'Fresh provider state differs from independently reviewed outcome evidence')
                effect=native_creation.effect(old,frame,sources=request['sources'])
                selected_runner=runner();selected_standard=standard();now=int(clock())
                requests.require_current(request,runner=selected_runner,sources=frame['sources'],
                                         standard=selected_standard,now=now)
                actual=ledger.verify(request,operator=frame['operator'],now=now)
                require(decision is None or actual==decision,'New external reconciliation decision changed')
                decision=actual
                return effect
            first=observe();effect=admitted(first)
            # This claim protects the new local reconciliation, not the original
            # provider operation. The original intent remains permanently claimed.
            RequestStore(intents,request,now=int(clock())).retain_admission(decision)
            require(outcomes.claim(request) is True,'This reconciliation request was already attempted')
            expected_files={**files,request['sha256']+'.intent.json':
                            hashlib.sha256(encoded({'state':'claimed','descriptor':request})).hexdigest()}
            second=observe();require(admitted(second)==effect,'Current native effect changed')
            require(inspection.capture(intents,ledger,old_sha,repository,operator=second['operator'],key=key)==old,
                    'Original unresolved custody changed after the new claim')
            require(custody.manifest(outcomes,repository)==expected_files,'Another outcome file changed')
            marker=private_read(intents,key+'.unresolved.json')
            record={'schema':1,'kind':'observed-native-effect','repository':repository,
                'original_request_sha256':old_sha,'request':request,'decision':decision,'inspection':old,
                'original_marker':strict_json(marker),'observations':[first,second],'effect':effect,
                'recorded_at':int(clock()),'previous_reconciliation':previous}
            digest=custody.retain(outcomes,record)
            # A crash or drift after the append leaves the original hold. A
            # different new user decision must acknowledge that retained record.
            final=observe();require(admitted(final)==effect,'Final provider effect changed')
            require(inspection.capture(intents,ledger,old_sha,repository,operator=final['operator'],key=key)==old,
                    'Original unresolved custody changed before final disposition')
            expected_files[digest+'.observation.json']=digest
            require(custody.manifest(outcomes,repository)==expected_files
                    and private_read(intents,key+'.unresolved.json')==marker,
                    'Durable current-effect record or original marker changed')
            admitted(final)
            # The original marker bytes are retained in the authentic later
            # record. Its journal and uncertain outcome remain byte-for-byte intact.
            os.unlink(key+'.unresolved.json',dir_fd=intents.directory);os.fsync(intents.directory)
            return {'status':'reconciled-current-effect','request_sha256':request['sha256'],
                'original_request_sha256':old_sha,'reconciliation_sha256':digest,
                'resource_id':effect['resource']['id'],'remote_writes':False,'writer_grants':False,
                'claim':'later observed current effect; original unknown history is preserved'}
