"""Compose isolated read-only common producer workloads outside the signer."""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import subprocess
from scripts.inventory.repositories import ROOT
from scripts.standards.ci import load_ci
from scripts.standards.source import clean_checkout,commit_id,git
from scripts.validation.github import workflow


def render_root(callee,tested,base):
    commit_id(callee);commit_id(tested);commit_id(base)
    value=workflow.render(callee,callee_repository='bijux/bijux-iac-qualification',tested_revision=tested)
    standard=value['jobs']['standards'];standard['name']='std / standard'
    standard['steps'][2]={'name':'Verify accepted source-owned standards and shared contracts',
        'run':'make bijux-std-checks\nbash .bijux/shared/bijux-checks/scripts/validate-shared-contracts.sh'}
    standard['steps']=standard['steps'][:3]
    policy=json.loads(json.dumps(standard));policy['name']='policy / github';policy['if']="${{ github.event_name == 'pull_request' }}"
    policy['steps'][2]={'name':'Verify source diff, projection, checksums and action pins','run':
        "python3 -B -m tests.validation.qualification.common policy --base "+base}
    report=json.loads(json.dumps(standard));report['name']='std / report';report['needs']='standard'
    report['steps'][2]={'name':'Require original standards producer success','env':{'STANDARD_RESULT':'${{ needs.standard.result }}'},
        'run':'test "$STANDARD_RESULT" = success'}
    origin_job=value['jobs']['origin'];origin_job.update(name='common / origin',needs=['standard','report','policy'])
    origin_job['if']="${{ always() && needs.standard.result == 'success' && needs.report.result == 'success' && (needs.policy.result == 'success' || (github.event_name == 'workflow_dispatch' && needs.policy.result == 'skipped')) }}"
    origin_job['uses']='bijux/bijux-iac-qualification/.github/workflows/infrastructure-common-origin.yml@'+callee
    value['name']='isolated applicable common contexts';value['jobs']={'standard':standard,'policy':policy,'report':report,'origin':origin_job}
    return workflow.dependency_projection(value)


def policy(base):
    tested=commit_id(os.environ['BIJUX_TESTED_SOURCE_REVISION']);clean_checkout(ROOT,tested)
    commit_id(base);folder=ROOT/'artifacts/native-infrastructure/common';folder.mkdir(parents=True,exist_ok=True)
    changed=git(ROOT,'diff','--name-only',base+'...'+tested);path=folder/'changed-files.txt';path.write_text(changed+'\n')
    standard,*_=load_ci(ROOT);pin=(ROOT/'.github/standards/bijux-std.sha').read_text().strip()
    commands=[['python3','.github/scripts/check_protected_github_changes.py','--changed-file-list',str(path)],
        ['python3',str(standard/'.github/scripts/check_workflow_projection.py'),'--target',str(ROOT),'--repo','bijux-iac','--source-sha',pin],
        ['python3','.github/scripts/render_repo_configs.py','--repo','bijux-iac'],
        ['sha256sum','--check','.github/bijux-std-shared.sha256'],
        ['python3','.github/scripts/check_pinned_actions.py','--manifest-managed','.github/standards/repo-config.manifest.json','--profile','consumer','--repository','bijux-iac','.github/workflows']]
    for argv in commands:subprocess.run(argv,cwd=ROOT,check=True,timeout=300)
    clean_checkout(ROOT,tested)


def render_origin():
    import base64
    import hashlib
    from scripts.validation.github import origin
    packet=json.loads(origin.packet())
    body=Path(__file__).with_name('collector.py').read_bytes()
    packet['files']['common_collector.py']=base64.b64encode(body).decode()
    packet['sha256']['common_collector.py']=hashlib.sha256(body).hexdigest()
    raw=json.dumps(packet,sort_keys=True,separators=(',',':')).encode()
    value=json.loads(origin.render(raw));value['name']='isolated common producer execution origin'
    for step in value['jobs']['origin']['steps']:
        if step['name']=='Independently collect complete infrastructure execution':
            step['run']='set -euo pipefail\npython3 -B artifacts/native-infrastructure/origin/source/common_collector.py\n'
        if 'with' in step and step['with'].get('name','').startswith('iac-origin-'):
            step['with']['name']='iac-common-origin-${{ github.run_id }}-${{ github.run_attempt }}'
    return raw,json.dumps(value,indent=2)+'\n'


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('operation',choices=['policy','render','render-origin'])
    parser.add_argument('--base');parser.add_argument('--callee');parser.add_argument('--tested');parser.add_argument('--output',type=Path)
    args=parser.parse_args()
    if args.operation=='policy':policy(args.base)
    elif args.operation=='render-origin':
        packet,rendered=render_origin();args.output.write_text(rendered)
        args.output.with_suffix('.packet.json').write_bytes(packet)
    else:args.output.write_text(json.dumps(render_root(args.callee,args.tested,args.base),indent=2)+'\n')
