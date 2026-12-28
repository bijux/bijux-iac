"""Keep the twelve-repository planner credential-free behind explicit public reads."""
from __future__ import annotations
import json
import subprocess
import sys
from scripts.execution import gitlab_plan
from scripts.github.public_reads import ReadGateway
from scripts.inventory.repositories import ROOT, validated_inventory
from scripts.inventory.roles import github_development_inventory
from scripts.standards.runtime import neutral_runtime
from scripts.standards.source import require
from scripts.validation.github.contracts import PUBLIC_READ_AUTHENTICATION


def run(identity,environment,*,execute=subprocess.run,gateway=ReadGateway,runtime=None,native_token=None):
    inventory=validated_inventory();names={row['name'] for row in github_development_inventory(inventory)['repositories']}
    require(len(names)==12 and not names&{'bijux-std','bijux-iac'},'Complete anonymous twelve-repository plan scope is required')
    record=neutral_runtime(ROOT) if runtime is None else runtime
    parser=record['tools']['ruby']['environment']
    require(set(parser)=={'LD_LIBRARY_PATH','RUBYLIB','RUBYOPT'} and parser['RUBYOPT']=='--disable-gems', 'Owned structural parser environment differs')
    folder=ROOT/'artifacts/validation/plan';folder.mkdir(parents=True,exist_ok=True)
    require(isinstance(native_token,str) and native_token,'Existing native read-only job token is unavailable')
    with gateway(names,folder/'public-reads.json',authentication=PUBLIC_READ_AUTHENTICATION,token=native_token) as reads:
        child=gitlab_plan.anonymous_environment(environment,reads.url,ROOT/'artifacts/plan');child.update(parser)
        execute([sys.executable,'-B','-m','scripts.execution.application','plan'],cwd=ROOT,env=child,timeout=600,check=True)
    require(reads.receipt['failures']==0,'Public plan boundary recorded a failed or denied read')
    plan=json.loads((ROOT/'artifacts/governance/receipt.json').read_text())
    return qualify(identity,plan,names,reads.receipt,authentication=PUBLIC_READ_AUTHENTICATION)


def qualify(identity,plan,names,reads,*,authentication='anonymous'):
    require(authentication in {'anonymous',PUBLIC_READ_AUTHENTICATION},'Unadmitted public plan authentication')
    if authentication != 'anonymous':
        require(reads.get('version')==2 and reads.get('authentication')==authentication
                and reads.get('remote_writes') is False and reads.get('failures')==0,
                'Native public plan cannot borrow an anonymous or failed read receipt')
    require(names and len(names)==12 and not names&{'bijux-std','bijux-iac'},'Exact current anonymous plan scope is required')
    qualified=gitlab_plan.complete_receipt({'commit':identity['tested_source']['revision']},plan)
    require(set(plan.get('authority_roles',{}).get('github_development',[]))==names,
            'Plan receipt differs from its complete independent projection')
    return {'github_authentication':authentication,'scope':sorted(names),'plan':qualified['plan'],
            'public_reads':reads,'application_ready':False,'remote_writes':False}
