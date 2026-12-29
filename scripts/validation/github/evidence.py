"""Requalify original immutable duty artifacts against their physical executors."""
from __future__ import annotations
import hashlib
from scripts.io.json import strict_json
from scripts.standards.source import require
from scripts.validation.github.contracts import DUTIES
from scripts.validation.github.receipts import validate
from scripts.validation.github import source_inputs


def receive(api,native,inventory,name,member,*,archive_members):
    selected=[row for row in inventory if row.get('name')==name]
    require(len(selected)==1,'Exact infrastructure artifact is missing or ambiguous')
    metadata,body=api.artifact(selected[0]['id'],run=native['run'],name=name,observed_metadata=selected[0])
    archive=archive_members(body,allowed_members={member},reserve=api.reserve_expansion)
    return metadata,archive['files'][member],archive['archive_sha256']


def collect(api,native,identity,config,*,archive_members,inventory=None,expected_inputs=None):
    run=native['run'];suffix=str(run['id'])+'-'+str(run['run_attempt'])
    if inventory is None:inventory=api.pages('/actions/runs/'+str(run['id'])+'/artifacts','artifacts')['artifacts']
    artifacts=[];inputs=None;plan=None
    for duty,owner in DUTIES.items():
        rows=[row for row in native['jobs']['jobs'] if row.get('name')==owner]
        require(len(rows)==1,'Exact physical duty owner is missing or duplicated')
        job=rows[0];member=duty+'.json';name='iac-duty-'+duty+'-'+suffix
        metadata,body,digest=receive(api,native,inventory,name,member,archive_members=archive_members)
        value=strict_json(body);validate(value,duty,identity,terraform=config['terraform'],plan_scope=config['plan_scope'],
            authentication=config.get('public_read_authentication','anonymous'))
        require(value['native'].get('job_id')==job['id'] and value['native'].get('check_run_url')==job['check_run_url'],
                'Duty receipt borrows another physical native executor')
        require(inputs is None or inputs==value['input_digests'],'Duty source input population changed between owners')
        inputs=value['input_digests']
        artifacts.append({'duty':duty,'owner':owner,'job_id':job['id'],'check_run_url':job['check_run_url'],
            'artifact_id':metadata['id'],'archive_sha256':digest,'member':member,'member_sha256':hashlib.sha256(body).hexdigest()})
        if duty=='plan':plan=value['plan']
    require(inputs and plan is not None,'Complete infrastructure obligations and nonempty plan inputs are required')
    if expected_inputs is None:
        expected_inputs=source_inputs.observe(api,identity['tested_source']['revision'],
            authentication=config.get('public_read_authentication','anonymous'))
    require(inputs==expected_inputs,
            'Duty input map differs from complete independently read immutable source bytes')
    return {'artifacts':artifacts,'input_digests':inputs,'plan_summary':plan}
