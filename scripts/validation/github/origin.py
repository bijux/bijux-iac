"""Render a checkout-free callee from the complete reviewed collector closure."""
import argparse
import base64
import gzip
import hashlib
import json
from pathlib import Path, PurePosixPath
import re

ATTEST = 'actions/attest@1e69f48acb82d1966a394da916b4c1698aa569d6'
UPLOAD = 'actions/upload-artifact@b7c566a772e6b6bfb58ed0dc250532a479d7789f'
OWNER = 'artifacts/native-infrastructure/origin'


def render(packet_bytes):
    packet = json.loads(packet_bytes)
    assert set(packet) == {'files', 'sha256'}
    assert set(packet['files']) == set(packet['sha256'])
    assert 'scripts/validation/github/collector.py' in packet['files']
    assert 'accepted-contract.json' in packet['files']
    assert 0 < len(packet['files']) <= 1000 and len(packet_bytes) <= 4 * 1024 * 1024
    for name, encoded in packet['files'].items():
        path = PurePosixPath(name)
        assert not path.is_absolute() and path.as_posix() == name
        assert all(part not in {'', '.', '..'} for part in name.split('/'))
        assert re.fullmatch(r'[A-Za-z0-9_./-]+', name)
        body = base64.b64decode(encoded, validate=True)
        assert hashlib.sha256(body).hexdigest() == packet['sha256'][name]
    raw = json.dumps(packet, sort_keys=True, separators=(',', ':')).encode()
    compressed = gzip.compress(raw, mtime=0)
    encoded = base64.b64encode(compressed).decode('ascii')
    chunks = [encoded[index:index + 16000] for index in range(0, len(encoded), 16000)]
    steps = []
    for index, chunk in enumerate(chunks):
        steps.append({'name': f'Retain reviewed infrastructure collector source {index + 1}',
                      'shell': 'bash', 'run':
                      'set -euo pipefail\n'
                      f'mkdir -p {OWNER}/transport {OWNER}/process\n'
                      f"cat > {OWNER}/transport/part-{index} <<'BIJUX_SOURCE'\n{chunk}\nBIJUX_SOURCE\n"})
    extract = '''set -euo pipefail
python3 -B - <<'BIJUX_SOURCE'
import base64,gzip,hashlib,json,re
from pathlib import Path,PurePosixPath
root=Path('OWNER');transport=root/'transport'
encoded=''.join((transport/('part-'+str(index))).read_text().strip() for index in range(CHUNKS))
compressed=base64.b64decode(encoded,validate=True)
assert len(compressed)==COMPRESSED_SIZE and hashlib.sha256(compressed).hexdigest()=='COMPRESSED_HASH'
body=gzip.decompress(compressed)
assert len(body)==RAW_SIZE and hashlib.sha256(body).hexdigest()=='RAW_HASH'
value=json.loads(body)
assert set(value)=={'files','sha256'} and set(value['files'])==set(value['sha256'])
source=root/'source';source.mkdir()
for name,encoded in value['files'].items():
    path=PurePosixPath(name)
    assert not path.is_absolute() and path.as_posix()==name
    assert all(part not in {'','.','..'} for part in name.split('/')) and re.fullmatch(r'[A-Za-z0-9_./-]+',name)
    data=base64.b64decode(encoded,validate=True)
    assert hashlib.sha256(data).hexdigest()==value['sha256'][name]
    target=source/name;target.parent.mkdir(parents=True,exist_ok=True)
    with target.open('xb') as stream:stream.write(data)
(root/'source-inputs.json').write_text(json.dumps(value['sha256'],sort_keys=True)+'\\n')
BIJUX_SOURCE
'''
    for key, value in {'OWNER': OWNER, 'CHUNKS': len(chunks),
                       'COMPRESSED_SIZE': len(compressed),
                       'COMPRESSED_HASH': hashlib.sha256(compressed).hexdigest(),
                       'RAW_SIZE': len(raw), 'RAW_HASH': hashlib.sha256(raw).hexdigest()}.items():
        extract = extract.replace(key, str(value))
    steps.append({'name': 'Verify reviewed compressed and individual source identities',
                  'shell': 'bash', 'run': extract})
    steps.append({'name': 'Independently collect complete infrastructure execution', 'shell': 'bash',
                  'env': {'GH_TOKEN': '${{ github.token }}',
                          'TESTED_SOURCE_REVISION': '${{ inputs.tested-source-revision }}',
                          'PYTHONPATH': '${{ github.workspace }}/' + OWNER + '/source'},
                  'run': f'set -euo pipefail\npython3 -B -m scripts.validation.github.collector\n'})
    steps.append({'name': 'Attest verified public infrastructure subject', 'id': 'attest',
                  'uses': ATTEST, 'with': {'subject-path': OWNER + '/subject.json', 'show-summary': False}})
    steps.append({'name': 'Retain public verification bundle', 'shell': 'bash',
                  'env': {'BUNDLE_PATH': '${{ steps.attest.outputs.bundle-path }}'},
                  'run': f'set -euo pipefail\ntest -f "$BUNDLE_PATH"\ncp "$BUNDLE_PATH" {OWNER}/attestation.sigstore.json\n'})
    steps.append({'name': 'Upload public subject source identities and verification bundle', 'uses': UPLOAD,
                  'with': {'name': 'iac-origin-${{ github.run_id }}-${{ github.run_attempt }}',
                           'path': '\n'.join(OWNER + '/' + name for name in
                                             ('subject.json', 'attestation.sigstore.json', 'source-inputs.json')),
                           'if-no-files-found': 'error', 'retention-days': 14}})
    assert all(len(step.get('run', '')) <= 18000 for step in steps)
    workflow = {'name': 'trusted infrastructure execution origin',
                'on': {'workflow_call': {'inputs': {'tested-source-revision': {'required': True, 'type': 'string'}}}},
                'permissions': {'contents': 'read'}, 'jobs': {'origin': {
                    'name': 'execution origin', 'runs-on': 'ubuntu-24.04', 'timeout-minutes': 5,
                    'permissions': {'contents': 'read', 'actions': 'read', 'pull-requests': 'read',
                                    'id-token': 'write', 'attestations': 'write'},
                    'env': {'PYTHONDONTWRITEBYTECODE': '1',
                            'TMPDIR': '${{ github.workspace }}/' + OWNER + '/process'}, 'steps': steps}}}
    return json.dumps(workflow, indent=2) + '\n'



def source_inputs(root=None):
    from scripts.inventory.repositories import ROOT
    from scripts.standards.ci import load_ci
    from scripts.validation.github.configuration import current
    root=ROOT if root is None else Path(root)
    local=['scripts/__init__.py','scripts/validation/__init__.py',
        *['scripts/validation/github/'+name for name in ['__init__.py','contracts.py','identity.py','receipts.py','evidence.py','source_inputs.py','collector.py']],
        'scripts/standards/__init__.py','scripts/standards/source.py','scripts/io/__init__.py','scripts/io/json.py','scripts/io/source.py',
        'scripts/execution/__init__.py','scripts/execution/inputs.py']
    result={name:(root/name).read_bytes() for name in local}
    checkout,*_=load_ci(root)
    paths=['__init__.py','contracts/__init__.py','contracts/discovery.py','contracts/population.py','contracts/coverage.py','contracts/partitioning.py',
        'contracts/layout.json','execution/__init__.py','execution/graph.py','reporting/__init__.py','reporting/artifacts.py','reporting/family.py']
    result.update({'bijux_ci/'+name:(checkout/'shared/bijux-ci/bijux_ci'/name).read_bytes() for name in paths})
    result['native.py']=(checkout/'shared/bijux-gh/ci/native.py').read_bytes()
    result['accepted-contract.json']=json.dumps(current(root),sort_keys=True,separators=(',',':')).encode()+b'\n'
    return result


def packet(root=None):
    values=source_inputs(root)
    return json.dumps({'files':{name:base64.b64encode(body).decode('ascii') for name,body in values.items()},
        'sha256':{name:hashlib.sha256(body).hexdigest() for name,body in values.items()}},sort_keys=True,separators=(',',':')).encode()


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',required=True,type=Path)
    parser.add_argument('--packet-output',type=Path)
    args=parser.parse_args();body=packet()
    if args.packet_output:args.packet_output.write_bytes(body)
    args.output.write_text(render(body))
