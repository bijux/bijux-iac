"""Acquire the maintained proof verifier before executing reviewed runtime bytes."""
from __future__ import annotations

import argparse
import hashlib
import importlib
import importlib.util
import json
import os
from pathlib import Path, PurePosixPath
import platform
import re
import shlex
import stat
import subprocess
import sys
import tarfile
import tempfile
import urllib.parse
import urllib.request
import zipfile

from scripts.io.json import strict_json
from scripts.standards.source import require

ROOT = Path(__file__).resolve().parents[2]
LOCK = ROOT / 'configs/publication/gh-runtime.json'
VERSION = '2.107.0'
PLATFORMS = {'linux_amd64', 'darwin_arm64'}
MAX_ARCHIVE = 64 * 1024 * 1024
MAX_EXECUTABLE = 128 * 1024 * 1024
BASE_IMAGE = 'mcr.microsoft.com/playwright@sha256:6446946a1d9fd62d9ae501312a2d76a43ee688542b21622056a372959b65d63d'


def ordinary(path):
    path = Path(path).absolute()
    require(not any(item.is_symlink() for item in (path, *path.parents)), 'Verifier runtime paths must be ordinary')
    return path


def release(path=LOCK):
    path = ordinary(path)
    require(path.is_file() and path.stat().st_size <= 16384, 'Bounded verifier release lock is required')
    return release_value(strict_json(path.read_bytes()))


def release_value(value):
    require(isinstance(value, dict) and set(value) == {'schema', 'version', 'platforms'}
            and type(value['schema']) is int and value['schema'] == 1 and value['version'] == VERSION
            and isinstance(value['platforms'], dict) and set(value['platforms']) == PLATFORMS,
            'Complete reviewed verifier release is required')
    for target, row in value['platforms'].items():
        archive = 'gh_' + VERSION + ('_linux_amd64.tar.gz' if target == 'linux_amd64' else '_macOS_arm64.zip')
        require(isinstance(row, dict) and set(row) == {'archive', 'url', 'member', 'archive_sha256', 'executable_sha256'}
                and row['archive'] == archive and row['url'] == 'https://github.com/cli/cli/releases/download/v' + VERSION + '/' + archive
                and row['member'] == archive.removesuffix('.tar.gz').removesuffix('.zip') + '/bin/gh'
                and all(isinstance(row[key], str) and re.fullmatch('[a-f0-9]{64}', row[key])
                        for key in ('archive_sha256', 'executable_sha256')), 'Verifier platform identity differs')
    return value


def target_platform():
    target = {('Linux', 'x86_64'): 'linux_amd64', ('Linux', 'amd64'): 'linux_amd64',
              ('Darwin', 'arm64'): 'darwin_arm64'}.get((platform.system(), platform.machine()))
    require(target in PLATFORMS, 'Unsupported maintained verifier runtime platform')
    return target


def digest(path, maximum):
    path = ordinary(path)
    require(path.is_file() and path.stat().st_nlink == 1 and 0 < path.stat().st_size <= maximum,
            'Bounded ordinary verifier supply is required')
    return hashlib.sha256(path.read_bytes()).hexdigest()


class PublicRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, url):
        parsed = urllib.parse.urlsplit(url)
        require(parsed.scheme == 'https' and parsed.hostname in {'github.com', 'release-assets.githubusercontent.com', 'objects.githubusercontent.com'}
                and not parsed.username and not parsed.password and parsed.port is None,
                'Verifier supply redirect left reviewed public origins')
        return super().redirect_request(request, response, code, message, headers, url)


def fetch(url, destination):
    require(url in {row['url'] for row in release()['platforms'].values()}, 'Verifier supply URL is not reviewed')
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), PublicRedirect())
    with opener.open(urllib.request.Request(url, headers={'User-Agent': 'bijux-publication-runtime'}), timeout=60) as response:
        require(response.status == 200, 'Maintained verifier supply is unavailable')
        body = response.read(MAX_ARCHIVE + 1)
    require(0 < len(body) <= MAX_ARCHIVE, 'Verifier supply exceeds its limit')
    with destination.open('xb') as stream:
        stream.write(body)


def executable_bytes(path, row):
    # Never invoke a container parser until its complete reviewed digest passes.
    require(digest(path, MAX_ARCHIVE) == row['archive_sha256'], 'Verifier archive differs from reviewed supply')
    members = []
    if row['archive'].endswith('.zip'):
        with zipfile.ZipFile(path) as archive:
            rows = archive.infolist()
            require(0 < len(rows) <= 10000, 'Verifier archive census exceeds its limit')
            for item in rows:
                mode = stat.S_IFMT(item.external_attr >> 16)
                require(not item.flag_bits & 1 and mode in {0, stat.S_IFDIR, stat.S_IFREG}
                        and item.compress_type in {zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED}, 'Verifier archive contains unsafe members')
                members.append((item.filename, item.file_size, item.is_dir()))
            validate_members(members, row)
            body = archive.read(row['member'])
    else:
        with tarfile.open(path, mode='r:gz') as archive:
            rows = archive.getmembers()
            require(0 < len(rows) <= 10000 and all(item.isfile() or item.isdir() for item in rows),
                    'Verifier archive contains unsafe members')
            members = [(item.name, item.size, item.isdir()) for item in rows]
            validate_members(members, row)
            body = archive.extractfile(row['member']).read(MAX_EXECUTABLE + 1)
    require(0 < len(body) <= MAX_EXECUTABLE and hashlib.sha256(body).hexdigest() == row['executable_sha256'],
            'Verifier executable differs from reviewed supply')
    return body


def validate_members(members, row):
    names = [name for name, _, _ in members]
    prefix = row['member'].split('/')[0]
    require(len(set(names)) == len(names) and names.count(row['member']) == 1, 'Verifier archive members are ambiguous')
    require(all(name and not PurePosixPath(name).is_absolute() and '..' not in PurePosixPath(name).parts
                and '\\' not in name and PurePosixPath(name).parts[0] == prefix
                and 0 <= size <= MAX_EXECUTABLE for name, size, _ in members)
            and sum(size for _, size, _ in members) <= 256 * 1024 * 1024
            and not next(directory for name, _, directory in members if name == row['member']),
            'Verifier archive layout is unsafe or unbounded')


def version(executable):
    home = ordinary(executable.parent / 'home');home.mkdir(exist_ok=True)
    environment = {'PATH': '/usr/bin:/bin', 'LANG': 'C', 'LC_ALL': 'C', 'GH_PROMPT_DISABLED': '1',
                   'HOME': str(home), 'XDG_STATE_HOME': str(home / '.local/state'),
                   'GH_CONFIG_DIR': str(home / '.config/gh')}
    return subprocess.check_output([str(executable), '--version'], env=environment, text=True, timeout=30).splitlines()[0]


def install(root, lock, target, *, offline=False, download=fetch, execute=version):
    require(target in PLATFORMS and lock == release_value(lock), 'Unsupported verifier release')
    row = lock['platforms'][target]
    directory = ordinary(Path(root) / 'artifacts/publication/runtime' / target)
    directory.mkdir(parents=True, exist_ok=True)
    archive = ordinary(directory / row['archive']); executable = ordinary(directory / 'gh')
    receipt = ordinary(directory / 'installation.json')
    identity = {'schema': 1, 'version': VERSION, 'platform': target,
                'lock_sha256': hashlib.sha256(json.dumps(lock, sort_keys=True, separators=(',', ':')).encode()).hexdigest(),
                'archive_sha256': row['archive_sha256'], 'executable_sha256': row['executable_sha256']}
    if receipt.exists():
        require(receipt.is_file() and receipt.stat().st_size <= 16384 and strict_json(receipt.read_bytes()) == identity,
                'Cached verifier receipt differs; preserve it for recovery')
    if archive.exists():
        require(digest(archive, MAX_ARCHIVE) == row['archive_sha256'], 'Cached verifier archive differs; preserve it for recovery')
    if executable.exists():
        require(archive.exists() and digest(executable, MAX_EXECUTABLE) == row['executable_sha256'],
                'Cached verifier executable differs or lacks reviewed supply')
    else:
        with tempfile.TemporaryDirectory(prefix='verifier-install-', dir=directory) as staging:
            staging = Path(staging); selected = archive
            if not archive.exists():
                require(not offline, 'Maintained verifier supply is absent offline')
                selected = staging / archive.name; download(row['url'], selected)
            body = executable_bytes(selected, row)
            binary = staging / 'gh'; binary.write_bytes(body); binary.chmod(0o755)
            if selected != archive:
                os.replace(selected, archive)
            os.replace(binary, executable)
    require(digest(executable, MAX_EXECUTABLE) == row['executable_sha256'], 'Verifier bytes changed before execution')
    require(re.fullmatch(r'gh version ' + re.escape(VERSION) + r' \([^\n]+\)', execute(executable)),
            'Maintained verifier version differs from accepted proof tooling')
    if not receipt.exists():
        with receipt.open('x') as stream:
            stream.write(json.dumps(identity, indent=2) + '\n')
    return executable


def neutral_runtime(root):
    package = ordinary(Path(root) / '.bijux/shared/bijux-ci/bijux_ci/__init__.py')
    namespace = 'bijux_accepted_runtime_ci'
    if namespace not in sys.modules:
        spec = importlib.util.spec_from_file_location(namespace, package, submodule_search_locations=[str(package.parent)])
        module = importlib.util.module_from_spec(spec); sys.modules[namespace] = module; spec.loader.exec_module(module)
    require(Path(sys.modules[namespace].__file__) == package, 'Runtime owner namespace differs')
    bootstrap = importlib.import_module(namespace + '.runtime.bootstrap')
    require(bootstrap.read_lock()['base_image'] == BASE_IMAGE, 'Controller base differs from owning runtime lock')
    state = ordinary(Path(root) / 'artifacts/ci/runtime/installed.json')
    record = bootstrap.verify_installed(root, strict_json(state.read_bytes())) if state.exists() else bootstrap.install(root)
    return record


def prepare(root, *, github_hosted=False, offline=False):
    executable = install(root, release(), target_platform(), offline=offline)
    values = {}
    paths = [str(executable.parent)]
    if not github_hosted:
        record = neutral_runtime(root)
        paths.extend(str(Path(row['executable']).parent) for row in record['tools'].values())
        values.update(record['tools']['ruby']['environment'])
    baseline = os.environ['PATH'] if github_hosted else '/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin'
    values['PATH'] = os.pathsep.join([*paths, baseline])
    home = ordinary(root / 'artifacts/publication/runtime/home');home.mkdir(exist_ok=True)
    environment = {**values, 'LANG': 'C', 'LC_ALL': 'C', 'HOME': str(home),
                   'GH_CONFIG_DIR': str(home / '.config/gh'), 'XDG_STATE_HOME': str(home / '.local/state')}
    parser_identity = subprocess.check_output(['ruby', '-ryaml', '-rjson', '-e',
        'abort "parser version differs" unless RUBY_VERSION == "3.3.12" && YAML.respond_to?(:parse_stream) && YAML.respond_to?(:safe_load); puts JSON.generate(ruby:RUBY_VERSION,psych:Psych::VERSION)'],
        env=environment, text=True, timeout=30)
    subprocess.run([str(executable), 'attestation', 'verify', '--help'], env=environment,
                   stdout=subprocess.DEVNULL, check=True, timeout=30)
    destination = ordinary(root / 'artifacts/publication/runtime/env.sh')
    destination.write_text(''.join('export ' + key + '=' + shlex.quote(value) + '\n' for key, value in values.items()))
    (destination.parent / 'compatibility.json').write_text(json.dumps({'gh': VERSION,
        'parser': strict_json(parser_identity), 'publication_authorization': False}, indent=2) + '\n')
    if github_hosted:
        ordinary(Path(os.environ['GITHUB_ENV'])).open('a').write(''.join(key + '=' + value + '\n' for key, value in values.items()))
    return values


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--github-hosted', action='store_true')
    parser.add_argument('--offline', action='store_true')
    args = parser.parse_args()
    try:
        prepare(ROOT, github_hosted=args.github_hosted, offline=args.offline)
    except (OSError, ValueError, subprocess.SubprocessError, tarfile.TarError, zipfile.BadZipFile):
        raise SystemExit('Publication runtime refused; preserve its supply and receipt for recovery') from None
    print('Verified publication runtime; no publication authority granted')


if __name__ == '__main__':
    main()
