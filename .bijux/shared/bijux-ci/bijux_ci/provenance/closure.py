"""Compare a complete accepted workflow/action graph with exact executed source bytes."""
from __future__ import annotations
import hashlib
import json
from pathlib import PurePosixPath
import re
import subprocess

from ..contracts.discovery import require

MAX_NODES=128
MAX_EDGES=512
MAX_DEPTH=12


def identity(repository,revision,path):
    require(isinstance(repository,str) and re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+',repository)
            and isinstance(revision,str) and re.fullmatch(r'[a-f0-9]{40}',revision),
            'Closure repository and immutable revision are required')
    require(isinstance(path,str),'Closure source path is unavailable')
    value=PurePosixPath(path)
    require(isinstance(path,str) and value.as_posix()==path and not value.is_absolute()
            and path and not any(part in {'..','.'} for part in value.parts),'Closure source path is unbounded')
    return repository+'@'+revision+':'+path


def yaml_document(body):
    """Use the existing structural YAML parser; no candidate code is imported."""
    result=subprocess.run(['ruby','-rjson','-ryaml','-e',
        'abort "Ruby 3.3.12 required" unless RUBY_VERSION == "3.3.12"; puts JSON.generate(YAML.safe_load(STDIN.read,permitted_classes: [],aliases: false))'],
        input=body,capture_output=True,timeout=10)
    require(result.returncode==0 and len(result.stdout)<=2*1024*1024,'Accepted structural YAML parser is unavailable')
    value=json.loads(result.stdout)
    require(isinstance(value,dict),'Workflow or action source must be a structural object')
    return value


def reference(value,parent,*,workflow):
    require(isinstance(value,str) and value and '${{' not in value,'Unresolved reusable/action expression cannot qualify')
    if value.startswith('./'):
        path=value[2:]
        return identity(parent['repository'],parent['revision'],path if workflow else path+'/action.yml')
    match=re.fullmatch(r'([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)(/[^@]+)?@([a-f0-9]{40})',value)
    require(match is not None,'External reusable/action references require an exact immutable pin')
    path=(match[2] or '').lstrip('/')
    if not workflow:path=(path+'/' if path else '')+'action.yml'
    return identity(match[1],match[3],path)


def implementation_path(action_path,entrypoint):
    require(isinstance(entrypoint,str) and 0<len(entrypoint)<=4096 and not PurePosixPath(entrypoint).is_absolute()
            and '\\' not in entrypoint,'Action implementation path is unavailable')
    parts=[]
    for part in (PurePosixPath(action_path).parent/PurePosixPath(entrypoint)).parts:
        if part=='..':
            require(parts,'Action implementation escaped its immutable repository');parts.pop()
        elif part!='.':parts.append(part)
    require(parts,'Action implementation path is empty')
    return '/'.join(parts)


def verify_closure(policy,*,root_revision,source_bytes,referenced_workflows,parser=yaml_document):
    require(isinstance(policy,dict) and isinstance(policy.get('nodes'),list)
            and 0<len(policy['nodes'])<=MAX_NODES and isinstance(policy.get('edges'),list)
            and len(policy['edges'])<=MAX_EDGES,'Bounded accepted execution closure is unavailable')
    nodes={};root=None
    for entry in policy['nodes']:
        require(isinstance(entry,dict) and entry.get('kind') in {'root','workflow','action'},'Unsupported closure node kind')
        row=dict(entry)
        if row['kind']=='root':
            require(root is None,'Exactly one executed closure root is required');row['revision']=root_revision
        key=identity(row['repository'],row['revision'],row['path'])
        require(key not in nodes and re.fullmatch(r'[a-f0-9]{64}',row.get('sha256','')),'Duplicate or unhashed execution closure node')
        nodes[key]=row
        if row['kind']=='root':root=key
    require(root is not None,'Authenticated executed closure root is absent')
    expected=set()
    for edge in policy['edges']:
        require(isinstance(edge,list) and len(edge)==2,'Accepted closure edge is malformed')
        caller=root if edge[0]=='$root' else edge[0];callee=root if edge[1]=='$root' else edge[1]
        require(caller in nodes and callee in nodes and (caller,callee) not in expected,'Unknown or duplicate accepted closure edge')
        expected.add((caller,callee))
    observed=set();sources={};implementation={}
    for key,row in nodes.items():
        body=source_bytes(row['repository'],row['revision'],row['path'])
        require(isinstance(body,bytes) and 0<len(body)<=1024*1024 and hashlib.sha256(body).hexdigest()==row['sha256'],
                'Executed workflow/action source differs from its accepted immutable bytes')
        sources[key]=hashlib.sha256(body).hexdigest();document=parser(body)
        require(isinstance(document,dict),'Closure parser returned an incomplete source document')
        steps=[]
        if row['kind'] in {'root','workflow'}:
            jobs=document.get('jobs')
            require(isinstance(jobs,dict) and 0<len(jobs)<=256,'Complete bounded workflow job graph is required')
            for job in jobs.values():
                require(isinstance(job,dict),'Workflow job is malformed')
                if 'uses' in job:observed.add((key,reference(job['uses'],row,workflow=True)))
                else:
                    values=job.get('steps',[])
                    require(isinstance(values,list) and len(values)<=128,'Workflow steps are unbounded')
                    steps.extend(values)
        else:
            runs=document.get('runs',{})
            require(isinstance(runs,dict),'Action execution contract is missing')
            if runs.get('using')=='composite':
                values=runs.get('steps')
                require(isinstance(values,list) and len(values)<=128,'Composite action steps are unbounded');steps.extend(values)
            else:
                require(runs.get('using') in {'node20','node24'},'Unsupported action runtime requires independent closure qualification')
                files=row.get('implementation')
                require(isinstance(files,dict) and files,'Action implementation digest inventory is missing')
                declared={runs[name] for name in ('main','pre','post') if name in runs}
                require(declared and declared<=set(files),'Action runtime entrypoint is absent from its accepted implementation inventory')
                for path,digest in files.items():
                    full=implementation_path(row['path'],path)
                    identity(row['repository'],row['revision'],full)
                    data=source_bytes(row['repository'],row['revision'],full)
                    require(isinstance(data,bytes) and 0<len(data)<=16*1024*1024
                            and re.fullmatch(r'[a-f0-9]{64}',digest) and hashlib.sha256(data).hexdigest()==digest,
                            'Action implementation differs from its accepted complete source inventory')
                    implementation[key+':'+path]=digest
        for step in steps:
            require(isinstance(step,dict),'Closure step is malformed')
            if 'uses' in step:observed.add((key,reference(step['uses'],row,workflow=False)))
    require(observed==expected and len(observed)<=MAX_EDGES,'Observed reusable/action closure differs from the complete accepted graph')
    visited=set()
    def visit(key,ancestors):
        require(len(ancestors)<MAX_DEPTH and key not in ancestors,'Execution closure cycle or depth bound exceeded')
        visited.add(key)
        for caller,callee in observed:
            if caller==key:visit(callee,ancestors|{key})
    visit(root,set());require(visited==set(nodes),'Accepted closure contains unreachable or missing source owners')
    require(isinstance(referenced_workflows,list),'Native referenced-workflow visibility is unavailable')
    actual=[]
    for row in referenced_workflows:
        require(isinstance(row,dict) and isinstance(row.get('path'),str)
                and isinstance(row.get('sha'),str),'Native reusable observation is incomplete')
        value=row['path'];match=re.fullmatch(r'([^/]+/[^/]+)/(\.github/workflows/[^@]+)@(.+)',value)
        require(match is not None,'Native reusable source path is unavailable')
        key=identity(match[1],row['sha'],match[2])
        if match[3]!=row['sha']:
            require(key in nodes and any(callee==key and nodes[caller]['repository']==nodes[key]['repository']
                    and nodes[caller]['revision']==nodes[key]['revision'] for caller,callee in observed),
                    'Native local reusable observation differs from its actual executed source revision')
        actual.append(key)
    require(len(set(actual))==len(actual) and set(actual)=={key for key,row in nodes.items() if row['kind']=='workflow'},
            'Native reusable observations differ from the complete root-to-callee graph')
    return {'schema_version':1,'status':'verified','root':root,'sources_sha256':sources,
            'implementation_sha256':implementation,'edges':[list(edge) for edge in sorted(observed)],
            'node_limit':MAX_NODES,'edge_limit':MAX_EDGES,'depth_limit':MAX_DEPTH}


def checkout_contract(document,expected,*,context_repository,context_revision):
    """Bind tested source to checkout arguments in the separately accepted root bytes."""
    require(isinstance(expected,dict) and isinstance(expected.get('repository'),str)
            and re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+',expected['repository'])
            and isinstance(expected.get('revision'),str) and re.fullmatch(r'[a-f0-9]{40}',expected['revision']),
            'Independent immutable tested checkout contract is unavailable')
    jobs=document.get('jobs')
    require(isinstance(jobs,dict) and jobs,'Executed root checkout graph is unavailable')
    checked=[]
    for name,job in jobs.items():
        require(isinstance(job,dict),'Executed root job is malformed')
        if 'uses' in job:continue
        steps=job.get('steps')
        require(isinstance(steps,list),'Executed root candidate steps are unavailable')
        checkouts=[row for row in steps if isinstance(row,dict) and isinstance(row.get('uses'),str)
                   and re.fullmatch(r'actions/checkout@[a-f0-9]{40}',row['uses'])]
        require(len(checkouts)==1,'Every candidate owner requires one explicit accepted checkout operation')
        options=checkouts[0].get('with',{})
        require(isinstance(options,dict),'Accepted checkout arguments are unavailable')
        repository=options.get('repository',context_repository)
        revision=options.get('ref',context_revision)
        if repository=='${{ github.repository }}':repository=context_repository
        if revision=='${{ github.sha }}':revision=context_revision
        require(repository==expected['repository'] and revision==expected['revision'],
                'Accepted executed root checkout differs from the independent tested-source contract')
        require(options.get('persist-credentials') is False,'Candidate checkout must not retain repository credentials')
        checked.append(name)
    require(checked,'Executed root contains no accepted tested checkout owners')
    return {**expected,'relationship':'accepted-executed-root-checkout-contract','checkout_owners':sorted(checked)}
