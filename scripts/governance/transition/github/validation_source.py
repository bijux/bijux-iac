"""Inspect accepted native workflow sources before any read-only execution stage."""
from __future__ import annotations
import hashlib
import importlib
from pathlib import Path
import re

from scripts.governance.transition.github.admission import require
from scripts.governance.transition.github.native_policy import contract
from scripts.standards.ci import load_ci
from scripts.standards.source import git,clean_checkout,acquire_std_source,commit_id
from scripts.inventory.repositories import ROOT

IDENTITY_WRITES={'id-token','attestations'}


def permissions(value,*,identity=False):
    require(isinstance(value,dict) and all(isinstance(key,str) and isinstance(mode,str)
            and (mode in {'read','none'} or identity and key in IDENTITY_WRITES and mode=='write')
            for key,mode in value.items()),
            'Validation may not acquire repository, deployment or publication write permissions')
    return value


def no_secrets(value):
    if isinstance(value,dict):
        for item in value.values():no_secrets(item)
    elif isinstance(value,list):
        for item in value:no_secrets(item)
    elif isinstance(value,str) and re.search(r'\bsecrets\s*[.\[]',value,re.I):
        require(re.fullmatch(r'\$\{\{\s*secrets\.GITHUB_TOKEN\s*\}\}',value),
                'Validation cannot inherit an external repository or environment credential')


def events(document):
    value=document.get('on',document.get('true'))
    result=[value] if isinstance(value,str) else value if isinstance(value,list) else list(value) if isinstance(value,dict) else None
    require(isinstance(result,list) and result and all(isinstance(item,str) for item in result)
            and len(result)==len(set(result)),'Complete literal validation event population required')
    return sorted(result)


def inspect(document,*,repository,path,kind,expected_events,callees):
    require(isinstance(document,dict) and kind in {'root','callee'},'Owned validation workflow required')
    no_secrets(document)
    permissions(document.get('permissions',{}),identity=kind=='callee')
    observed_events=events(document)
    require(observed_events==sorted(expected_events),'Validation source event boundary differs')
    jobs=document.get('jobs')
    require(isinstance(jobs,dict) and 0<len(jobs)<=256,'Complete bounded native job graph required')
    references=[];job_permissions={}
    for identifier,job in jobs.items():
        require(isinstance(identifier,str) and isinstance(job,dict) and 'environment' not in job
                and ('secrets' not in job or job['secrets']=={}),
                'Validation jobs cannot acquire protected environments or inherited secrets')
        uses=job.get('uses');identity=False
        if uses is not None:
            require(isinstance(uses,str),'Literal immutable reusable signer required')
            match=re.fullmatch(re.escape(repository)+r'/(\.github/workflows/[A-Za-z0-9_.-]+\.ya?ml)@([a-f0-9]{40})',uses)
            require(kind=='root' and match is not None and match[1] in callees,
                    'Reusable validation must bind its declared same-owner immutable signer')
            references.append(uses);identity=True
        else:
            require(isinstance(job.get('runs-on'),str) and job['runs-on'] in {'ubuntu-24.04','ubuntu-22.04','ubuntu-latest',
                'macos-14','macos-15','windows-2022','windows-latest'},
                'Validation execution must use an explicit hosted runner')
            identity=kind=='callee' and job.get('name')=='execution origin'
        job_permissions[identifier]=permissions(job.get('permissions',{}),identity=identity)
        steps=job.get('steps',[])
        require(isinstance(steps,list) and len(steps)<=256 and all(isinstance(step,dict) for step in steps),
                'Bounded source-owned job steps required')
        for step in steps:
            if 'uses' not in step:continue
            action=step['uses']
            require(isinstance(action,str) and (re.fullmatch(r'\./[A-Za-z0-9_./-]+',action)
                    and all(part not in {'','.','..'} for part in action[2:].split('/'))
                    or re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_./-]+)?@[a-f0-9]{40}',action)),
                    'Validation action references require ordinary source paths or immutable pins')
            require(kind!='callee' or not action.startswith('actions/checkout@'),
                    'Trusted signer may not execute a candidate checkout')
    return {'events':observed_events,'permissions':document.get('permissions',{}),
            'job_permissions':job_permissions,'callees':sorted(set(references))}


def structural_parser():
    _,attestation,*_=load_ci(ROOT)
    return importlib.import_module(attestation.__package__+'.closure').yaml_document


def observe(repository,revision,*,root=ROOT,parser=None):
    """Only official clean immutable source supplies workflow bytes and ownership."""
    commit_id(revision);declared=contract(repository);owner=declared['declaration']
    source=clean_checkout(root,revision) if repository=='bijux/bijux-iac' else acquire_std_source(root,revision)
    require(git(source,'remote','get-url','origin') in {'https://github.com/'+repository+'.git',
            'https://github.com/'+repository,'git@github.com:'+repository+'.git','git@github.com:'+repository},
            'Validation source requires its actual official repository origin')
    parse=parser or structural_parser()
    roots={}
    for value in owner['workflows'].values():
        roots[value['path']]=sorted(set(roots.get(value['path'],[]))|set(value['events']))
    signers={value['callee'] for value in owner['producer_bindings']['roles'].values()}
    require(not set(roots)&signers,'Root and trusted signer ownership may not overlap')
    bindings={path:{value['callee'] for value in owner['producer_bindings']['roles'].values()
                    if value['root']==path} for path in roots}
    files={};references=set()
    entries=git(source,'ls-tree','-r','-z',revision,'--','.github/workflows',binary=True).split(b'\0')
    for entry in entries:
        if not entry:continue
        header,name=entry.split(b'\t',1);name=name.decode('ascii')
        if not re.fullmatch(r'\.github/workflows/[A-Za-z0-9_.-]+\.ya?ml',name):continue
        mode,kind,_=header.decode('ascii').split(' ')
        require(mode in {'100644','100755'} and kind=='blob','Workflow source cannot be a symbolic link')
        body=git(source,'show',revision+':'+name,binary=True)
        require(0<len(body)<=1024*1024,'Workflow source exceeds its reviewed bound')
        row={'sha256':hashlib.sha256(body).hexdigest(),'execution':'quarantined'}
        if name in roots or name in signers:
            description=inspect(parse(body),repository=repository,path=name,
                kind='root' if name in roots else 'callee',
                expected_events=roots[name] if name in roots else ['workflow_call'],
                callees=bindings.get(name,set()))
            row.update(execution='validation-only',**description);references.update(description['callees'])
        files[name]=row
    require(0<len(files)<=128 and (set(roots)|signers)<=set(files),
            'Complete source-owned native root and callee population required')
    pinned={}
    for reference in sorted(references):
        location,selected=reference.rsplit('@',1);path=location[len(repository)+1:]
        # Fetch immutable objects without updating a branch or replacing the
        # primary checkout's shallow-history boundary. No fetched code executes.
        try:body=git(source,'show',selected+':'+path,binary=True)
        except ValueError:
            git(source,'fetch','--no-tags','--no-write-fetch-head','https://github.com/'+repository+'.git',selected)
            body=git(source,'show',selected+':'+path,binary=True)
        require(0<len(body)<=1024*1024,'Pinned trusted signer source exceeds its bound')
        pinned[reference]={'sha256':hashlib.sha256(body).hexdigest(),
            **inspect(parse(body),repository=repository,path=path,kind='callee',
                      expected_events=['workflow_call'],callees=set())}
    return {'schema':1,'repository':repository,'revision':revision,'standard':declared['standard'],
            'contract_sha256':declared['contract_sha256'],'files':files,'pinned_signers':pinned,
            'claim':'accepted-source inspection; no production proof or writer grant'}
