"""Execute five concrete validation duties with exact nonprivileged receipts."""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path
import subprocess
import time
from scripts.execution.application import input_digests
from scripts.inventory.repositories import ROOT
from scripts.standards.runtime import neutral_runtime
from scripts.standards.source import clean_checkout, require
from scripts.terraform import installer
from scripts.validation.github.contracts import DUTIES, COMMANDS, PUBLIC_READ_AUTHENTICATION
from scripts.validation.github import identity, planning, receipts



def environment(root,runtime):
    home=Path(root)/'artifacts/validation/home'
    require(not any(path.is_symlink() for path in (home,*home.parents)), 'Validation HOME must be ordinary')
    home.mkdir(parents=True,exist_ok=True)
    paths=[str(Path(root)/'artifacts/tools'),*(str(Path(row['executable']).parent) for row in runtime['tools'].values()),'/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin']
    result={'PATH':os.pathsep.join(paths),'HOME':str(home),'LANG':'C','LC_ALL':'C','TF_IN_AUTOMATION':'true','TF_INPUT':'false',
            'PYTHONDONTWRITEBYTECODE':'1','PYTHONPYCACHEPREFIX':str(Path(root)/'artifacts/python/pycache'),
            'TF_CLI_CONFIG_FILE':os.devnull,'CHECKPOINT_DISABLE':'1'}
    result.update(runtime['tools']['ruby']['environment'])
    return result


def command(argv,folder,child,execute=subprocess.run):
    index=len(list(folder.glob('*.stdout.log')));stdout=folder/(str(index)+'.stdout.log');stderr=folder/(str(index)+'.stderr.log')
    started=time.monotonic()
    with stdout.open('xb') as out,stderr.open('xb') as err:
        result=execute(argv,cwd=ROOT,env=child,stdout=out,stderr=err,timeout=900)
    return {'argv':argv,'returncode':result.returncode,'seconds':time.monotonic()-started,
            'stdout_sha256':hashlib.sha256(stdout.read_bytes()).hexdigest(),'stderr_sha256':hashlib.sha256(stderr.read_bytes()).hexdigest()}


def run(duty,environ,*,observe=identity.observe,execute=subprocess.run,runtime=None,plan=planning.run):
    require(duty in DUTIES,'Unknown infrastructure duty')
    native=observe(ROOT,environ,DUTIES[duty]);initial=input_digests();require(initial,'Empty plan or duty input population')
    value={'schema':1,'duty':duty,'status':'failed','native':native,'input_digests':initial,'commands':[],
           'application_ready':False,'remote_writes':False}
    folder=ROOT/'artifacts/validation/duties'/duty;folder.mkdir(parents=True,exist_ok=True)
    path=folder/(duty+'.json')
    try:
        record=neutral_runtime(ROOT) if runtime is None else runtime;child=environment(ROOT,record)
        if duty in {'terraform-format','terraform-validate','plan'}:
            binary=installer.install(ROOT,installer.load_release(),installer.platform_identity())
            value['terraform']=json.loads((binary.parent/'terraform-installation.json').read_text())
        if duty=='plan':
            logs=folder/'logs';logs.mkdir(exist_ok=True)
            def launch(argv,**keywords):
                result=command(COMMANDS[duty][0],logs,keywords['env'],execute);value['commands'].append(result)
                if result['returncode']:raise subprocess.CalledProcessError(result['returncode'],argv)
            value['plan']=plan(native,child,execute=launch,runtime=record,
                               native_token=environ.get('BIJUX_NATIVE_READ_TOKEN'))
        else:
            for argv in COMMANDS[duty]:
                result=command(argv,folder,child,execute);value['commands'].append(result)
                require(result['returncode']==0,'Required infrastructure command failed')
        require(input_digests()==initial and observe(ROOT,environ,DUTIES[duty])==native,
                'Duty source inputs or native ownership changed during execution')
        clean_checkout(ROOT,native['tested_source']['revision'])
        value['status']='passed';receipts.validate(value,duty,native,authentication=PUBLIC_READ_AUTHENTICATION)
    except Exception as error:
        value.update(status='failed',error_type=type(error).__name__)
        path.write_text(json.dumps(value,indent=2)+'\n')
        raise ValueError('Infrastructure duty failed; sanitized receipt retained') from None
    path.write_text(json.dumps(value,indent=2)+'\n')
    return value
