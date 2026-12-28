"""Compose the complete native infrastructure validation root from owned duties."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
from scripts.standards.runtime import BASE_IMAGE
from scripts.standards.source import commit_id,require
from scripts.validation.github.contracts import DUTIES,GOVERNANCE,SOURCE

CHECKOUT='actions/checkout@de0fac2e4500dabe0009e67214ff5f5447ce83dd'
UPLOAD='actions/upload-artifact@b7c566a772e6b6bfb58ed0dc250532a479d7789f'


def render(callee_revision,*,callee_repository=SOURCE['repository'],tested_revision=None):
    commit_id(callee_revision)
    require(callee_repository in {SOURCE['repository'],'bijux/bijux-iac-qualification'},'Infrastructure signer namespace is unadmitted')
    if tested_revision is not None:
        commit_id(tested_revision)
        require(callee_repository=='bijux/bijux-iac-qualification','An isolated tested source requires the isolated signer namespace')
    tested=tested_revision or '${{ github.sha }}'
    root={'name':'native infrastructure validation','on':{'pull_request':{'branches':['main']},'workflow_dispatch':{}},
        'permissions':{'contents':'read','actions':'read','pull-requests':'read'},
        'defaults':{'run':{'shell':'bash','working-directory':'tested-source'}},'jobs':{}}
    for key,name in {**DUTIES,'governance':GOVERNANCE}.items():
        job={'name':name,'runs-on':'ubuntu-24.04','container':{'image':BASE_IMAGE},'timeout-minutes':20,
             'env':{'BIJUX_TESTED_SOURCE_REVISION':tested,'BIJUX_NATIVE_READ_TOKEN':'${{ github.token }}',
                    'PYTHONDONTWRITEBYTECODE':'1'},
             'steps':[{'name':'Checkout exact infrastructure source','uses':CHECKOUT,
                       'with':{'repository':SOURCE['repository'],'ref':tested,'path':'tested-source',
                               'fetch-depth':0,'persist-credentials':False}},
                      {'name':'Admit checkout and verified runtime','run':'python3 -B -m scripts.validation.github.cli setup'}]}
        if key=='governance':
            job.update(needs=list(DUTIES),**{'if':'${{ always() }}'})
            job['env']['BIJUX_VALIDATION_NEEDS']='${{ toJSON(needs) }}'
            job['steps'].append({'name':'Require complete successful infrastructure evidence','run':'python3 -B -m scripts.validation.github.cli governance'})
            member='governance';path='tested-source/artifacts/validation/governance/governance.json'
            artifact='iac-governance-${{ github.run_id }}-${{ github.run_attempt }}'
        else:
            if key=='plan':job['needs']=[name for name in DUTIES if name!='plan']
            job['steps'].append({'name':'Execute owned infrastructure obligation','run':'python3 -B -m scripts.validation.github.cli duty --duty '+key})
            member=key;path='tested-source/artifacts/validation/duties/'+key+'/'+key+'.json'
            artifact='iac-duty-'+key+'-${{ github.run_id }}-${{ github.run_attempt }}'
        job['steps'].append({'name':'Retain sanitized '+member+' receipt','if':'${{ always() }}','uses':UPLOAD,
            'with':{'name':artifact,'path':path,'if-no-files-found':'error','retention-days':14}})
        root['jobs'][key]=job
    root['jobs']['origin']={'name':'iac / origin','needs':'governance',
        'permissions':{'contents':'read','actions':'read','pull-requests':'read','id-token':'write','attestations':'write'},
        'uses':callee_repository+'/.github/workflows/infrastructure-origin.yml@'+callee_revision,
        'with':{'tested-source-revision':tested}}
    return dependency_projection(root)


def dependency_projection(root):
    from scripts.inventory.repositories import ROOT
    from scripts.inventory.publication import workflow_policy
    manifest=json.loads((ROOT/'.github/standards/repo-config.manifest.json').read_bytes())
    policy=next(row['workflow_execution_policy'] for row in manifest['repositories'] if row['name']=='bijux-iac')
    return workflow_policy().project_dependency_pull_requests('github-governance-plan',root,policy)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--callee-revision',required=True);parser.add_argument('--callee-repository',default=SOURCE['repository'])
    parser.add_argument('--tested-revision');parser.add_argument('--output',required=True,type=Path)
    args=parser.parse_args();value=render(args.callee_revision,callee_repository=args.callee_repository,tested_revision=args.tested_revision)
    args.output.write_text(json.dumps(value,indent=2)+'\n')


if __name__=='__main__':main()
