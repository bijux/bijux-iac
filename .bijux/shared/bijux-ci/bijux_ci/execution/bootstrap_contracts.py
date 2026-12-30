"""Prepare isolated standards contract and OpenAPI environments on locked Python."""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
from ..contracts.discovery import require
from ..runtime.bootstrap import verify_installed
ROOT=Path(__file__).resolve().parents[4]


def run_command(argv,root,environment,receipt,*,capture=False):
    result=subprocess.run(argv,cwd=root,env=environment,text=True,check=True,
                          stdout=subprocess.PIPE if capture else None)
    receipt.setdefault('commands',[]).append({'argv':argv,'exit_code':result.returncode})
    return result.stdout if capture else None


def bootstrap_contracts_openapi(root, environment, receipt, standalone_python):
    directory = root / 'artifacts/ci/contracts/openapi'
    require(not directory.exists() and not directory.is_symlink(),
            'Preserve an existing OpenAPI runtime; contract jobs require a fresh artifact tree')
    require(not any(path.is_symlink() for path in directory.parents)
            and directory.resolve().is_relative_to((root / 'artifacts').resolve()),
            'OpenAPI runtime must remain under ordinary repository artifacts')
    lock = root / 'shared/bijux-ci/bijux_ci/runtime/openapi-requirements.lock'
    locked = dict(re.findall(r'^([a-z0-9-]+)==([^\s;\\]+)',lock.read_text(),re.MULTILINE))
    require(locked.get('prance') == '26.7.19.0' and locked.get('openapi-spec-validator') == '0.7.2'
            and locked.get('pyyaml') == '6.0.3', 'OpenAPI runtime requires its exact qualified validator lock')
    run_command([str(standalone_python),'-m','venv','--without-pip',str(directory)],root,environment,receipt)
    python = directory / 'bin/python'
    run_command(['uv','pip','install','--no-config','--index-url','https://pypi.org/simple',
                 '--require-hashes','--only-binary=:all:','--python',str(python),
                 '--requirement',str(lock)],root,environment,receipt)
    code = ('import importlib.metadata as m,json,re,sys,prance,openapi_spec_validator,yaml; '
            'print(json.dumps(dict(version=list(sys.version_info[:3]),implementation=sys.implementation.name, '
            'executable=sys.executable,prefix=sys.prefix,base_prefix=sys.base_prefix, '
            'packages={re.sub("[-_.]+","-",d.metadata["Name"]).lower():dict(version=d.version, '
            'location=str(d.locate_file(""))) for d in m.distributions()}, '
            'modules={v.__name__:v.__file__ for v in (prance,openapi_spec_validator,yaml)})))')
    actual = json.loads(run_command([str(python),'-B','-I','-c',code],root,environment,receipt,capture=True))
    require(actual.get('version') == [3,14,4] and actual.get('implementation') == 'cpython'
            and Path(actual['executable']).absolute() == python.absolute()
            and Path(actual['prefix']).resolve() == directory.resolve()
            and Path(actual['base_prefix']).resolve() == Path(receipt['runtimes']['standalone_python']['prefix']).resolve()
            and python.resolve().is_relative_to((root / 'artifacts').resolve()),
            'OpenAPI runtime requires the owned standalone CPython 3.14.4 interpreter')
    packages, modules = actual.get('packages',{}), actual.get('modules',{})
    require({name:row.get('version') for name,row in packages.items()} == locked
            and all(Path(row['location']).resolve().is_relative_to(directory.resolve()) for row in packages.values())
            and set(modules) == {'prance','openapi_spec_validator','yaml'}
            and all(Path(path).resolve().is_relative_to(directory.resolve()) for path in modules.values()),
            'OpenAPI packages differ from their exact lock or escaped their owned runtime')
    executables = {}
    for name in ('prance','openapi-spec-validator'):
        executable = python.parent / name
        require(executable.is_file() and not executable.is_symlink() and os.access(executable,os.X_OK),
                'OpenAPI runtime requires its owned executable: ' + name)
        executables[name] = {'path':str(executable), 'sha256':hashlib.sha256(executable.read_bytes()).hexdigest()}
    receipt['runtimes']['contracts_openapi'] = {**actual, 'executables':executables,
        'resolved_executable':str(python.resolve()),
        'executable_sha256':hashlib.sha256(python.resolve().read_bytes()).hexdigest(),
        'lock_sha256':hashlib.sha256(lock.read_bytes()).hexdigest(), 'lock_path':str(lock.relative_to(root))}
    environment['PATH'] = str(python.parent) + os.pathsep + environment['PATH']


def install_contract_environment(root, environment, receipt, standalone_python, directory, runner):
    lock = root / 'shared/bijux-ci/bijux_ci/contracts/requirements.lock'
    require(lock.is_file() and not lock.is_symlink(), 'Standards contract lock is unavailable')
    require(not directory.exists() and not directory.is_symlink(), 'Contract environment already exists and must be preserved')
    version=runner(['uv','--version'],root,environment,receipt,capture=True).strip()
    require(re.fullmatch(r'uv 0\.11\.17(?:\s.*)?',version) is not None, 'Contract environment requires the locked uv version')
    cache=root/'artifacts/ci/contracts/cache';scratch=root/'artifacts/ci/contracts/scratch'
    cache.mkdir(parents=True,exist_ok=True);scratch.mkdir(parents=True,exist_ok=True)
    child=dict(environment,UV_CACHE_DIR=str(cache),TMPDIR=str(scratch),PYTHONDONTWRITEBYTECODE='1')
    runner([str(standalone_python),'-B','-m','venv','--without-pip',str(directory)],root,child,receipt)
    python = directory / 'bin/python'
    runner(['uv','pip','sync','--python',str(python),'--require-hashes','--link-mode','copy',str(lock)],root,child,receipt)
    require(python.is_file() and python.resolve().is_relative_to((root / 'artifacts').resolve()),
            'Contract interpreter must belong to its artifact-owned standalone recipe')
    code = ('import inspect,json,sys,tarfile,yaml; print(json.dumps(dict(version=list(sys.version_info[:3]), '
            'implementation=sys.implementation.name, executable=sys.executable, prefix=sys.prefix, '
            'base_prefix=sys.base_prefix, yaml_version=yaml.__version__, yaml_file=yaml.__file__, '
            'data_filter=callable(getattr(tarfile,"data_filter",None)) and '
            '"filter" in inspect.signature(tarfile.TarFile.extractall).parameters)))')
    actual = json.loads(runner([str(python),'-B','-I','-c',code],root,environment,receipt,capture=True))
    require(actual.get('version') == [3,14,4] and actual.get('implementation') == 'cpython'
            and actual.get('data_filter') is True,
            'Contract tests require exact CPython 3.14.4 with the safe tar data filter')
    require(Path(actual['executable']).absolute() == python.absolute()
            and Path(actual['prefix']).resolve() == directory.resolve()
            and Path(actual['base_prefix']).resolve() == Path(receipt['runtimes']['standalone_python']['prefix']).resolve()
            and Path(actual['base_prefix']).resolve() != directory.resolve()
            and Path(actual['yaml_file']).resolve().is_relative_to(directory.resolve()),
            'Contract Python or PyYAML escaped its owned verification environment')
    receipt['runtimes']['contracts_python'] = {**actual,
        'resolved_executable':str(python.resolve()),
        'executable_sha256':hashlib.sha256(python.resolve().read_bytes()).hexdigest(),
        'lock_sha256':hashlib.sha256(lock.read_bytes()).hexdigest()}
    return python


def bootstrap_contracts_python(root, environment, receipt, standalone_python):
    directory = root / 'artifacts/ci/contracts/python'
    python = install_contract_environment(root, environment, receipt, standalone_python, directory, run_command)
    bootstrap_contracts_openapi(root, environment, receipt, standalone_python)
    environment['PATH'] = str(python.parent) + os.pathsep + environment['PATH']
    return python

def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--root',type=Path,default=ROOT);args=parser.parse_args()
    root=args.root.resolve();runtime=json.loads((root/'artifacts/ci/runtime/installed.json').read_bytes())
    verify_installed(root,runtime);standalone=Path(runtime['tools']['python']['executable'])
    base=json.loads(subprocess.check_output([str(standalone),'-B','-I','-c','import json,sys;print(json.dumps(dict(prefix=sys.prefix)))'],text=True))
    receipt={'schema_version':1,'commands':[],'runtimes':{'standalone_python':base}}
    environment={key:value for key,value in os.environ.items() if key not in {'GH_TOKEN','GITHUB_TOKEN','ACTIONS_RUNTIME_TOKEN','ACTIONS_ID_TOKEN_REQUEST_TOKEN'}}
    bootstrap_contracts_python(root,environment,receipt,standalone)
    target=root/'artifacts/ci/runtime/contracts.json'
    with target.open('x') as stream:stream.write(json.dumps(receipt,indent=2)+'\n')
    with open(os.environ['GITHUB_PATH'],'a') as stream:
        stream.write(str(root/'artifacts/ci/contracts/openapi/bin')+'\n'+str(root/'artifacts/ci/contracts/python/bin')+'\n')


if __name__=='__main__':main()
