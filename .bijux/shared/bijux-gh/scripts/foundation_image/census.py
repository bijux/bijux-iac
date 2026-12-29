"""Finite own-repository source inputs supporting independently checked origins."""
import hashlib
from pathlib import Path

from . import contracts

BUILD_INPUTS = ('builder.py', 'builder.lock.json', 'local_image.py')

def paths(repository,tree_paths):
    contracts.profile(repository)
    shared='shared' if repository=='bijux/bijux-std' else '.bijux/shared'
    prefixes=(shared+'/bijux-gh/scripts/foundation_image/',shared+'/bijux-gh/scripts/archive_release/',
              shared+'/bijux-checks/consumer/',shared+'/bijux-ci/bijux_ci/')
    fixed={'.github/workflows/release-foundation-image.yml','.github/standards/repo-config.manifest.json',
           shared+'/shared-dir-sha256.txt',shared+'/bijux-gh/ci/native.py',
           shared+'/bijux-gh/scripts/publication_admission.py',shared+'/bijux-checks/bijux-std.py',
           *(shared+'/bijux-ci/bijux_ci/runtime/'+p for p in ('__init__.py','bootstrap.py','toolchain.py','supply.lock.json'))}
    fixed.update(shared+'/bijux-gh/scripts/foundation_image/'+name for name in BUILD_INPUTS)
    if repository=='bijux/bijux-std':
        prefixes+=('images/standards/',)
        fixed|={'LICENSE','NOTICE'}
    else:
        prefixes+=('scripts/consumer/','images/consumer/')
        fixed|={'LICENSE','scripts/__init__.py','scripts/images/consumer_manifest.py','scripts/github/protection.py',
                '.github/standards/bijux-std.sha'}
    known=set(tree_paths)
    if not fixed<=known or any(not any(name.startswith(prefix) for name in known) for prefix in prefixes):
        raise ValueError('accepted image source omits a declared input or source domain')
    selected=sorted(fixed|{name for name in known if name.startswith(prefixes)})
    if len(selected)>4096:
        raise ValueError('image source-input population exceeds its finite bound')
    for name in selected:contracts.relative_file(name)
    return selected


def observe(root,repository,revision,*,git,capture):
    contracts.revision(revision);root=Path(root).absolute()
    if git(root,'rev-parse','HEAD').decode().strip()!=revision:
        raise ValueError('image source census does not identify its actual checkout')
    records={}
    for raw in git(root,'ls-tree','-rz','--full-tree',revision).split(b'\0'):
        if not raw:continue
        metadata,name=raw.split(b'\t',1);mode,kind,identity=metadata.decode().split()
        records[name.decode()]={'mode':mode,'kind':kind,'identity':identity}
    selected=paths(repository,records);result={}
    for name in selected:
        row=records[name]
        if row['kind']!='blob' or row['mode'] not in {'100644','100755'}:
            raise ValueError('image source census refuses aliases and non-file Git inputs')
        body,_=capture(root/name)
        blob=b'blob '+str(len(body)).encode()+b'\0'+body
        if hashlib.sha1(blob).hexdigest()!=row['identity']:
            raise ValueError('image source input differs from its independently selected Git blob')
        result[name]=hashlib.sha256(body).hexdigest()
    return {'schema_version':1,'source_revision':revision,'files':result}
