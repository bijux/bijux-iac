"""Compose a dormant complete native standards workload from the accepted frontend source."""
from __future__ import annotations
import argparse
import copy
import hashlib
import itertools
import json
from pathlib import Path
import re
import runpy
import sys

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/'shared/bijux-ci'))
from bijux_ci.reporting.family import native_owners, OWNING_SHORT_JOB_TIMEOUT_SECONDS
from bijux_ci.contracts import partitioning
from bijux_ci.runtime.toolchain import PLAYWRIGHT_BASE_IMAGE

CHECKOUT='actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1'
UPLOAD='actions/upload-artifact@b7c566a772e6b6bfb58ed0dc250532a479d7789f'
CACHE_REVISION='55cc8345863c7cc4c66a329aec7e433d2d1c52a9'
TARGET=Path(__file__).with_name('standards.yml')


def bootstrap():
    return {'name':'Bootstrap independently locked tool and system supply','run':'''set -euo pipefail
PYTHONPATH=shared/bijux-ci python3 -B -m bijux_ci.runtime.bootstrap --root "$GITHUB_WORKSPACE"
python3 - <<'PY_RUNTIME'
import json,os
from pathlib import Path
record=json.loads(Path('artifacts/ci/runtime/installed.json').read_bytes())
with open(os.environ['GITHUB_PATH'],'a') as stream:
    for name in ('node','uv','ruby'):stream.write(str(Path(record['tools'][name]['executable']).parent)+'\\n')
with open(os.environ['GITHUB_ENV'],'a') as stream:
    for key,value in record['tools']['ruby']['environment'].items():stream.write(key+'='+value+'\\n')
PY_RUNTIME
'''}


def upload(name,path):
    return {'name':'Retain exact current-attempt '+name,'if':'${{ always() }}','uses':UPLOAD,
            'with':{'name':name+'-${{ github.run_id }}-${{ github.run_attempt }}','path':path,
                    'if-no-files-found':'error','retention-days':14}}


def compose(*,repository="bijux/bijux-std",repository_id=1212849789,owner_id=222414480,signer_repository=None,signer_revision=None,source_revision=None,include_github_policy=False):
    if type(include_github_policy) is not bool or include_github_policy and (
            repository!='bijux/bijux-std' or repository_id!=1212849789 or owner_id!=222414480):
        raise ValueError('The complete owning policy family requires actual Std execution identity')
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+",repository) or type(repository_id) is not int or repository_id<=0 or type(owner_id) is not int or owner_id<=0:
        raise ValueError("Explicit immutable native admission profile is required")
    if repository!='bijux/bijux-std' and (not isinstance(source_revision,str) or not re.fullmatch(r'[a-f0-9]{40}',source_revision)):
        raise ValueError('An isolated workload requires an explicit immutable Std source checkout')
    if repository=='bijux/bijux-std' and source_revision is not None:
        raise ValueError('Foundation validation uses its actual current event checkout')
    partition_count=partitioning.configured_partitions()
    renderer=runpy.run_path(str(ROOT/'.github/scripts/render_repo_configs.py'))
    policy=renderer['WORKFLOW_EXECUTION']
    value=policy.parse_workflow((ROOT/'.github/standards/workflow-sources/bijux-std.yml').read_bytes(),'accepted frontend source')
    value=copy.deepcopy(value)
    value['name']='bijux-std native verification' if repository=='bijux/bijux-std' else 'bijux-std native qualification'
    value['on']={'workflow_dispatch':{'inputs':{'verification_mode':{
        'description':'Complete fresh current-source verification','type':'choice','required':True,'default':'full','options':['full']},
        'runtime_cache':{'description':'Verified public supply only; every case still executes','type':'choice','required':True,'default':'cold','options':['cold','warm']}}},
        'pull_request':{},'merge_group':{}}
    value['defaults']={'run':{'shell':'bash'}}
    value['env']={'BIJUX_STD_REPO':'${{ github.workspace }}','PYTHONDONTWRITEBYTECODE':'1','VERIFICATION_MODE':'full','EXPECTED_FRONTEND':'true',
        'RUNTIME_CACHE_MODE':"${{ github.event_name == 'workflow_dispatch' && inputs.runtime_cache || (github.run_attempt > 1 && 'warm' || 'cold') }}"}
    jobs=value['jobs']
    if include_github_policy:
        policy_root=policy.parse_workflow((ROOT/'shared/bijux-gh/workflows/github-policy.yml').read_bytes(),
                                          'owned canonical repository policy')
        jobs['github-policy']=copy.deepcopy(policy_root['jobs']['policy'])
        for step in jobs['github-policy']['steps']:
            if 'run' in step:
                step['run']=step['run'].replace('/tmp/changed-files.txt','artifacts/ci/policy/changed-files.txt')
            if step.get('name')=='Gather changed files':
                step['run']=step['run'].replace('set -euo pipefail\n',
                    'set -euo pipefail\nmkdir -p artifacts/ci/policy\n',1)
    for name,job in jobs.items():
        job['runs-on']='ubuntu-24.04';job['container']={'image':PLAYWRIGHT_BASE_IMAGE,'options':'--ipc=host'}
        job['permissions']={'contents':'read','actions':'read'}
        condition=job.get('if','${{ true }}')[3:-2].strip().replace("'bijux/bijux-std'",repr(repository))
        job['if']='${{ github.repository_id == '+repr(str(repository_id))+' && github.repository_owner_id == '+repr(str(owner_id))+' && ('+condition+') }}'
        for step in job['steps']:
            for key in ('if',):
                if key in step:step[key]=step[key].replace("github.repository == 'bijux/bijux-std'",'github.repository == '+repr(repository)).replace('github.run_attempt == 1','true')
        steps=[]
        for step in job['steps']:
            uses=step.get('uses','')
            if uses.startswith('actions/upload-artifact@'):step['uses']=UPLOAD
            if uses.startswith(('actions/setup-node@','astral-sh/setup-uv@','ruby/setup-ruby@')):continue
            if step.get('name')=='Install the exact catalogue verification interpreter':continue
            if uses.startswith('actions/checkout@'):
                step.setdefault('with',{})['persist-credentials']=False;steps.extend([step,bootstrap()]);continue
            if 'run' in step:
                step.setdefault('env',{})['RUNTIME_CACHE_HIT']='${{ steps.runtime-supply-restore.outputs.cache-hit }}'
                step['run']=step['run'].replace('prepare --package-container','prepare')
                step.setdefault('env',{})['RUNTIME_CACHE_HIT']='${{ steps.runtime-supply-restore.outputs.cache-hit }}'
                step['run']=step['run'].replace('$(cat artifacts/bijux-docs/catalogue/interpreter/python-path.txt)',
                    "$(python3 -c 'import json;print(json.load(open(\"artifacts/ci/runtime/installed.json\"))[\"tools\"][\"python\"][\"executable\"])')")
            steps.append(step)
        job['steps']=steps
    # Native proof reuse is unavailable until its new signed family is qualified.
    # The accepted historical planner and readers retain their original routes.
    plan=jobs['input-plan'];plan['outputs']={'frontend':'${{ steps.decision.outputs.frontend }}'}
    plan['steps']=[plan['steps'][0],bootstrap(),
        {'name':'Select fresh complete independently owned workload','id':'decision','run':"""set -euo pipefail
PYTHONPATH=shared/bijux-ci python3 -B - <<'PY_PLAN'
import json,os
from pathlib import Path
from bijux_ci.contracts.discovery import source_head
from bijux_ci.reporting.family import native_owners
record={'schema_version':1,'source_head':source_head(Path.cwd()),'selection':'full-current-execution',
        'owners':sorted(native_owners(Path.cwd())),'retained_proof':'unavailable'}
output=Path('artifacts/ci/input-plan.json');output.parent.mkdir(parents=True,exist_ok=True)
output.write_text(json.dumps(record,indent=2)+'\\n')
with open(os.environ['GITHUB_OUTPUT'],'a') as stream:stream.write('frontend=true\\n')
PY_PLAN
"""},upload('native-input-plan','artifacts/ci/input-plan.json')]
    if include_github_policy:
        plan['steps'][2]['run']=plan['steps'][2]['run'].replace('native_owners(Path.cwd())',
            'native_owners(Path.cwd(),include_github_policy=True)')
        jobs['github-policy']['permissions']['pull-requests']='read'
    checks=jobs['checks'];checks['name']='${{ matrix.owner }}';checks['timeout-minutes']="${{ matrix.check == 'contracts' && 30 || 20 }}"
    checks['strategy']={'fail-fast':False,'matrix':{'include':[{'check':'standard','partition':0,'owner':'std / standard'}]+[
        {'check':'contracts','partition':index,'owner':'std / contracts'+(' / partition '+str(index+1) if index else '')} for index in range(partition_count)]}}
    checks['steps']=[{'name':'Checkout exact candidate source','uses':CHECKOUT,'with':{'fetch-depth':0,'persist-credentials':False}},bootstrap(),
        {'name':'Prepare exact isolated contract dependencies','if':"${{ matrix.check == 'contracts' }}",
         'run':'PYTHONPATH=shared/bijux-ci python3 -B -m bijux_ci.execution.bootstrap_contracts'},
        {'name':'Run exact owned standards or complete contract partition','env':{'CONTRACT_PARTITION':'${{ matrix.partition }}','CONTRACT_OPERATION':'${{ matrix.check }}'},
         'run':'''set -euo pipefail
if [[ "$CONTRACT_OPERATION" == standard ]]; then
  sha256sum --check .github/bijux-std-shared.sha256
  python3 .github/scripts/check_pinned_actions.py --manifest-managed .github/standards/repo-config.manifest.json --profile source .github/workflows
  make bijux-std-checks
  python3 -B shared/bijux-gh/ci/compose.py --check
else
  python3 - <<'PY_CONTRACT'
import os,subprocess
index=int(os.environ['CONTRACT_PARTITION'])
env={key:value for key,value in os.environ.items() if key not in {'GH_TOKEN','GITHUB_TOKEN','ACTIONS_RUNTIME_TOKEN','ACTIONS_ID_TOKEN_REQUEST_TOKEN','GITLAB_CI'} and not key.startswith(('CI_','GITHUB_'))}
subprocess.run(['make','contract-tests' if index==0 else 'contract-unit-tests','CONTRACT_UNIT_PARTITION='+str(index),
    'CONTRACT_UNIT_PARTITION_COUNT=__CONTRACT_PARTITION_COUNT__','CONTRACT_ARTIFACT_ROOT=artifacts/ci/partition-'+str(index)],env=env,check=True)
PY_CONTRACT
fi
'''.replace('__CONTRACT_PARTITION_COUNT__',str(partition_count))},
        {'name':'Retain actual complete partition cases','if':"${{ always() && matrix.check == 'contracts' }}",'uses':UPLOAD,
         'with':{'name':'contracts-${{ github.run_id }}-${{ github.run_attempt }}-${{ matrix.partition }}',
                 'path':'artifacts/ci/partition-${{ matrix.partition }}/unit-results.json','if-no-files-found':'error','retention-days':14}}]
    discovery={'name':'std / contract discovery','runs-on':'ubuntu-24.04','timeout-minutes':30,
        'container':{'image':PLAYWRIGHT_BASE_IMAGE},'permissions':{'contents':'read'},'steps':[
        {'name':'Checkout exact candidate source','uses':CHECKOUT,'with':{'fetch-depth':0,'persist-credentials':False}},bootstrap(),
        {'name':'Prepare exact isolated discovery dependencies','run':'PYTHONPATH=shared/bijux-ci python3 -B -m bijux_ci.execution.bootstrap_contracts'},
        {'name':'Discover complete candidate cases without running them','run':'''set -euo pipefail
python3 - <<'PY_DISCOVERY'
import os,subprocess
from pathlib import Path
env={key:value for key,value in os.environ.items() if key not in {'GH_TOKEN','GITHUB_TOKEN','ACTIONS_RUNTIME_TOKEN','ACTIONS_ID_TOKEN_REQUEST_TOKEN','GITLAB_CI'} and not key.startswith(('CI_','GITHUB_'))}
env['PYTHONPATH']=str(Path('shared/bijux-ci').resolve())
subprocess.run(['python3','-B','-m','bijux_ci.contracts.cli','discover','--output','artifacts/ci/discovery.json'],env=env,check=True)
PY_DISCOVERY
'''},upload('contract-discovery','artifacts/ci/discovery.json')]}
    if include_github_policy:
        checks['steps'][3]['env']['CONTRACT_UNIT_COMPACT']='1'
        discovery['steps'][3]['run']=discovery['steps'][3]['run'].replace(
            "'discover','--output'", "'discover','--compact','--output'")
    jobs['contract-discovery']=discovery
    jobs['diagram-dependency']={'name':'std / diagram dependency qualification','needs':'input-plan','runs-on':'ubuntu-24.04',
        'timeout-minutes':3,'container':{'image':PLAYWRIGHT_BASE_IMAGE},'permissions':{'contents':'read'},'steps':[
        {'name':'Checkout exact candidate source','uses':CHECKOUT,'with':{'fetch-depth':0,'persist-credentials':False}},bootstrap(),
        {'name':'Qualify the complete diagram dependency browser corpus','run':'''set -euo pipefail
make ui-test-install
make -f shared/bijux-docs/tooling/diagrams/Makefile diagrams-install diagrams-build
node shared/bijux-docs/tooling/diagrams/qualify.mjs --bundle artifacts/website-security/dependencies/renderer/mermaid-11.17.2.min.js --playwright artifacts/bijux-docs/node-runtime --output artifacts/website-security/dependencies/browser-corpus.json
python3 shared/bijux-docs/tooling/diagrams/verify_qualified.py
'''},upload('diagram-dependency','artifacts/website-security/dependencies/browser-corpus.json')]}
    jobs['renderer-controls']['timeout-minutes']=5
    navigation=jobs['navigation']
    navigation['steps']=[step for step in navigation['steps'] if step.get('name')!='Download exact current-source input plan']
    for step in navigation['steps']:
        if step.get('name')=='Require successful jobs and complete unique engine coverage':
            step['run']='''set -euo pipefail\ntest "$PLAN_RESULT" = success\ntest "$FIXTURE_RESULT" = success\ntest "$BROWSER_RESULT" = success\ntest "$COMMAND_RESULT" = success\ntest "$RENDERER_RESULT" = success\ntest "$PERSISTED_RESULT" = success\ntest "$FAULT_BROWSER_RESULT" = success\ntest "$FAULT_PUBLIC_RESULT" = success\npython3 tests/bijux-docs/execution/frontend_faults.py aggregate\npython3 tests/bijux-docs/execution/browser_gate.py aggregate\n'''
    navigation['steps'].insert(-1,{'name':'Retain complete independently inventoried browser case identities',
        'run':'PYTHONPATH=shared/bijux-ci python3 -B shared/bijux-gh/ci/pack_frontend.py'})
    navigation['steps'].append(upload('frontend-coverage','artifacts/ci/frontend-coverage.json\nartifacts/ci/frontend-inputs.json'))
    report=jobs['report'];report['timeout-minutes']=20;report['needs']+=['contract-discovery','diagram-dependency']
    if include_github_policy:
        report['needs'].append('github-policy')
    report['steps']=[step for step in report['steps'] if step.get('name') not in {'Verify complete frontend job duration','Download exact current-source input plan','Require applicable source and rendered checks'}]
    report['steps'].insert(2,{'name':'Prepare exact independent report discovery dependencies','run':'PYTHONPATH=shared/bijux-ci python3 -B -m bijux_ci.execution.bootstrap_contracts'})
    report['steps'].insert(-1,{'name':'Reconcile complete native owners and independent case populations',
        'env':{'GH_TOKEN':'${{ github.token }}'},'run':'PYTHONPATH=shared/bijux-ci python3 -B shared/bijux-gh/ci/collect_units.py'})
    report['steps'].append(upload('native-producer-report','artifacts/ci/report'))
    if include_github_policy:
        for step in report['steps']:
            if step.get('name')=='Reconcile complete native owners and independent case populations':
                step['run']+=' --include-github-policy'
    if include_github_policy:
        retained={'input-plan','checks','contract-discovery','github-policy','report'}
        if not retained.issubset(jobs):
            raise ValueError('Complete standards-owned workflow is unavailable')
        for name in list(jobs):
            if name not in retained:
                del jobs[name]
        report['needs']=[name for name in report['needs'] if name in jobs]
        plan['steps'][2]['run']=plan['steps'][2]['run'].replace(
            'include_github_policy=True)', 'include_github_policy=True,standards_only=True)'
        ).replace('full-current-execution','standards-current-execution').replace('frontend=true', 'frontend=false')
        for step in report['steps']:
            if step.get('name')=='Reconcile complete native owners and independent case populations':
                step['run']+=' --standards-only'
        value['env']['EXPECTED_FRONTEND']='false'
    for job in jobs.values():
        if 'if' not in job:
            job['if']='${{ github.repository_id == '+repr(str(repository_id))+' && github.repository_owner_id == '+repr(str(owner_id))+' }}'
        for step in job['steps']:
            if 'run' in step and "inputs.verification_mode" in step['run']:raise ValueError('Unqualified proof reuse route remains')
    if signer_repository is not None or signer_revision is not None:
        if not isinstance(signer_repository,str) or not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+',signer_repository) or not isinstance(signer_revision,str) or not re.fullmatch(r'[a-f0-9]{40}',signer_revision):
            raise ValueError('The trusted signer requires an explicit immutable repository and revision')
        jobs['origin']={'name':'std / origin','needs':'report',
            'uses':signer_repository+'/.github/workflows/producer-signing.yml@'+signer_revision,
            'permissions':{'contents':'read','actions':'read','pull-requests':'read','id-token':'write','attestations':'write'},
            'with':{'role':'standards','tested-source-revision':source_revision or '${{ github.sha }}'}}
    ownership_source=(ROOT/'shared/bijux-ci/bijux_ci/runtime/checkout.py').read_text()
    for job in jobs.values():
        steps=[]
        for step in job.get('steps',[]):
            steps.append(step)
            if step.get('uses','').startswith('actions/checkout@'):
                steps.append({'name':'Bind exact checkout ownership across clean candidate environments','shell':'bash',
                    'env':{'EXPECTED_TESTED_SOURCE':source_revision or '${{ github.sha }}'},
                    'run':"set -euo pipefail\npython3 - <<'PY_CHECKOUT'\n"+ownership_source+"PY_CHECKOUT\n"})
        if 'steps' in job:job['steps']=steps
    lock_sha256=hashlib.sha256((ROOT/'shared/bijux-ci/bijux_ci/runtime/supply.lock.json').read_bytes()).hexdigest()
    cache_key='bijux-runtime-linux-amd64-source-'+(source_revision or '${{ github.sha }}')+'-lock-'+lock_sha256
    for job in jobs.values():
        steps=[]
        for step in job.get('steps',[]):
            if step.get('name')=='Bootstrap independently locked tool and system supply':
                steps.append({'name':'Restore exact verified public runtime supply','id':'runtime-supply-restore','if':"${{ env.RUNTIME_CACHE_MODE == 'warm' }}",
                    'uses':'actions/cache/restore@'+CACHE_REVISION,'with':{'path':'artifacts/ci/runtime/supply','key':cache_key,'fail-on-cache-miss':True}})
                step.setdefault('env',{})['RUNTIME_CACHE_HIT']='${{ steps.runtime-supply-restore.outputs.cache-hit }}'
                step['run']=step['run'].replace('PYTHONPATH=shared/bijux-ci python3 -B -m bijux_ci.runtime.bootstrap --root \"$GITHUB_WORKSPACE\"',
                    '''case \"$RUNTIME_CACHE_MODE\" in
  cold) runtime_flags=() ;;
  warm)
    if [[ \"$RUNTIME_CACHE_HIT\" != true ]]; then
      echo \"Exact runtime supply cache hit is required\" >&2; exit 1
    fi
    runtime_flags=(--offline) ;;
  *) echo \"Unsupported runtime cache mode\" >&2; exit 1 ;;
esac
PYTHONPATH=shared/bijux-ci python3 -B -m bijux_ci.runtime.bootstrap --root \"$GITHUB_WORKSPACE\" \"${runtime_flags[@]}\"''')
                steps.append(step)
                steps.append({'name':'Retain only hash-verified public runtime supply','if':"${{ env.RUNTIME_CACHE_MODE == 'cold' }}",
                    'uses':'actions/cache/save@'+CACHE_REVISION,'with':{'path':'artifacts/ci/runtime/supply','key':cache_key}})
            else:steps.append(step)
        if 'steps' in job:job['steps']=steps
    if include_github_policy:
        for job in jobs.values():
            if job.get('timeout-minutes') == 3:
                job['timeout-minutes'] = OWNING_SHORT_JOB_TIMEOUT_SECONDS // 60
        first_supply=next(index for index,step in enumerate(checks['steps'])
                          if step.get('id')=='runtime-supply-restore')
        checks['steps'].insert(first_supply,{
            'name':'Prove retired GitLab services unavailable before bootstrap',
            'if':"${{ matrix.check == 'standard' }}",
            'run':'PYTHONPATH=shared/bijux-ci python3 -B -m bijux_ci.runtime.isolation --root "$GITHUB_WORKSPACE"'})
        checks['steps'].insert(-1,{'name':'Verify real retained IaC consumer without GitLab',
            'if':"${{ matrix.check == 'standard' }}",'run':"""set -euo pipefail
PYTHONPATH=shared/bijux-ci python3 -B -m bijux_ci.execution.bootstrap_contracts
python3 - <<'PY_COMPATIBILITY'
from pathlib import Path
import os,subprocess
root=Path.cwd()
environment=dict(os.environ,PATH=str(root/'artifacts/ci/contracts/python/bin')+os.pathsep+os.environ['PATH'],
    PYTHONPATH=str(root/'shared/bijux-ci'))
subprocess.run(['python3','-B','-m','bijux_ci.runtime.compatibility','--root',str(root)],env=environment,check=True)
PY_COMPATIBILITY
"""})
        checks['steps'].append({'name':'Observe cross-repository artifact read using the job token',
            'if':"${{ matrix.check == 'standard' }}",'env':{'GH_TOKEN':'${{ github.token }}'},
            'run':'PYTHONPATH=shared/bijux-ci python3 -B -m bijux_ci.runtime.artifact_access --root "$GITHUB_WORKSPACE"'})
        receipt=upload('provider-independent-bootstrap',
            'artifacts/ci/runtime/gitlab-unavailable.json\nartifacts/ci/runtime/installed.json\nartifacts/ci/runtime/package-inventories.json\nartifacts/ci/runtime/contracts.json\nartifacts/ci/runtime/cross-repository-artifact-read.json\nartifacts/ci/consumer-compatibility/*.log\nartifacts/ci/consumer-compatibility/receipt.json')
        receipt['if']="${{ always() && matrix.check == 'standard' }}"
        checks['steps'].append(receipt)
    if source_revision is not None:
        for job in jobs.values():
            for step in job.get('steps',[]):
                if step.get('uses','').startswith('actions/checkout@'):
                    step.setdefault('with',{}).update(repository='bijux/bijux-std',ref=source_revision)
    return value


def physical_owners(workflow):
    result=[]
    for job in workflow['jobs'].values():
        matrix=job.get('strategy',{}).get('matrix')
        if matrix is None:rows=[{}]
        elif set(matrix)=={'include'}:rows=matrix['include']
        else:
            keys=list(matrix);rows=[dict(zip(keys,values)) for values in itertools.product(*(matrix[key] for key in keys))]
        for row in rows:
            name=job['name'];name=name[name.find('std /'):] if 'std /' in name else name
            if 'uses' in job:name+=' / execution origin'
            name=re.sub(r'\$\{\{\s*matrix\.([a-z_-]+)\s*\}\}',lambda match:str(row[match[1]]),name)
            if '${{' in name:raise ValueError('Unresolved physical native owner')
            result.append(name)
    if len(set(result))!=len(result):raise ValueError('Duplicate physical native owner')
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--check',action='store_true')
    parser.add_argument('--repository',default='bijux/bijux-std');parser.add_argument('--repository-id',type=int,default=1212849789)
    parser.add_argument('--owner-id',type=int,default=222414480);parser.add_argument('--output',type=Path,default=TARGET)
    parser.add_argument('--signer-repository');parser.add_argument('--signer-revision');parser.add_argument('--source-revision');args=parser.parse_args()
    if args.repository!='bijux/bijux-std' and args.output==TARGET:raise ValueError('An isolated projection requires its own output under repository artifacts')
    target=args.output.absolute()
    if target!=TARGET and not target.is_relative_to(ROOT/'artifacts'):raise ValueError('Qualification output belongs under repository artifacts')
    workflow=compose(repository=args.repository,repository_id=args.repository_id,owner_id=args.owner_id,signer_repository=args.signer_repository,signer_revision=args.signer_revision,source_revision=args.source_revision);actual=physical_owners(workflow)
    expected=set(native_owners(ROOT))|({'std / origin / execution origin'} if args.signer_revision else set())
    if set(actual)!=expected:raise ValueError('Native physical graph differs from independently owned workload registries')
    body=json.dumps(workflow,indent=2)+'\n'
    if any(len(step.get('run',''))>18000 for row in workflow['jobs'].values() for step in row.get('steps',[])):raise ValueError('Native inline command exceeds its bounded source size')
    if args.check:
        if target.read_text()!=body:raise ValueError('Native candidate workflow differs from its owning composer')
    else:target.parent.mkdir(parents=True,exist_ok=True);target.write_text(body)


if __name__=='__main__':main()
