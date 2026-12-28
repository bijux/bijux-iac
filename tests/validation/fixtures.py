"""Physical tested checkout and explicit provider-shaped execution fixtures."""
from pathlib import Path
import subprocess
from types import SimpleNamespace
from unittest.mock import patch
from scripts.inventory.repositories import ROOT
from scripts.standards.ci import load_ci


def modules():
    with patch('scripts.standards.ci.acquire_std_source',return_value=ROOT/'.bijux'):
        return load_ci(ROOT)


def checkout(root):
    root.mkdir();subprocess.run(['git','init','--quiet',str(root)],check=True)
    for key,value in [('user.name','Bijux validation fixture'),('user.email','validation@example.invalid'),('remote.origin.url','https://github.com/bijux/bijux-iac.git')]:
        subprocess.run(['git','-C',str(root),'config',key,value],check=True)
    (root/'.gitignore').write_text('artifacts/\n');(root/'README.md').write_text('controlled source\n')
    subprocess.run(['git','-C',str(root),'add','--','.gitignore','README.md'],check=True)
    subprocess.run(['git','-C',str(root),'commit','--quiet','-m','test(validation): bind physical source fixture'],check=True)
    return subprocess.check_output(['git','-C',str(root),'rev-parse','HEAD'],text=True).strip()


def frame(name='iac / contracts',event='pull_request'):
    repository={'id':1513781654,'full_name':'bijux/bijux-iac-qualification','owner':{'id':222414480},'default_branch':'main'}
    run={'id':9,'run_attempt':1,'workflow_id':7,'check_suite_id':5,'head_sha':'b'*40,'event':event,
         'path':'.github/workflows/github-governance-plan.yml','repository':repository,'actor':{'id':222414480},'head_branch':'main'}
    job={'id':11,'name':name,'run_id':9,'run_attempt':1,'head_sha':'b'*40,'check_run_url':'https://api.github.com/repos/bijux/bijux-iac-qualification/check-runs/12',
         'status':'in_progress','conclusion':None,'created_at':'2026-12-01T00:00:00Z','started_at':'2026-12-01T00:00:01Z','completed_at':None}
    check={'id':12,'name':name,'head_sha':'b'*40,'url':job['check_run_url'],'check_suite':{'id':5},'app':{'id':15368,'slug':'github-actions'},'status':'in_progress','conclusion':None}
    return dict(repository=repository,run=run,attempt={**run,'run_started_at':'2026-12-01T00:00:00Z'},jobs=dict(total_count=1,jobs=[job]),checks=dict(total_count=1,check_runs=[check]))
