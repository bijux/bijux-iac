"""Read bounded image artifacts through the maintained fixed-origin transport."""
from __future__ import annotations

import hashlib
import io
from pathlib import Path
import re
import stat
import types
import zipfile

from . import contracts, evidence, layout


def require(condition, message):
    if not condition:
        raise ValueError(message)


def reader(shared_root, repository, token):
    contracts.profile(repository)
    path=Path(shared_root)/'bijux-gh/ci/native.py'
    from .source import captured
    body,_=captured(path)
    module=types.ModuleType('bijux_foundation_native');module.__file__=str(path)
    exec(compile(body,str(path),'exec'),module.__dict__)
    # Image transport has its own explicit domain. Generic native-family defaults
    # and source-proof limits remain unchanged.
    return module.NativeAPI(repository,token,requests=100,seconds=300,bytes_limit=contracts.MAX_LAYOUT_BYTES)


def artifact(api, run, name, output, *, names):
    """Retain exact provider ZIP identity and its complete fixed file population."""
    require(isinstance(run,dict) and type(run.get('id')) is int and run['id']>0
            and type(run.get('run_attempt')) is int and run['run_attempt']>0,
            'image artifact requires an actual native run and current attempt')
    rows=api.pages('/actions/runs/'+str(run['id'])+'/artifacts','artifacts')['artifacts']
    matches=[row for row in rows if row.get('name')==name]
    require(len(matches)==1,'image artifact name is omitted, expired or ambiguous')
    meta=matches[0];owner=meta.get('workflow_run',{})
    require(type(meta.get('id')) is int and meta['id']>0 and meta.get('expired') is False
            and owner.get('id')==run['id'] and owner.get('repository_id')==run.get('repository',{}).get('id')
            and owner.get('head_sha')==run['head_sha'] and isinstance(meta.get('digest'),str)
            and re.fullmatch(r'sha256:[a-f0-9]{64}',meta['digest']),
            'image artifact immutable source/run/provider digest differs')
    raw=api.request('/actions/artifacts/'+str(meta['id'])+'/zip',maximum=contracts.MAX_LAYOUT_BYTES,binary=True,redirect=True)
    require('sha256:'+hashlib.sha256(raw).hexdigest()==meta['digest'],'image artifact bytes differ from provider metadata')
    output=layout.fresh_directory(output)
    zip_path=output.parent/(output.name+'.zip')
    with zip_path.open('xb') as stream:stream.write(raw)
    files={};total=0
    with zipfile.ZipFile(io.BytesIO(raw)) as bundle:
        members=bundle.infolist()
        require(len(members)==len(names) and {row.filename for row in members}==set(names),
                'image artifact has omitted, duplicate or unexpected members')
        for member in members:
            mode=member.external_attr>>16
            require(not member.is_dir() and not member.flag_bits&1
                    and stat.S_IFMT(mode) in (0,stat.S_IFREG) and member.filename not in files,
                    'image artifact aliases, encrypted or duplicate members are unavailable')
            contracts.relative_file(member.filename)
            require(0<member.file_size<=contracts.MAX_LAYOUT_BYTES,'image artifact member exceeds its transfer bound')
            total+=member.file_size
            require(total<=contracts.MAX_LAYOUT_BYTES,'image artifact expanded population exceeds its transfer bound')
            api.reserve_expansion(member.file_size)
            with bundle.open(member) as stream:body=stream.read(member.file_size+1)
            require(len(body)==member.file_size,'image artifact member is truncated')
            target=output/member.filename;target.parent.mkdir(parents=True,exist_ok=True)
            with target.open('xb') as stream:stream.write(body)
            files[member.filename]=body
    (output.parent/(output.name+'-metadata.json')).write_bytes(evidence.canonical(meta))
    return {'metadata':meta,'files':files,'paths':{name:output/name for name in files},'zip_sha256':meta['digest'][7:]}


def current_source(api, request):
    owned=contracts.profile(request['repository'],request['repository_id'],request['owner_id'])
    meta=api.request('');head=api.request('/commits/main')
    require(meta.get('full_name')==request['repository'] and type(meta.get('id')) is int
            and meta['id']==owned['repository_id'] and type(meta.get('owner',{}).get('id')) is int
            and meta['owner']['id']==owned['owner_id'] and meta.get('default_branch')=='main'
            and meta.get('visibility')=='public' and head.get('sha')==request['source_revision'],
            'image source is not the current owning public GitHub main')
    return {'metadata':meta,'commit':head}
