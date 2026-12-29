"""Observe an already admitted immutable image; inventory is not release approval.

The caller first verifies OCI/configuration and executable source parity. The fixed
reader receives no host mounts or credentials. Bundled source recipes are reported
separately from installed runtime components; neither inventory nor declared licence
text establishes third-party compliance, package provenance or a vulnerability scan.
"""
from __future__ import annotations

import hashlib
import re
import time
from urllib.parse import quote

from consumer import ConsumerError
from consumer.runtime import contracts as runtime
from . import contracts, oci
from .qualification import canonical, decode

MAX_APK_BYTES = 4 * 1024 * 1024
MAX_PACKAGES = 4096
MAX_DISTRIBUTIONS = 1024
MAX_SOURCE_FILES = 20000
MAX_SOURCE_BYTES = 64 * 1024 * 1024
COMMANDS = ('pip', 'pip2', 'pip3', 'pip3.11', 'pip3.12', 'pip3.13', 'pip3.14', 'uv', 'uvx',
            'node', 'nodejs', 'npm', 'npx', 'corepack', 'cargo', 'rustc', 'rustup', 'cargo-nextest',
            'pytest', 'playwright', 'chromium', 'chromium-browser', 'firefox', 'google-chrome')
MODULES = ('pip', 'ensurepip', 'pytest', 'playwright', 'selenium')
FORBIDDEN_APK = {'py3-pip', 'py3-setuptools', 'py3-wheel', 'nodejs', 'nodejs-current', 'npm',
                 'cargo', 'rust', 'rustup', 'chromium', 'chromium-chromedriver', 'firefox',
                 'geckodriver', 'py3-pytest'}
FORBIDDEN_DISTRIBUTIONS = {'pip', 'ensurepip', 'setuptools', 'wheel', 'nodeenv', 'nodejs', 'npm',
                           'cargo', 'rustc', 'pytest', 'pytest-playwright', 'playwright', 'selenium', 'pyppeteer'}
ROOTS = {'bijux/bijux-std': '/opt/bijux-std/source/shared',
         'bijux/bijux-iac': '/usr/local/lib/python3.14/site-packages/scripts'}


def require(condition, message):
    if not condition:
        raise ConsumerError(message)


def ordinary_text(value, limit=1024):
    return isinstance(value, str) and 0 < len(value) <= limit and all(32 <= ord(char) < 127 for char in value)


def parse_apk_database(body, platform):
    require(isinstance(body, str) and 0 < len(body.encode('utf-8')) <= MAX_APK_BYTES
            and '\r' not in body and '\0' not in body, 'installed APK database is unavailable or oversized')
    expected_arch = {'linux/arm64': 'aarch64', 'linux/amd64': 'x86_64'}[platform]
    packages = {};blocks = body.strip('\n').split('\n\n')
    require(0 < len(blocks) <= MAX_PACKAGES, 'installed APK package population is invalid')
    for block in blocks:
        fields = {}
        for line in block.splitlines():
            require(len(line) >= 2 and re.fullmatch(r'[A-Za-z0-9]', line[0]) and line[1] == ':'
                    and not any(ord(char) < 32 or ord(char) == 127 for char in line),
                    'installed APK database contains malformed record bytes')
            key, value = line[0], line[2:]
            if key in ('P', 'V', 'A', 'L', 'T'):
                require(key not in fields, 'installed APK database repeats a package identity field')
                fields[key] = value
        required = {'P', 'V', 'A', 'L'}
        require(required <= set(fields), 'installed APK record lacks required identity fields')
        virtual = (fields['P'] == '.python-rundeps' and fields.get('T') == 'virtual meta package'
                   and fields['A'] == 'noarch' and fields['L'] == ''
                   and not any(line.startswith(('F:', 'M:', 'R:', 'a:', 'Z:')) for line in block.splitlines()))
        require((virtual or re.fullmatch(r'[a-z0-9][a-z0-9+_.-]{0,199}', fields['P']))
                and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9+_.:~\-]{0,199}', fields['V'])
                and fields['A'] in (expected_arch, 'noarch') and (virtual or ordinary_text(fields['L'])),
                'installed APK record lacks a complete supported name/version/architecture/licence identity')
        require(fields['P'] not in packages, 'installed APK database duplicates a package')
        packages[fields['P']] = {'name': fields['P'], 'version': fields['V'], 'architecture': fields['A'],
                                'declared_license': fields['L'] if not virtual else None, 'virtual_meta_package': virtual,
                                'installed_record_sha256': hashlib.sha256(block.encode()).hexdigest()}
    return [packages[key] for key in sorted(packages)]


# This source-owned program reads only fixed image locations; no shell, installs,
# candidate-derived expressions or filesystem layer extraction are involved.
READER = r'''import hashlib,importlib.metadata,importlib.util,json,os,pathlib,platform,shutil,stat,sys
commands=json.loads(sys.argv[1]);modules=json.loads(sys.argv[2]);source=pathlib.Path(sys.argv[3])
def regular(path,limit):
 for parent in path.parents:
  if not stat.S_ISDIR(parent.lstat().st_mode):raise ValueError("aliased payload parent")
 fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
 with os.fdopen(fd,"rb") as stream:
  info=os.fstat(stream.fileno())
  if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or info.st_size>limit:raise ValueError("invalid payload file")
  body=stream.read(limit+1)
  if len(body)!=info.st_size:raise ValueError("changed payload bytes")
 return body,stat.S_IMODE(info.st_mode)
apk,_=regular(pathlib.Path("/lib/apk/db/installed"),4194304)
distributions=[]
for dist in importlib.metadata.distributions():
 if len(distributions)>=1024:raise ValueError("oversized distribution population")
 metadata=dist.metadata
 body=dist.read_text("METADATA") or dist.read_text("PKG-INFO")
 if body is None or len(body.encode())>1048576:raise ValueError("missing distribution metadata")
 distributions.append({"name":metadata.get("Name"),"version":metadata.get("Version"),
  "declared_license":metadata.get("License-Expression") or metadata.get("License"),
  "metadata_sha256":hashlib.sha256(body.encode()).hexdigest()})
if not stat.S_ISDIR(source.lstat().st_mode):raise ValueError("source data is unavailable or aliased")
manifest={};total=0
for parent,dirs,files in os.walk(source,followlinks=False):
 dirs.sort();files.sort()
 for directory in dirs:
  if not stat.S_ISDIR((pathlib.Path(parent)/directory).lstat().st_mode):raise ValueError("aliased source directory")
 for filename in files:
  path=pathlib.Path(parent)/filename;body,mode=regular(path,16777216);total+=len(body)
  if len(manifest)>=20000 or total>67108864:raise ValueError("source data exceeds census bound")
  manifest[path.relative_to(source).as_posix()]={"sha256":hashlib.sha256(body).hexdigest(),"size":len(body),"mode":mode}
value={"schema_version":1,"apk_database":apk.decode("utf-8"),
 "python":{"version":platform.python_version(),"implementation":platform.python_implementation(),
           "machine":platform.machine(),"sys_platform":sys.platform},
 "distributions":distributions,"commands":{name:shutil.which(name) for name in commands},
 "modules":{name:importlib.util.find_spec(name) is not None for name in modules},
 "source_data":{"root":str(source),"manifest":manifest}}
body=json.dumps(value,sort_keys=True,separators=(",",":"),allow_nan=False).encode()
if len(body)>8388608:raise ValueError("payload observation exceeds output bound")
sys.stdout.buffer.write(body+b"\n")
'''


def normalized_distributions(value):
    require(isinstance(value, list) and len(value) <= MAX_DISTRIBUTIONS,
            'installed Python distribution census is missing or oversized')
    result = {}
    for row in value:
        require(isinstance(row, dict) and set(row) == {'name', 'version', 'declared_license', 'metadata_sha256'}
                and ordinary_text(row['name'], 200) and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*', row['name'])
                and ordinary_text(row['version'], 200) and isinstance(row['metadata_sha256'], str)
                and re.fullmatch(r'[a-f0-9]{64}', row['metadata_sha256'])
                and (row['declared_license'] is None or (isinstance(row['declared_license'], str)
                    and 0 < len(row['declared_license']) <= 65536
                    and all(ord(char) >= 32 or char in '\n\r\t' for char in row['declared_license']))),
                'installed Python distribution metadata is incomplete')
        name = re.sub(r'[-_.]+', '-', row['name']).lower()
        require(name not in result, 'installed Python distributions duplicate one normalized name')
        result[name] = {**row, 'normalized_name': name}
    return [result[name] for name in sorted(result)]


def source_census(value, repository):
    require(isinstance(value, dict) and set(value) == {'root', 'manifest'} and value['root'] == ROOTS[repository]
            and isinstance(value['manifest'], dict) and 0 < len(value['manifest']) <= MAX_SOURCE_FILES,
            'source recipe/implementation census is unavailable')
    total = 0;recipes = [];implementation = [];javascript = []
    for name, row in sorted(value['manifest'].items()):
        contracts.relative_file(name)
        require(isinstance(row, dict) and set(row) == {'sha256', 'size', 'mode'}
                and isinstance(row['sha256'], str) and re.fullmatch(r'[a-f0-9]{64}', row['sha256'])
                and type(row['size']) is int and 0 <= row['size'] <= 16 * 1024 * 1024
                and type(row['mode']) is int and row['mode'] in (0o644, 0o755),
                'source recipe/implementation file descriptor is invalid')
        total += row['size']
        require(total <= MAX_SOURCE_BYTES, 'source recipe/implementation byte census is oversized')
        active = repository == 'bijux/bijux-iac' or name.startswith('bijux-checks/consumer/') or name == 'bijux-checks/bijux-std.py'
        (implementation if active else recipes).append(name)
        if not active and name.rsplit('.', 1)[-1] in ('js', 'mjs', 'cjs', 'ts', 'tsx', 'jsx'):
            javascript.append(name)
    return {'root': value['root'], 'file_count': len(value['manifest']), 'total_bytes': total,
            'manifest_sha256': hashlib.sha256(canonical(value['manifest'])).hexdigest(),
            'consumer_implementation_files': implementation, 'source_recipe_files': recipes,
            'javascript_source_recipe_files': javascript,
            'classification': 'bundled source recipes are data; their language does not establish installed runtimes'}


def sbom_for(repository, source, version, platform, packages, distributions, python, source_data):
    components = []
    for row in packages:
        purl = 'pkg:apk/alpine/' + quote(row['name'], safe='') + '@' + quote(row['version'], safe='') + '?arch=' + row['architecture']
        component = {'type': 'library', 'bom-ref': purl, 'name': row['name'], 'version': row['version'], 'purl': purl,
                           'properties': [{'name': 'bijux:apk:architecture', 'value': row['architecture']},
                                          {'name': 'bijux:apk:virtual-meta-package', 'value': str(row['virtual_meta_package']).lower()},
                                          {'name': 'bijux:apk:installed-record-sha256', 'value': row['installed_record_sha256']}]}
        if row['declared_license'] is not None:
            component['licenses'] = [{'license': {'name': row['declared_license']}}]
        components.append(component)
    for row in distributions:
        purl = 'pkg:pypi/' + quote(row['normalized_name'], safe='') + '@' + quote(row['version'], safe='')
        component = {'type': 'library', 'bom-ref': purl, 'name': row['name'], 'version': row['version'], 'purl': purl,
                     'properties': [{'name': 'bijux:python:metadata-sha256', 'value': row['metadata_sha256']}]}
        if row['declared_license'] is not None:
            component['licenses'] = [{'license': {'name': row['declared_license']}}]
        components.append(component)
    python_ref = 'pkg:generic/python@' + python['version'] + '?arch=' + platform.split('/')[1]
    components.append({'type': 'application', 'bom-ref': python_ref, 'name': 'python',
                       'version': python['version'], 'purl': python_ref})
    return {'bomFormat': 'CycloneDX', 'specVersion': '1.6', 'version': 1,
            'metadata': {'component': {'type': 'application', 'bom-ref': repository + '@' + source,
                                      'name': repository.split('/')[1], 'version': version,
                                      'externalReferences': [{'type': 'vcs', 'url': 'https://github.com/' + repository + '/commit/' + source}]},
                         'properties': [{'name': 'bijux:platform', 'value': platform},
                                        {'name': 'bijux:source-revision', 'value': source},
                                        {'name': 'bijux:source-census-sha256', 'value': source_data['manifest_sha256']},
                                        {'name': 'bijux:scope', 'value': 'installed APK/Python components and root source; no vulnerability or licence-compliance verdict'}]},
            'components': sorted(components, key=lambda row: row['bom-ref'])}


def observe(image_digest, platform, *, repository, source_revision, version, engine='docker', run_owned=None, execution_image=None):
    """Caller-proven graph/configuration precedes this readonly runtime observation."""
    owned = contracts.profile(repository)
    runtime.digest(image_digest);runtime.revision(source_revision)
    execution_image = image_digest if execution_image is None else runtime.digest(execution_image)
    require(platform in owned['platforms'], 'payload observation platform is unsupported')
    require(isinstance(version, str) and re.fullmatch(r'(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)', version),
            'payload observation version is not an exact stable semantic version')
    require(isinstance(engine, str) and engine and all(ord(char) >= 32 for char in engine),
            'payload observation container engine is unavailable')
    if run_owned is None:
        try:
            from consumer.runtime.engine import execute_owned
        except ImportError as error:
            raise ConsumerError('owned-container execution capability is unavailable; payload observation remains held') from error
        run_owned = execute_owned
    require(callable(run_owned), 'payload observation requires the bounded owned-container execution capability')
    arguments = ['create', '--pull=never', '--platform', platform, '--network=none', '--read-only',
                 '--cap-drop=ALL', '--security-opt=no-new-privileges', '--pids-limit=64', '--memory=512m',
                 '--cpus=2', '--user=65532:65532', '--tmpfs', '/tmp:rw,noexec,nosuid,nodev,size=16m',
                 '--entrypoint', 'python', execution_image, '-I', '-c', READER,
                 canonical(COMMANDS).decode(), canonical(MODULES).decode(), ROOTS[repository]]
    started = time.monotonic();result = run_owned(engine, arguments)
    require(isinstance(result, tuple) and len(result) == 2 and type(result[1]) is int and result[1] == 0,
            'payload reader failed; no complete inventory was observed')
    raw, _ = result;value = decode(raw)
    require(set(value) == {'schema_version', 'apk_database', 'python', 'distributions', 'commands', 'modules', 'source_data'}
            and type(value['schema_version']) is int and value['schema_version'] == 1,
            'payload reader returned an incomplete or unexpected census')
    packages = parse_apk_database(value['apk_database'], platform)
    distributions = normalized_distributions(value['distributions'])
    python = value['python']
    require(isinstance(python, dict) and set(python) == {'version', 'implementation', 'machine', 'sys_platform'}
            and python['implementation'] == 'CPython' and python['sys_platform'] == 'linux'
            and isinstance(python['version'], str) and re.fullmatch(r'3\.14\.[0-9]+', python['version'])
            and python['machine'] in ({'arm64', 'aarch64'} if platform == 'linux/arm64' else {'amd64', 'x86_64'}),
            'observed Python runtime/platform differs from the qualified foundation contract')
    require(isinstance(value['commands'], dict) and set(value['commands']) == set(COMMANDS)
            and all(path is None or ordinary_text(path, 512) for path in value['commands'].values())
            and isinstance(value['modules'], dict) and set(value['modules']) == set(MODULES)
            and all(type(present) is bool for present in value['modules'].values()),
            'forbidden-runtime census is missing or malformed')
    forbidden = {'commands': sorted(name for name, path in value['commands'].items() if path is not None),
                 'modules': sorted(name for name, present in value['modules'].items() if present),
                 'apk_packages': sorted(row['name'] for row in packages if row['name'] in FORBIDDEN_APK),
                 'python_distributions': sorted(row['normalized_name'] for row in distributions if row['normalized_name'] in FORBIDDEN_DISTRIBUTIONS)}
    require(not any(forbidden.values()), 'payload contains forbidden installed runtime tools or packages: ' + str(forbidden))
    source_data = source_census(value['source_data'], repository)
    sbom = sbom_for(repository, source_revision, version, platform, packages, distributions, python, source_data)
    return {'schema_version': 1, 'status': 'observed', 'repository': repository, 'source_revision': source_revision,
            'version': version, 'image_digest': image_digest, 'execution_image': execution_image, 'platform': platform, 'python': python,
            'apk_database_sha256': hashlib.sha256(value['apk_database'].encode()).hexdigest(),
            'apk_packages': packages, 'python_distributions': distributions, 'forbidden_runtime': forbidden,
            'source_data': source_data, 'sbom': sbom, 'sbom_sha256': hashlib.sha256(canonical(sbom)).hexdigest(),
            'reader_stdout_sha256': hashlib.sha256(raw).hexdigest(), 'captured_reader_document': value,
            'seconds': time.monotonic() - started,
            'producer_approval': False, 'registry_verified': False, 'vulnerability_scan': False,
            'third_party_license_compliance_verified': False}
