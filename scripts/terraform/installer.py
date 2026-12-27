"""Install only repository-reviewed Terraform archive and executable identities."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import platform
import re
import stat
import subprocess
import tempfile
import urllib.request
import zipfile

ROOT=Path(__file__).resolve().parents[2]
RELEASE=Path(__file__).with_name('cli-release.json')
VERSION='1.16.5'
BASE_URL='https://releases.hashicorp.com/terraform/'+VERSION
CHECKSUM_URL=BASE_URL+'/terraform_'+VERSION+'_SHA256SUMS'
SUPPORTED_PLATFORMS={'linux_amd64','linux_arm64','darwin_arm64'}
MAX_ARCHIVE_BYTES=64*1024*1024
MAX_EXECUTABLE_BYTES=256*1024*1024


def require(condition,message):
    if not condition:raise ValueError(message)


def ordinary(path):
    require(not any(item.is_symlink() for item in (path,*path.parents)),
            'Terraform paths must be ordinary without aliases')


def unique(pairs):
    result={}
    for key,value in pairs:
        require(key not in result,'Duplicate Terraform identity metadata key');result[key]=value
    return result


def validate_release(value):
    require(isinstance(value,dict) and set(value)=={'schema_version','version','checksum_manifest_url','checksum_manifest_sha256','platforms'}
            and type(value['schema_version']) is int and value['schema_version']==1 and value['version']==VERSION
            and value['checksum_manifest_url']==CHECKSUM_URL and isinstance(value['platforms'],dict)
            and set(value['platforms'])==SUPPORTED_PLATFORMS,'Complete reviewed Terraform release metadata is required')
    digest=lambda value:isinstance(value,str) and re.fullmatch('[a-f0-9]{64}',value) is not None
    require(digest(value['checksum_manifest_sha256']),'Reviewed Terraform manifest digest is required')
    for row in value['platforms'].values():
        require(isinstance(row,dict) and set(row)=={'archive_sha256','executable_sha256'}
                and all(digest(item) for item in row.values()),'Reviewed Terraform platform digests are required')
    return value


def load_release(path=RELEASE):
    ordinary(path);require(path.stat().st_size<=16*1024,'Terraform release metadata is unbounded')
    return validate_release(json.loads(path.read_bytes(),object_pairs_hook=unique))


def platform_identity(system=None,machine=None):
    identity={( 'Linux','x86_64'):'linux_amd64',('Linux','aarch64'):'linux_arm64',('Darwin','arm64'):'darwin_arm64'}
    target=identity.get((system or platform.system(),machine or platform.machine()))
    require(target in SUPPORTED_PLATFORMS,'Unsupported Terraform validation platform')
    return target


def digest(path,maximum):
    ordinary(path);require(path.is_file() and 0<path.stat().st_size<=maximum,'Bounded ordinary Terraform cache file is required')
    value=hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda:stream.read(1024*1024),b''):value.update(block)
    return value.hexdigest()


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*arguments,**keywords):return None


def download(url,path):
    require(url.startswith(BASE_URL+'/terraform_'+VERSION+'_') and url.endswith('.zip'),
            'Only the selected official Terraform archive may be downloaded')
    opener=urllib.request.build_opener(NoRedirect())
    with opener.open(urllib.request.Request(url,headers={'User-Agent':'bijux-terraform-installer'}),timeout=60) as response:
        require(response.status==200,'Terraform archive download is unavailable')
        size=0
        with path.open('xb') as stream:
            while block:=response.read(1024*1024):
                size+=len(block);require(size<=MAX_ARCHIVE_BYTES,'Terraform archive download exceeds its limit');stream.write(block)


def executable_bytes(archive,expected):
    # The complete archive digest is checked before invoking any ZIP parser.
    require(digest(archive,MAX_ARCHIVE_BYTES)==expected['archive_sha256'],'Terraform archive digest differs from reviewed release')
    with zipfile.ZipFile(archive) as source:
        rows=source.infolist()
        require(len(rows)==2 and {row.filename for row in rows}=={'terraform','LICENSE.txt'},
                'Terraform archive member population differs from reviewed layout')
        for row in rows:
            require(not row.flag_bits&1 and row.compress_type in {zipfile.ZIP_STORED,zipfile.ZIP_DEFLATED}
                    and stat.S_IFMT(row.external_attr>>16) in {0,stat.S_IFREG},'Terraform archive requires ordinary supported members')
            require(0<row.file_size<=(MAX_EXECUTABLE_BYTES if row.filename=='terraform' else 1024*1024),
                    'Terraform archive member exceeds its limit')
        body=source.read('terraform')
    require(hashlib.sha256(body).hexdigest()==expected['executable_sha256'],
            'Terraform executable digest differs from reviewed release')
    return body


def runtime_identity(executable):
    environment={key:value for key,value in os.environ.items() if not key.startswith('TF_')}
    environment['CHECKPOINT_DISABLE']='1'
    return json.loads(subprocess.check_output([str(executable),'version','-json'],env=environment,text=True,timeout=30))


def install(root,release,target,*,fetch=download,execute=runtime_identity):
    validate_release(release);require(target in SUPPORTED_PLATFORMS,'Unsupported Terraform validation platform')
    tools=root/'artifacts/tools';ordinary(tools);tools.mkdir(parents=True,exist_ok=True)
    selected=release['platforms'][target]
    archive=tools/f'terraform_{VERSION}_{target}.zip';executable=tools/'terraform';receipt=tools/'terraform-installation.json'
    identity=dict(schema_version=1,version=VERSION,platform=target,**selected,
        release_sha256=hashlib.sha256(json.dumps(release,sort_keys=True,separators=(',',':')).encode()).hexdigest())
    ordinary(archive);ordinary(executable);ordinary(receipt)
    if receipt.exists():
        require(receipt.is_file() and receipt.stat().st_size<=16*1024
                and json.loads(receipt.read_bytes(),object_pairs_hook=unique)==identity,
                'Cached Terraform installation identity differs from reviewed release; quarantine it before recovery')
    if archive.exists():
        require(digest(archive,MAX_ARCHIVE_BYTES)==selected['archive_sha256'],
                'Cached Terraform archive digest differs from reviewed release; quarantine it before recovery')
    if executable.exists():
        require(digest(executable,MAX_EXECUTABLE_BYTES)==selected['executable_sha256'],
                'Cached Terraform executable digest differs from reviewed release; quarantine it before recovery')
    else:
        with tempfile.TemporaryDirectory(prefix='terraform-install-',dir=tools) as directory:
            staging=Path(directory);source=archive
            if not archive.exists():
                source=staging/archive.name;fetch(BASE_URL+'/'+archive.name,source)
            body=executable_bytes(source,selected)
            staged=staging/'terraform';staged.write_bytes(body);staged.chmod(0o755)
            if source!=archive:os.replace(source,archive)
            os.replace(staged,executable)
    # Cached executable bytes are verified on every invocation; receipts never
    # substitute for the repository-reviewed digest or permit another platform.
    require(digest(executable,MAX_EXECUTABLE_BYTES)==selected['executable_sha256'],
            'Terraform executable identity changed before execution')
    result=execute(executable)
    require(isinstance(result,dict) and result.get('terraform_version')==VERSION and result.get('platform')==target,
            'Terraform runtime identity differs from reviewed version/platform')
    with tempfile.TemporaryDirectory(prefix='terraform-receipt-',dir=tools) as directory:
        staged=Path(directory)/receipt.name;staged.write_text(json.dumps(identity,indent=2)+'\n');os.replace(staged,receipt)
    return executable


def main():
    try:
        executable=install(ROOT,load_release(),platform_identity())
    except (OSError,ValueError,zipfile.BadZipFile,subprocess.SubprocessError) as error:
        raise SystemExit('Terraform installation refused: '+str(error)) from None
    print('Verified Terraform '+VERSION+' '+platform_identity()+': '+str(executable))


if __name__=='__main__':main()
