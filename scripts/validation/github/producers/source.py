"""Transport the exact common/review source closure without a candidate checkout."""
import hashlib
import json
import re
from scripts.standards.source import require
from scripts.validation.github.execution import PUBLIC_READ_AUTHENTICATION

def packet(root, config):
    """Capture only the owning producer and accepted neutral verifier dependencies."""
    import base64
    from pathlib import Path
    from scripts.standards.ci import load_ci
    from scripts.standards.source import ordinary
    from scripts.validation.github import source_inputs
    role = config['role']; require(role in {'common', 'review'}, 'Unknown producer packet role')
    require(getattr(source_inputs, 'PUBLIC_READ_AUTHENTICATION', None) == PUBLIC_READ_AUTHENTICATION,
            'Accepted explicit native public-source reader is required before packet integration')
    root = Path(root)
    pin = ordinary(root / '.github/standards/bijux-std.sha').read_text().strip()
    require(pin == config['standard'], 'Producer packet must use its actual accepted standard pin')
    standard, *_ = load_ci(root)
    local = ['scripts/__init__.py', 'scripts/validation/__init__.py',
             'scripts/validation/github/__init__.py', 'scripts/validation/github/execution.py',
             'scripts/validation/github/producers/__init__.py', 'scripts/validation/github/producers/source.py',
             'scripts/validation/github/contracts.py', 'scripts/validation/github/source_inputs.py',
             'scripts/standards/__init__.py', 'scripts/standards/source.py',
             'scripts/io/__init__.py', 'scripts/io/json.py', 'scripts/io/source.py',
             'scripts/execution/__init__.py', 'scripts/execution/inputs.py']
    local += ['scripts/validation/github/' + role + '/' + name
              for name in ('__init__.py', 'contracts.py', 'collector.py')]
    if role == 'common': local.append('scripts/validation/github/common/identity.py')
    files = {name: ordinary(root / name).read_bytes() for name in local}
    neutral = ['__init__.py', 'contracts/__init__.py', 'contracts/discovery.py','contracts/population.py',
               'contracts/coverage.py', 'contracts/partitioning.py', 'contracts/layout.json',
               'execution/__init__.py', 'execution/graph.py', 'reporting/__init__.py',
               'reporting/artifacts.py', 'reporting/family.py']
    files.update({'bijux_ci/' + name: ordinary(standard / 'shared/bijux-ci/bijux_ci' / name).read_bytes()
                  for name in neutral})
    files['native.py'] = ordinary(standard / 'shared/bijux-gh/ci/native.py').read_bytes()
    if role == 'review': files['reviews.py'] = ordinary(standard / 'shared/bijux-gh/policy/reviews.py').read_bytes()
    files['accepted-contract.json'] = (json.dumps(config, sort_keys=True, separators=(',', ':')) + '\n').encode()
    return (json.dumps({'files': {name: base64.b64encode(body).decode() for name, body in files.items()},
                        'sha256': {name: hashlib.sha256(body).hexdigest() for name, body in files.items()}},
                       sort_keys=True, separators=(',', ':')) + '\n').encode()


def render_origin(packet_bytes, *, role):
    """Render a checkout-free callee from a bounded, fully hashed source packet."""
    import base64
    import gzip
    from pathlib import PurePosixPath
    from scripts.io.json import strict_json
    from scripts.validation.github.origin import ATTEST, UPLOAD
    require(role in {'common', 'review'}, 'Unknown producer origin role')
    value = strict_json(packet_bytes)
    require(isinstance(value, dict) and set(value) == {'files', 'sha256'}
            and isinstance(value['files'], dict) and set(value['files']) == set(value['sha256'])
            and 0 < len(value['files']) <= 1000 and len(packet_bytes) <= 4 * 1024 * 1024
            and {'accepted-contract.json', 'scripts/validation/github/' + role + '/collector.py',
                 'scripts/validation/github/execution.py'} <= set(value['files']),
            'Complete bounded producer source packet is required')
    for name, encoded in value['files'].items():
        path = PurePosixPath(name)
        require(not path.is_absolute() and path.as_posix() == name
                and all(part not in {'', '.', '..'} for part in name.split('/'))
                and re.fullmatch(r'[A-Za-z0-9_./-]+', name)
                and hashlib.sha256(base64.b64decode(encoded, validate=True)).hexdigest() == value['sha256'][name],
                'Producer packet member path or digest differs')
    raw = json.dumps(value, sort_keys=True, separators=(',', ':')).encode()
    compressed = gzip.compress(raw, mtime=0); encoded = base64.b64encode(compressed).decode()
    chunks = [encoded[index:index + 12000] for index in range(0, len(encoded), 12000)]
    owner = 'artifacts/native-producers/' + role + '/origin'; steps = []
    for index, chunk in enumerate(chunks):
        steps.append({'name': 'Retain reviewed producer source ' + str(index + 1), 'shell': 'bash',
                      'run': 'set -euo pipefail\nmkdir -p ' + owner + '/transport ' + owner + '/process\n'
                      + "cat > " + owner + '/transport/part-' + str(index) + " <<'BIJUX_SOURCE'\n" + chunk + '\nBIJUX_SOURCE\n'})
    script = '''set -euo pipefail
python3 -B - <<'BIJUX_SOURCE'
import base64,gzip,hashlib,json,re
from pathlib import Path,PurePosixPath
root=Path(OWNER);transport=root/'transport'
encoded=''.join((transport/('part-'+str(index))).read_text().strip() for index in range(CHUNKS))
compressed=base64.b64decode(encoded,validate=True)
assert len(compressed)==SIZE and hashlib.sha256(compressed).hexdigest()==DIGEST
raw=gzip.decompress(compressed)
assert len(raw)==RAW_SIZE and hashlib.sha256(raw).hexdigest()==RAW_DIGEST
value=json.loads(raw);assert set(value)=={'files','sha256'} and set(value['files'])==set(value['sha256'])
source=root/'source';source.mkdir()
for name,encoded in value['files'].items():
    path=PurePosixPath(name)
    assert not path.is_absolute() and path.as_posix()==name
    assert all(part not in {'','.','..'} for part in name.split('/')) and re.fullmatch(r'[A-Za-z0-9_./-]+',name)
    body=base64.b64decode(encoded,validate=True);assert hashlib.sha256(body).hexdigest()==value['sha256'][name]
    target=source/name;target.parent.mkdir(parents=True,exist_ok=True)
    with target.open('xb') as stream:stream.write(body)
(root/'source-inputs.json').write_text(json.dumps(value['sha256'],sort_keys=True)+'\\n')
BIJUX_SOURCE
'''
    # Replace the longer tokens first; fixed source literals never enter a shell expression.
    for key, replacement in [('RAW_DIGEST', repr(hashlib.sha256(raw).hexdigest())), ('RAW_SIZE', str(len(raw))),
                             ('DIGEST', repr(hashlib.sha256(compressed).hexdigest())), ('SIZE', str(len(compressed))),
                             ('CHUNKS', str(len(chunks))), ('OWNER', repr(owner))]:
        script = script.replace(key, replacement)
    steps.append({'name': 'Verify complete producer source transport before execution', 'shell': 'bash', 'run': script})
    environment = {'GH_TOKEN': '${{ github.token }}', 'PYTHONPATH': '${{ github.workspace }}/' + owner + '/source'}
    if role == 'common': environment['TESTED_SOURCE_REVISION'] = '${{ inputs.tested-source-revision }}'
    steps += [{'name': 'Independently collect complete ' + role + ' execution', 'shell': 'bash', 'env': environment,
               'run': 'set -euo pipefail\npython3 -B -m scripts.validation.github.' + role + '.collector\n'},
              {'name': 'Attest verified read-only producer subject', 'id': 'attest', 'uses': ATTEST,
               'with': {'subject-path': owner + '/subject.json', 'show-summary': False}},
              {'name': 'Retain public verification bundle', 'shell': 'bash',
               'env': {'BUNDLE_PATH': '${{ steps.attest.outputs.bundle-path }}'},
               'run': 'set -euo pipefail\ntest -f "$BUNDLE_PATH"\ncp "$BUNDLE_PATH" ' + owner + '/attestation.sigstore.json\n'},
              {'name': 'Retain public producer and source identities', 'uses': UPLOAD,
               'with': {'name': 'iac-' + role + '-origin-${{ github.run_id }}-${{ github.run_attempt }}',
                        'path': '\n'.join(owner + '/' + name for name in ('subject.json', 'source-inputs.json', 'attestation.sigstore.json')),
                        'if-no-files-found': 'error', 'retention-days': 14}}]
    require(all(len(step.get('run', '')) <= 18000 for step in steps), 'Producer step exceeds the source transport bound')
    return {'name': 'trusted ' + role + ' producer execution origin',
            'on': {'workflow_call': {'inputs': {'tested-source-revision': {'required': True, 'type': 'string'}}} if role == 'common' else {}},
            'permissions': {'contents': 'read'}, 'jobs': {'origin': {'name': 'execution origin',
                'runs-on': 'ubuntu-24.04', 'timeout-minutes': 5,
                'permissions': {'contents': 'read', 'actions': 'read', 'pull-requests': 'read',
                                'id-token': 'write', 'attestations': 'write'},
                'env': {'PYTHONDONTWRITEBYTECODE': '1', 'TMPDIR': '${{ github.workspace }}/' + owner + '/process'},
                'steps': steps}}}


def signed_main(role):
    """Execute only the transported owning collector and retain its complete source sidecar."""
    import os
    from pathlib import Path, PurePosixPath
    from scripts.io.json import strict_json
    from scripts.standards.source import ordinary
    from bijux_ci.reporting.family import population
    from native import NativeAPI
    require(role in {'common', 'review'}, 'Unknown producer collector role')
    root = Path(__file__).resolve().parents[4]
    output = Path('artifacts/native-producers') / role / 'origin'
    require(not any(path.is_symlink() for path in (output, *output.parents)), 'Producer output path cannot follow aliases')
    sidecar = ordinary(output / 'source-inputs.json').read_bytes(); hashes = strict_json(sidecar)
    require(isinstance(hashes, dict) and hashes and len(hashes) <= 1000, 'Complete producer source identity sidecar required')
    for name, digest in hashes.items():
        path = PurePosixPath(name)
        require(isinstance(name, str) and path.as_posix() == name and not path.is_absolute()
                and all(part not in {'', '.', '..'} for part in name.split('/'))
                and re.fullmatch(r'[A-Za-z0-9_./-]+', name)
                and isinstance(digest, str) and re.fullmatch(r'[a-f0-9]{64}', digest)
                and ordinary(root / name).stat().st_nlink == 1
                and hashlib.sha256((root / name).read_bytes()).hexdigest() == digest,
                'Transported producer source bytes or membership changed')
    entries = list(root.rglob('*'))
    require(all(not path.is_symlink() and (path.is_file() or path.is_dir()) for path in entries)
            and {path.relative_to(root).as_posix() for path in entries if path.is_file()} == set(hashes),
            'Transported producer source has omitted or unexpected members')
    config = strict_json(ordinary(root / 'accepted-contract.json').read_bytes())
    api = NativeAPI(os.environ['GITHUB_REPOSITORY'], os.environ['GH_TOKEN'])
    if role == 'common':
        from scripts.validation.github.common.collector import collect
        value = collect(api, dict(os.environ), config, population=population)
    else:
        import reviews
        from scripts.validation.github.review.collector import collect
        value = collect(api, dict(os.environ), config, population=population, reviews_module=reviews)
    value.update(source_inputs=hashes, source_inputs_sha256=hashlib.sha256(sidecar).hexdigest())
    body = (json.dumps(value, sort_keys=True, separators=(',', ':')) + '\n').encode()
    require(0 < len(body) <= 16 * 1024 * 1024, 'Public producer subject exceeds its bound')
    publish(output, body)
    return value


def publish(output, body):
    """Publish one complete subject exclusively; an interruption retains pending evidence."""
    import os
    from pathlib import Path
    import tempfile
    output = Path(output)
    require(isinstance(body, bytes) and 0 < len(body) <= 16 * 1024 * 1024
            and output.is_dir() and not any(path.is_symlink() for path in (output, *output.parents)),
            'Bounded ordinary subject publication directory required')
    with tempfile.NamedTemporaryFile(prefix='subject-pending-', dir=output, delete=False) as stream:
        pending = Path(stream.name); stream.write(body); stream.flush(); os.fsync(stream.fileno())
    descriptor = os.open(output, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.link(pending, output / 'subject.json', follow_symlinks=False)
        os.fsync(descriptor)
        pending.unlink(); os.fsync(descriptor)
    finally:
        os.close(descriptor)
