"""Embed the reviewed collector closure in a checkout-free reusable signing job."""
from __future__ import annotations
import argparse
import base64
import gzip
import hashlib
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/'shared/bijux-ci'))
from bijux_ci.reporting.family import native_owners
TARGET=Path(__file__).with_name('producer-signing.yml')
ATTEST='actions/attest@1e69f48acb82d1966a394da916b4c1698aa569d6'
UPLOAD='actions/upload-artifact@b7c566a772e6b6bfb58ed0dc250532a479d7789f'


def source_inputs(*,include_github_policy=False):
    if type(include_github_policy) is not bool:
        raise ValueError('Explicit owned signer family profile required')
    package=ROOT/'shared/bijux-ci'
    paths=['bijux_ci/__init__.py','bijux_ci/contracts/__init__.py','bijux_ci/contracts/discovery.py',
        'bijux_ci/contracts/population.py','bijux_ci/contracts/coverage.py','bijux_ci/contracts/partitioning.py','bijux_ci/contracts/layout.json',
        'bijux_ci/execution/__init__.py','bijux_ci/execution/graph.py','bijux_ci/reporting/__init__.py',
        'bijux_ci/reporting/artifacts.py','bijux_ci/reporting/browser.py','bijux_ci/reporting/family.py']
    result={name:(package/name).read_bytes() for name in paths}
    result['native.py']=Path(__file__).with_name('native.py').read_bytes()
    result['trusted_collector.py']=Path(__file__).with_name('trusted_collector.py').read_bytes()
    result['reviews.py']=(ROOT/'shared/bijux-gh/policy/reviews.py').read_bytes()
    def admission(identity,scope):
        return dict(repository_id=identity,owner_id=222414480,scope=scope,
            roots={'standards':['.github/workflows/bijux-std.yml'],'review':['.github/workflows/review-decision.yml','.github/workflows/pr-approval-policy.yml']})
    config=dict(schema_version=1,owners=native_owners(ROOT,include_github_policy=include_github_policy),admissions={
        'bijux/bijux-std':admission(1212849789,'foundation'),
        'bijux/bijux-std-qualification':admission(1513781568,'isolated-qualification-only'),
        'bijux/bijux-iac-qualification':admission(1513781654,'isolated-qualification-only')},
        runtime_contract=dict(supply_lock_sha256=hashlib.sha256((package/'bijux_ci/runtime/supply.lock.json').read_bytes()).hexdigest(),
            interpretation='Source-owned locked bootstrap prerequisite with successful native job correlation; audit findings remain unresolved.'))
    if include_github_policy:
        config.update(schema_version=2,family_profile='standards-with-github-policy', standards_only_enabled=True)
        config['admissions']={'bijux/bijux-std':config['admissions']['bijux/bijux-std']}
        config['admissions']['bijux/bijux-std']['roots']['review']=['.github/workflows/review-decision.yml']
    result['accepted-contract.json']=json.dumps(config,sort_keys=True,separators=(',',':')).encode()
    return result


def render(*,include_github_policy=False):
    inputs=source_inputs(include_github_policy=include_github_policy)
    document={'files':{name:base64.b64encode(body).decode('ascii') for name,body in inputs.items()},
              'sha256':{name:hashlib.sha256(body).hexdigest() for name,body in inputs.items()}}
    raw=json.dumps(document,sort_keys=True,separators=(',',':')).encode();compressed=gzip.compress(raw,mtime=0)
    encoded=base64.b64encode(compressed).decode('ascii');chunks=[encoded[offset:offset+16000] for offset in range(0,len(encoded),16000)]
    steps=[]
    for index,chunk in enumerate(chunks):
        body='set -euo pipefail\nmkdir -p artifacts/native-origin/transport artifacts/native-origin/process\n'
        body+="cat > artifacts/native-origin/transport/part-"+str(index)+" <<'BIJUX_SOURCE'\n"+chunk+"\nBIJUX_SOURCE\n"
        steps.append(dict(name='Retain reviewed collector source transport '+str(index+1),shell='bash',run=body))
    extract="""set -euo pipefail
python3 - <<'PY_SOURCE'
import base64,gzip,hashlib,json
from pathlib import Path
root=Path('artifacts/native-origin');transport=root/'transport'
encoded=''.join((transport/('part-'+str(index))).read_text().strip() for index in range(CHUNK_COUNT))
compressed=base64.b64decode(encoded,validate=True)
assert hashlib.sha256(compressed).hexdigest()=='COMPRESSED_HASH'
body=gzip.decompress(compressed)
assert len(body)==RAW_SIZE and hashlib.sha256(body).hexdigest()=='RAW_HASH'
value=json.loads(body);assert set(value)=={'files','sha256'} and set(value['files'])==set(value['sha256'])
source=root/'source';source.mkdir()
for name,encoded in value['files'].items():
    path=Path(name);assert not path.is_absolute() and path.as_posix()==name and '..' not in path.parts
    data=base64.b64decode(encoded,validate=True);assert hashlib.sha256(data).hexdigest()==value['sha256'][name]
    target=source/path;target.parent.mkdir(parents=True,exist_ok=True)
    with target.open('xb') as stream:stream.write(data)
(root/'source-inputs.json').write_text(json.dumps(value['sha256'],sort_keys=True)+'\\n')
PY_SOURCE
""".replace('CHUNK_COUNT',str(len(chunks))).replace('COMPRESSED_HASH',hashlib.sha256(compressed).hexdigest()).replace('RAW_SIZE',str(len(raw))).replace('RAW_HASH',hashlib.sha256(raw).hexdigest())
    steps.append(dict(name='Verify compressed decoded and individual accepted source bytes',shell='bash',run=extract))
    steps.append(dict(name='Independently collect bounded complete native evidence',shell='bash',
        env={'GH_TOKEN':'${{ github.token }}','PRODUCER_ROLE':'${{ inputs.role }}','TESTED_SOURCE_REVISION':'${{ inputs.tested-source-revision }}','PYTHONPATH':'${{ github.workspace }}/artifacts/native-origin/source'},
        run='set -euo pipefail\npython3 -B artifacts/native-origin/source/trusted_collector.py\n'))
    steps.append(dict(name='Attest admitted public subject through maintained tooling',id='attest',uses=ATTEST,
                      with_={'subject-path':'artifacts/native-origin/subject.json','show-summary':False}))
    steps[-1]['with']=steps[-1].pop('with_')
    steps.append(dict(name='Preserve public verification bundle',shell='bash',env={'BUNDLE_PATH':'${{ steps.attest.outputs.bundle-path }}'},
        run='set -euo pipefail\ntest -f "$BUNDLE_PATH"\ncp "$BUNDLE_PATH" artifacts/native-origin/attestation.sigstore.json\n'))
    steps.append(dict(name='Upload only public report source hashes and verification bundle',uses=UPLOAD,
        with_={'name':'native-origin-${{ github.run_id }}-${{ github.run_attempt }}','path':'artifacts/native-origin/subject.json\nartifacts/native-origin/attestation.sigstore.json\nartifacts/native-origin/source-inputs.json',
               'if-no-files-found':'error','retention-days':14}))
    steps[-1]['with']=steps[-1].pop('with_')
    job={'name':'execution origin','runs-on':'ubuntu-24.04','timeout-minutes':5,
        'permissions':{'contents':'read','actions':'read','pull-requests':'read','id-token':'write','attestations':'write'},
        'env':{'PYTHONDONTWRITEBYTECODE':'1','TMPDIR':'${{ github.workspace }}/artifacts/native-origin/process'},'steps':steps}
    value={'name':'trusted native execution origin','on':{'workflow_call':{'inputs':{'role':{'required':True,'type':'string'},'tested-source-revision':{'required':False,'type':'string','default':''}}}},
           'permissions':{'contents':'read'},'jobs':{'origin':job}}
    if any(len(row.get('run',''))>18000 for row in steps):raise ValueError('Accepted collector transport exceeds its inline bound')
    return json.dumps(value,indent=2)+'\n'


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--check',action='store_true')
    parser.add_argument('--output',type=Path,default=TARGET)
    args=parser.parse_args()
    target=args.output.absolute()
    if any(path.is_symlink() for path in (target,*target.parents)):
        raise ValueError('Trusted reusable output cannot contain symbolic path aliases')
    target=target.resolve()
    if target not in {TARGET,ROOT/'.github/workflows/producer-signing.yml'} and not target.is_relative_to(ROOT/'artifacts'):
        raise ValueError('Trusted reusable output requires its owning source, Std workflow, or repository artifacts')
    if target.exists() and (not target.is_file() or target.stat().st_nlink!=1):
        raise ValueError('Trusted reusable output requires an unaliased regular file')
    body=render(include_github_policy=target==ROOT/'.github/workflows/producer-signing.yml')
    if args.check:
        if not target.is_file() or target.read_text()!=body:
            raise ValueError('Trusted reusable source differs from its accepted embedded closure')
    else:
        target.parent.mkdir(parents=True,exist_ok=True)
        target.write_text(body)
        target.chmod(0o644)


if __name__=='__main__':main()
