"""Bootstrap exact neutral tools from immutable base and hash-locked public supply."""
from __future__ import annotations
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import tarfile
import time
import urllib.parse
import urllib.request

from ..contracts.discovery import require
from .toolchain import NODE_VERSION,UV_VERSION,PLAYWRIGHT_BASE_IMAGE

LOCK=Path(__file__).with_name('supply.lock.json')
ORIGINS={'github.com','release-assets.githubusercontent.com','objects.githubusercontent.com','nodejs.org','snapshot.ubuntu.com'}
MAX_ARCHIVE=256*1024*1024


def ordinary(path,root):
    path=Path(path).absolute();root=Path(root).absolute()
    require(path.is_relative_to(root) and all(not parent.is_symlink() for parent in (path,*path.parents)),
            'Runtime supply storage must remain under ordinary repository artifacts')
    return path


def read_lock(path=LOCK):
    require(path.is_file() and not path.is_symlink() and path.stat().st_size<=1024*1024,'Bounded ordinary runtime lock is required')
    def unique(pairs):
        result={}
        for key,value in pairs:
            require(key not in result,'Duplicate runtime supply key');result[key]=value
        return result
    lock=json.loads(path.read_bytes(),object_pairs_hook=unique)
    require(isinstance(lock,dict) and lock.get('schema_version')==1 and type(lock['schema_version']) is int
            and lock.get('platform')=='linux/amd64' and lock.get('base_image')==PLAYWRIGHT_BASE_IMAGE
            and all(re.fullmatch(r'[a-f0-9]{64}',lock.get(key,'')) for key in ('base_packages_sha256','installed_packages_sha256')),
            'Neutral runtime base identity differs')
    require(isinstance(lock.get('packages'),list) and 0<len(lock['packages'])<=64
            and isinstance(lock.get('tools'),dict) and set(lock['tools'])=={'node','uv','ruby','python'},'Complete bounded runtime supply is required')
    require({name:row.get('version') for name,row in lock['tools'].items()}==
            dict(node=NODE_VERSION,uv=UV_VERSION,ruby='3.3.12',python='3.14.4'),'Exact qualified tool versions are required')
    rows=lock['packages']+list(lock['tools'].values());seen=set()
    for row in rows:
        require(isinstance(row,dict) and isinstance(row.get('file'),str) and re.fullmatch(r'[A-Za-z0-9_.+~-]+',row['file'])
                and row['file'] not in seen and re.fullmatch(r'[a-f0-9]{64}',row.get('sha256','')),'Runtime member identity is invalid')
        seen.add(row['file'])
        parsed=urllib.parse.urlsplit(row.get('url',''))
        require(parsed.scheme=='https' and parsed.hostname in ORIGINS and parsed.hostname not in {'release-assets.githubusercontent.com','objects.githubusercontent.com'}
                and not parsed.username and not parsed.password and not parsed.query and not parsed.fragment and parsed.port is None,
                'Runtime member must use fixed public locked supply')
        if row in lock['packages']:
            require(row['url'].startswith('https://snapshot.ubuntu.com/ubuntu/'+lock['snapshot']+'/pool/')
                    and type(row.get('size')) is int and 0<row['size']<=MAX_ARCHIVE
                    and set(row.get('identity',{}))=={'Package','Version','Architecture'},'Locked system package identity is unavailable')
    require(all(re.fullmatch(r'[a-f0-9]{64}',row.get('executable_sha256','')) for row in lock['tools'].values()),
            'Locked runtime executable fingerprints are unavailable')
    return lock


class PublicRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,request,response,code,message,headers,newurl):
        parsed=urllib.parse.urlsplit(newurl)
        require(parsed.scheme=='https' and parsed.hostname in ORIGINS and not parsed.username and not parsed.password
                and parsed.port is None,'Runtime supply redirect left its fixed public origins')
        return super().redirect_request(request,response,code,message,headers,newurl)


def member(row,cache,*,offline=False):
    cache=Path(cache);target=ordinary(cache/row['file'],cache)
    if target.exists():
        require(target.is_file() and target.stat().st_nlink==1 and target.stat().st_size<=MAX_ARCHIVE
                and hashlib.sha256(target.read_bytes()).hexdigest()==row['sha256'],
                'Cached runtime bytes differ from locked supply; preserve poisoned cache')
        return target
    require(not offline,'Locked runtime member is absent from the offline cache')
    cache.mkdir(parents=True,exist_ok=True)
    opener=urllib.request.build_opener(PublicRedirect())
    with opener.open(urllib.request.Request(row['url'],headers={'User-Agent':'bijux-ci-runtime'}),timeout=30) as response:
        require(response.status==200,'Locked runtime download is unavailable')
        data=response.read(MAX_ARCHIVE+1)
    require(0<len(data)<=MAX_ARCHIVE and hashlib.sha256(data).hexdigest()==row['sha256']
            and ('size' not in row or len(data)==row['size']),'Downloaded runtime bytes differ from locked supply')
    with target.open('xb') as stream:stream.write(data)
    return target


def fetch(lock,cache,*,offline=False):
    rows=lock['packages']+list(lock['tools'].values())
    with ThreadPoolExecutor(max_workers=4) as workers:
        return list(workers.map(lambda row:member(row,cache,offline=offline),rows))


def package_inventory():
    value=subprocess.check_output(['dpkg-query','-W','-f=${Package}=${Version}\n'],text=True)
    return ''.join(row+'\n' for row in sorted(value.splitlines())).encode()



def expected_inventory(base,packages):
    rows=base.decode('utf-8').splitlines()
    require(all('=' in row for row in rows),'Native package inventory is malformed')
    values=dict(row.split('=',1) for row in rows)
    require(len(values)==len(rows),'Native package inventory contains duplicate members')
    for row in packages:values[row['identity']['Package']]=row['identity']['Version']
    return ('\n'.join(sorted(name+'='+version for name,version in values.items()))+'\n').encode()


def inventory_record(body):
    return {'sha256':hashlib.sha256(body).hexdigest(),'members':body.decode().splitlines()}


def tool_tree_digest(destination):
    rows=[]
    for path in sorted(destination.rglob('*')):
        name=path.relative_to(destination).as_posix()
        if path.is_symlink():
            require(path.resolve().is_relative_to(destination.resolve()),'Runtime library link escaped its owned tree')
            rows.append([name,'symlink',os.readlink(path)])
        elif path.is_dir():rows.append([name,'directory'])
        else:
            require(path.is_file() and path.stat().st_nlink==1,'Runtime tree contains an aliased or nonordinary member')
            rows.append([name,'file',hashlib.sha256(path.read_bytes()).hexdigest()])
        require(len(rows)<=100000,'Runtime tree member bound exceeded')
    return hashlib.sha256(json.dumps(sorted(rows),separators=(',',':')).encode()).hexdigest()


def tool_environment(name,destination,row):
    environment={key:value for key,value in os.environ.items()
                 if key in {'PATH','HOME','LANG','LC_ALL','TZ','TMPDIR','TMP','TEMP'}}
    environment['PYTHONDONTWRITEBYTECODE']='1'
    if name=='ruby':
        for key in ('library_paths','ruby_paths'):
            require(isinstance(row.get(key),list) and row[key] and all(isinstance(path,str)
                    and not Path(path).is_absolute() and '..' not in Path(path).parts for path in row[key]),
                    'Owned portable Ruby library paths are unavailable')
        environment['LD_LIBRARY_PATH']=os.pathsep.join(str(destination/path) for path in row['library_paths'])
        environment['RUBYLIB']=os.pathsep.join(str(destination/path) for path in row['ruby_paths'])
        environment['RUBYOPT']='--disable-gems'
    return environment

def install(root,*,offline=False,system=True):
    root=Path(root).absolute();artifacts=ordinary(root/'artifacts',root)
    lock=read_lock();started=time.monotonic()
    require(platform.system()=='Linux' and platform.machine() in {'x86_64','amd64'},'Neutral runtime requires qualified Linux amd64')
    cache=ordinary(artifacts/'ci/runtime/supply',artifacts)
    fetch(lock,cache,offline=offline)
    state=ordinary(artifacts/'ci/runtime/installed.json',artifacts)
    if system:
        require(not state.exists(),'Preserve an installed runtime; select a fresh candidate artifact tree')
        before_bytes=package_inventory();before=hashlib.sha256(before_bytes).hexdigest()
        diagnostics=ordinary(artifacts/'ci/runtime/package-inventories.json',artifacts)
        require(not diagnostics.exists(),'Preserve existing native runtime inventory diagnostics')
        expected_bytes=expected_inventory(before_bytes,lock['packages']) if before==lock['base_packages_sha256'] else before_bytes
        comparison={'schema_version':1,'before':inventory_record(before_bytes),
                    'expected_after':inventory_record(expected_bytes),
                    'accepted_base_sha256':lock['base_packages_sha256'],
                    'accepted_installed_sha256':lock['installed_packages_sha256']}
        diagnostics.parent.mkdir(parents=True,exist_ok=True)
        diagnostics.write_text(json.dumps(comparison,indent=2)+'\n')
        require(before in {lock['base_packages_sha256'],lock['installed_packages_sha256']},
                'Actual system package population differs from the immutable browser base')
        require(hashlib.sha256(expected_bytes).hexdigest()==lock['installed_packages_sha256'],
                'Frozen runtime inventory model differs from the complete accepted lock')
        packages=[str(cache/row['file']) for row in lock['packages']]
        if before==lock['base_packages_sha256']:
            subprocess.run(['dpkg','--unpack',*packages],check=True,env={**os.environ,'DEBIAN_FRONTEND':'noninteractive'})
            subprocess.run(['dpkg','--configure','--pending'],check=True,env={**os.environ,'DEBIAN_FRONTEND':'noninteractive'})
        after_bytes=package_inventory();comparison['observed_after']=inventory_record(after_bytes)
        before_map=dict(row.split('=',1) for row in expected_bytes.decode().splitlines())
        after_map=dict(row.split('=',1) for row in after_bytes.decode().splitlines())
        comparison['differences']={name:{'expected':before_map.get(name),'observed':after_map.get(name)}
            for name in sorted(set(before_map)|set(after_map)) if before_map.get(name)!=after_map.get(name)}
        diagnostics.write_text(json.dumps(comparison,indent=2)+'\n')
        require(hashlib.sha256(after_bytes).hexdigest()==lock['installed_packages_sha256'],
                'Installed system package population differs from its complete lock')
        for row in lock['packages']:
            identity=row['identity']
            version=subprocess.check_output(['dpkg-query','-W','-f=${Version}',identity['Package']],text=True)
            require(version==identity['Version'],'Installed system package differs from its exact lock')
    tools={}
    for name,row in lock['tools'].items():
        destination=ordinary(artifacts/'ci/tools'/name,artifacts)
        require(not destination.exists(),'Preserve an existing tool tree; caches do not establish acceptance')
        destination.mkdir(parents=True)
        with tarfile.open(cache/row['file']) as archive:
            require(len(archive.getmembers())<=100000,'Runtime archive member count exceeded')
            archive.extractall(destination,filter='data')
        executable=destination/row['executable']
        require(executable.is_file() and executable.resolve().is_relative_to(destination.resolve()),'Owned runtime executable is missing')
        require(hashlib.sha256(executable.resolve().read_bytes()).hexdigest()==row['executable_sha256'],
                'Installed runtime executable differs from its locked archive')
        environment=tool_environment(name,destination,row)
        if name=='ruby':require(tool_tree_digest(destination)==row['tree_sha256'],'Portable Ruby library or standard-library tree differs')
        actual=subprocess.check_output([str(executable),'--version'],text=True,env=environment).strip()
        require(row['version'] in actual.split()[1:2] or actual=='v'+row['version'],'Installed runtime version differs from exact supply')
        tools[name]={'executable':str(executable),'version':actual,
                     'executable_sha256':hashlib.sha256(executable.resolve().read_bytes()).hexdigest(),
                     'archive_sha256':row['sha256']}
        if name=='ruby':tools[name].update(tree_sha256=row['tree_sha256'],
            environment={key:environment[key] for key in ('LD_LIBRARY_PATH','RUBYLIB','RUBYOPT')})
    ruby=tools['ruby']['executable']
    subprocess.run([ruby,'-ryaml','-rjson','-e','abort "structural parser unavailable" unless YAML.respond_to?(:parse_stream) && YAML.respond_to?(:safe_load); puts JSON.generate(ruby:RUBY_VERSION,psych:Psych::VERSION)'],check=True,
        env=tool_environment('ruby',artifacts/'ci/tools/ruby',lock['tools']['ruby']))
    result={'schema_version':1,'status':'passed','platform':lock['platform'],'base_image':lock['base_image'],
            'supply_lock_sha256':hashlib.sha256(LOCK.read_bytes()).hexdigest(),'bootstrap_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            'system_packages_sha256':hashlib.sha256(package_inventory()).hexdigest(),'tools':tools,
            'setup_seconds':time.monotonic()-started,'cache_mode':'offline' if offline else 'verified-public-supply',
            'publication_authorization':False}
    state.parent.mkdir(parents=True,exist_ok=True)
    with state.open('x') as stream:stream.write(json.dumps(result,indent=2)+'\n')
    return result



def verify_installed(root,record):
    root=Path(root).absolute();lock=read_lock()
    require(isinstance(record,dict) and record.get('status')=='passed'
            and record.get('supply_lock_sha256')==hashlib.sha256(LOCK.read_bytes()).hexdigest()
            and record.get('bootstrap_sha256')==hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
            and record.get('base_image')==lock['base_image'] and record.get('platform')==lock['platform']
            and record.get('system_packages_sha256')==lock['installed_packages_sha256']
            and hashlib.sha256(package_inventory()).hexdigest()==lock['installed_packages_sha256'],
            'Runtime receipt recipe lock base or complete system population differs')
    require(isinstance(record.get('tools'),dict) and set(record['tools'])==set(lock['tools']),
            'Complete installed tool population is required')
    for name,row in lock['tools'].items():
        executable=ordinary(root/'artifacts/ci/tools'/name/row['executable'],root/'artifacts')
        actual=record['tools'][name]
        require(isinstance(actual,dict) and actual.get('executable')==str(executable)
                and actual.get('archive_sha256')==row['sha256']
                and actual.get('executable_sha256')==row['executable_sha256']
                and executable.is_file() and executable.resolve().is_relative_to((root/'artifacts').resolve())
                and hashlib.sha256(executable.resolve().read_bytes()).hexdigest()==row['executable_sha256'],
                'Installed tool executable or locked supply changed')
        if name=='ruby':
            destination=root/'artifacts/ci/tools/ruby'
            expected_environment=tool_environment(name,destination,row)
            require(actual.get('tree_sha256')==row['tree_sha256'] and tool_tree_digest(destination)==row['tree_sha256']
                    and actual.get('environment')=={key:expected_environment[key] for key in ('LD_LIBRARY_PATH','RUBYLIB','RUBYOPT')},
                    'Portable Ruby libraries or owned loader environment changed')
    return record


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--root',type=Path,required=True)
    parser.add_argument('--fetch-only',action='store_true');parser.add_argument('--offline',action='store_true');args=parser.parse_args()
    if args.fetch_only:
        fetch(read_lock(),ordinary(args.root/'artifacts/ci/runtime/supply',args.root.absolute()),offline=args.offline)
    else:install(args.root,offline=args.offline)


if __name__=='__main__':main()
