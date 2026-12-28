"""Read immutable public input bytes without checking out or executing source."""
from __future__ import annotations
import hashlib
import io
from pathlib import PurePosixPath
import re
import tarfile
import time
from urllib.request import Request
from scripts.execution.inputs import FILES,selected
from scripts.io.json import strict_json
from scripts.standards.source import commit_id,require
from scripts.validation.github.contracts import SOURCE, PUBLIC_READ_AUTHENTICATION

API='https://api.github.com/repos/bijux/bijux-iac'


def read(api,url,*,maximum=16*1024*1024,authentication='anonymous'):
    require(authentication in {'anonymous',PUBLIC_READ_AUTHENTICATION},'Unadmitted immutable public read authentication')
    require(url==API or re.fullmatch(re.escape(API)+r'/git/(?:commits/[a-f0-9]{40}|trees/[a-f0-9]{40}\?recursive=1)',url)
        or re.fullmatch(r'https://codeload.github.com/bijux/bijux-iac/tar.gz/[a-f0-9]{40}',url),
        'Immutable input read left fixed public source origins')
    api.reserve()
    headers={'Accept':'application/vnd.github+json','User-Agent':'bijux-infrastructure-source','Cache-Control':'no-cache'}
    if authentication != 'anonymous' and url.startswith(API):
        require(isinstance(api.token,str) and api.token,'Explicit native read-only source token is unavailable')
        headers['Authorization']='Bearer '+api.token
    with api.opener.open(Request(url,headers=headers),
        timeout=min(30,max(1,api.seconds-(time.monotonic()-api.started)))) as response:
        require(response.status==200 and response.geturl()==url,'Immutable public source input is unavailable')
        body=response.read(maximum+1)
    require(len(body)<=maximum,'Immutable source input response exceeds its bound');api.reserve_expansion(len(body))
    return body


def observe(api,revision,*,authentication='anonymous'):
    commit_id(revision);metadata=strict_json(read(api,API,authentication=authentication))
    require(metadata.get('id')==SOURCE['repository_id'] and type(metadata.get('id')) is int
        and metadata.get('full_name')==SOURCE['repository'] and metadata.get('owner',{}).get('id')==SOURCE['owner_id']
        and metadata.get('private') is False,'Immutable source repository ownership differs')
    commit=strict_json(read(api,API+'/git/commits/'+revision,authentication=authentication));tree_id=commit.get('tree',{}).get('sha')
    require(commit.get('sha')==revision and isinstance(tree_id,str) and re.fullmatch(r'[a-f0-9]{40}',tree_id), 'Immutable source commit is unavailable')
    tree=strict_json(read(api,API+'/git/trees/'+tree_id+'?recursive=1',authentication=authentication))
    require(tree.get('sha')==tree_id and tree.get('truncated') is False and isinstance(tree.get('tree'),list)
        and len(tree['tree'])<=20000,'Complete immutable input tree is unavailable')
    rows=tree['tree'];require(all(isinstance(row,dict) and isinstance(row.get('path'),str) for row in rows)
        and len({row['path'] for row in rows})==len(rows),'Immutable source tree path census differs')
    expected={row['path']:row for row in rows if selected(row['path']) and row.get('type')!='tree'}
    require(FILES<=set(expected) and 0<len(expected)<=2000 and all(row.get('type')=='blob' and row.get('mode') in {'100644','100755'}
        and isinstance(row.get('sha'),str) and re.fullmatch(r'[a-f0-9]{40}',row['sha']) for row in expected.values()), 'Complete ordinary source input population is required')
    return archive_inputs(api,read(api,'https://codeload.github.com/bijux/bijux-iac/tar.gz/'+revision,authentication=authentication),expected)


def archive_inputs(api,body,expected):
    found={};seen=set();prefix=None
    with tarfile.open(fileobj=io.BytesIO(body),mode='r|gz') as archive:
        for index,row in enumerate(archive):
            require(index<20000 and 0<=row.size<=16*1024*1024,'Source archive population or member exceeds its bound')
            path=PurePosixPath(row.name)
            require(not path.is_absolute() and '..' not in path.parts and '\\' not in row.name and path.parts,
                    'Source archive path is unsafe')
            if prefix is None:prefix=path.parts[0]
            require(path.parts[0]==prefix and row.name not in seen,'Source archive root or path is duplicated')
            seen.add(row.name);api.reserve_expansion(row.size)
            name='/'.join(path.parts[1:])
            if not name or row.isdir():continue
            if not selected(name):continue
            require(name in expected and row.isfile() and not row.issym() and not row.islnk(),
                    'Source archive differs from the complete ordinary Git input population')
            data=archive.extractfile(row).read(row.size+1)
            require(len(data)==row.size and hashlib.sha1(b'blob '+str(len(data)).encode()+b'\0'+data).hexdigest()==expected[name]['sha'],
                    'Immutable input bytes differ from independently read Git blob identity')
            found[name]=hashlib.sha256(data).hexdigest()
    require(set(found)==set(expected),'Source archive omitted complete execution inputs')
    return dict(sorted(found.items()))
