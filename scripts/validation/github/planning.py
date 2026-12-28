"""Run the existing twelve-repository anonymous planner without provider authority."""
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


def run(identity,environment,*,execute=subprocess.run,gateway=ReadGateway,runtime=None):
    inventory=validated_inventory();names={row['name'] for row in github_development_inventory(inventory)['repositories']}
    require(len(names)==12 and not names&{'bijux-std','bijux-iac'},'Complete anonymous twelve-repository plan scope is required')
    record=neutral_runtime(ROOT) if runtime is None else runtime
    parser=record['tools']['ruby']['environment']
    require(set(parser)=={'LD_LIBRARY_PATH','RUBYLIB','RUBYOPT'} and parser['RUBYOPT']=='--disable-gems', 'Owned structural parser environment differs')
    folder=ROOT/'artifacts/validation/plan';folder.mkdir(parents=True,exist_ok=True)
    with gateway(names,folder/'public-reads.json') as reads:
        child=gitlab_plan.anonymous_environment(environment,reads.url,ROOT/'artifacts/plan');child.update(parser)
        execute([sys.executable,'-B','-m','scripts.execution.application','plan'],cwd=ROOT,env=child,timeout=600,check=True)
    require(reads.receipt['failures']==0,'Anonymous plan boundary recorded a failed or denied read')
    plan=json.loads((ROOT/'artifacts/governance/receipt.json').read_text())
    return qualify(identity,plan,names,reads.receipt)


def qualify(identity,plan,names,reads):
    require(names and len(names)==12 and not names&{'bijux-std','bijux-iac'},'Exact current anonymous plan scope is required')
    qualified=gitlab_plan.complete_receipt({'commit':identity['tested_source']['revision']},plan)
    require(set(plan.get('authority_roles',{}).get('github_development',[]))==names,
            'Plan receipt differs from its complete independent projection')
    return {'github_authentication':'anonymous','scope':sorted(names),'plan':qualified['plan'],
            'public_reads':reads,'application_ready':False,'remote_writes':False}
