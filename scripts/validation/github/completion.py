"""Admit the five-duty family only after maintained origin verification completes."""
from __future__ import annotations
import hashlib
from scripts.io.json import strict_json
from scripts.standards.source import require
from scripts.validation.github.collector import contract, select_transition
from scripts.validation.github.contracts import OWNERS,SIGNER,SOURCE
from scripts.validation.github.receipts import validate_plan


def completed(body,native,verified_origin,config,*,population):
    contract(config);value=strict_json(body)
    require(isinstance(verified_origin,dict) and verified_origin.get('status')=='verified'
        and verified_origin.get('subject_sha256')==hashlib.sha256(body).hexdigest()
        and verified_origin.get('closure',{}).get('status')=='verified',
        'Fresh maintained signature verification and complete source closure are required')
    if config['schema'] == 3:
        config=select_transition(config,value.get('input_digests'))
    require(value.get('schema_version')==1 and value.get('role')=='infrastructure'
        and value.get('producer')=='trusted-native-collector' and value.get('validation')=='passed'
        and value.get('report_completion')=='verified-success' and value.get('signer_completion')=='pending'
        and value.get('application_ready') is False and value.get('remote_writes') is False
        and value.get('publication_authorization') is False,'Signed infrastructure lifecycle differs')
    tested=verified_origin.get('tested_source',{});expected=value.get('tested_source')
    require(isinstance(expected,dict) and {key:tested.get(key) for key in expected}==expected
        and {key:expected.get(key) for key in SOURCE}==SOURCE
        and tested.get('relationship')=='accepted-executed-root-checkout-contract'
        and value.get('runtime_contract')==config['runtime_contract']
        and value.get('native',{}).get('standard')==config['standard'],
        'Authenticated executed checkout or reviewed runtime contract differs')
    validate_plan({'plan':value.get('plan_summary'),'input_digests':value.get('input_digests')},
        value['native'],plan_scope=config['plan_scope'],
        authentication=config.get('public_read_authentication','anonymous'))
    execution=verified_origin.get('execution',{});run=native['run']
    require(execution.get('run_id')==value.get('native_run_id')==run.get('id')
        and execution.get('attempt')==value.get('native_attempt')==run.get('run_attempt')
        and execution.get('native_head_sha')==value.get('native_head_sha')==run.get('head_sha')
        and verified_origin.get('context_source',{}).get('revision')==value.get('context_source_revision'),
        'Signed execution differs from the current exact run attempt')
    observed=population({**OWNERS,SIGNER:{'frontend':False,'timeout_seconds':300}},native)
    signer=next(row for row in observed if row['owner']==SIGNER);declared=value.get('signer',{})
    require(signer['job_id']==declared.get('job_id')==verified_origin.get('signer',{}).get('job_id')
        and signer['check_run_url']==declared.get('check_run_url')==verified_origin.get('signer',{}).get('check_run_url')
        and declared.get('owner')==SIGNER,'Actual final signer identity differs')
    prior=value.get('native_owners');remaining=[row for row in observed if row['owner']!=SIGNER]
    require(isinstance(prior,list) and prior==remaining,'Physical prerequisite family changed after trusted collection')
    return {'schema':1,'validation':'passed','report_completion':'verified-success','signer_completion':'verified-success',
        'native_owners':observed,'origin':verified_origin,'tested_source':expected,
        'report_sha256':hashlib.sha256(body).hexdigest(),'application_ready':False,'remote_writes':False,
        'publication_authorization':False}
