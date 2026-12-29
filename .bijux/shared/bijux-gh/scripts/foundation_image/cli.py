#!/usr/bin/env python3
"""Execute the source-owned foundation image workflow; candidates never publish."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys

if not __package__:
    shared=Path(__file__).resolve().parents[3]
    sys.path[:0]=[str(shared/'bijux-checks'),str(shared/'bijux-ci'),str(shared/'bijux-gh/scripts')]

from foundation_image import assembly,build,census,contracts,controller,evidence,layout,mapping_recovery,provider
from foundation_image.source import captured

WORK=Path('artifacts/foundation-images/work')


def require(condition,message):
    if not condition:raise ValueError(message)


def source_root():
    root=Path.cwd().absolute();shared=Path(__file__).absolute().parents[3]
    require(shared in (root/'shared',root/'.bijux/shared'),
            'foundation commands must execute from their owning verified repository root')
    return root,shared


def load_request(path):
    body,_=captured(Path(path).absolute());value=evidence.decode(body)
    contracts.request_identity(value)
    return value


def producer(request,environment):
    run=environment.get('GITHUB_RUN_ID','');attempt=environment.get('GITHUB_RUN_ATTEMPT','')
    run=contracts.positive_string(run,'actual run');attempt=contracts.positive_string(attempt,'actual attempt')
    value={'kind':'github-actions','repository':request['repository'],'repository_id':request['repository_id'],
        'owner_id':request['owner_id'],'source_revision':request['source_revision'],
        'workflow':'.github/workflows/release-foundation-image.yml','revision':request['source_revision'],
        'run_id':run,'attempt':attempt,'app_id':15368,'event':environment.get('GITHUB_EVENT_NAME'),
        'ref':environment.get('GITHUB_REF')}
    return evidence.producer(value,{**request,'operation':'candidate'})


def prepare(environment):
    root,shared=source_root();request=controller.request(environment)
    code_request=mapping_recovery.code_request(request)
    before=build.admit_source(root,code_request)
    api=provider.reader(shared,request['repository'],environment.get('GH_TOKEN',''))
    source=provider.current_source(api,code_request)
    output=layout.fresh_directory(root/WORK)
    home=output/'home';home.mkdir()
    child={key:value for key,value in environment.items() if key in {'PATH','LANG','LC_ALL'}}
    child.update(HOME=str(home),PYTHONDONTWRITEBYTECODE='1')
    raw,_,status=build.run_bounded(contracts.profile(request['repository'])['source_version'],cwd=root,env=child,timeout=60)
    value=evidence.decode(raw)
    require(status==0 and value.get('version')==request['version'],
            'requested image version differs from the actual owning source CLI')
    require(build.admit_source(root,code_request)==before and provider.current_source(api,code_request)==source,
            'current accepted image source changed before request preparation completed')
    (output/'request.json').write_bytes(evidence.canonical(request))
    (output/'source_version.json').write_bytes(raw)
    return {'schema_version':1,'status':'prepared','request':request,'publication_authorized':False}


def signing_input(role):
    require(role=='candidate','candidate signing input has an unsupported role')
    root,shared=source_root();request=load_request(root/WORK/'request.json')
    require(request['operation']=='candidate','candidate signer cannot accept promotion inputs')
    build.admit_source(root,request)
    directory=root/WORK/'evidence'
    expected={'candidate.json','context.tar','graph.json','qualification.json','source_version.json','sbom.json','provenance.json'}
    require(directory.is_dir() and {p.name for p in directory.iterdir()}==expected,
            'candidate artifact does not have its exact seven-file population')
    value=evidence.decode(captured(directory/'candidate.json')[0])
    files={}
    for key,row in value['artifacts'].items():
        contracts.relative_file(row['path'])
        require('/' not in row['path'],'candidate signer requires fixed flat artifact names')
        path=directory/row['path'];info=path.lstat()
        require(not path.is_symlink() and path.is_file() and info.st_nlink==1 and 0<info.st_size<=contracts.MAX_LAYOUT_BYTES,
                'candidate signing artifact is unavailable or oversized')
        with path.open('rb') as stream:body=stream.read(contracts.MAX_LAYOUT_BYTES+1)
        files[key]=body
    evidence.candidate(value,request=request,expected_producer=producer(request,dict(os.environ)),files=files)
    output=layout.fresh_directory(root/WORK/'origin')
    (output/'candidate.json').write_bytes(evidence.canonical(value))
    source=census.observe(root,request['repository'],request['source_revision'],git=controller.git,capture=captured)
    (output/'source-inputs.json').write_bytes(evidence.canonical(source))
    return {'schema_version':1,'status':'ready-for-maintained-attestation','subject_sha256':evidence.sha256(evidence.canonical(value)),
            'producer_authentication':'actual maintained verification required after native completion'}


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__);commands=parser.add_subparsers(dest='command',required=True)
    commands.add_parser('prepare')
    platform=commands.add_parser('build');platform.add_argument('--platform',choices=contracts.PLATFORMS,required=True)
    platform.add_argument('--request',type=Path,required=True);platform.add_argument('--output',type=Path,required=True)
    combine=commands.add_parser('assemble');combine.add_argument('--request',type=Path,required=True)
    combine.add_argument('--amd64',type=Path,required=True);combine.add_argument('--arm64',type=Path,required=True)
    sign=commands.add_parser('signing-input');sign.add_argument('--role',choices=['candidate'],required=True)
    for name in ('promotion-admission','promote','verify-release','publish-mapping'):commands.add_parser(name)
    args=parser.parse_args(argv)
    try:
        root,_=source_root()
        if args.command=='prepare':result=prepare(dict(os.environ))
        elif args.command=='build':result=build.build_platform(root,load_request(args.request),args.platform,args.output)
        elif args.command=='assemble':
            request=load_request(args.request)
            result=assembly.assemble(request,{'linux/amd64':args.amd64,'linux/arm64':args.arm64},root/WORK/'assembled',
                                     producer=producer(request,dict(os.environ)))
        elif args.command=='signing-input':result=signing_input(args.role)
        else:
            from foundation_image import release
            result=release.execute(args.command,root,Path(__file__).absolute().parents[3],dict(os.environ))
        print(evidence.canonical(result).decode(),end='');return 0
    except (ValueError,OSError,UnicodeError) as error:
        print(evidence.canonical({'schema_version':1,'status':'blocked','error':str(error),'retry_authorized':False}).decode(),end='')
        return 2


if __name__=='__main__':
    raise SystemExit(main())
