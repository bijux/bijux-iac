"""Bind and package only the public offline implementation from immutable Git objects."""
from __future__ import annotations

import argparse
import hashlib
import io
import json
from pathlib import Path
import re
import tarfile
import urllib.request

from scripts.consumer.contracts import VERSION, payload_files
from scripts.standards.source import git


def manifest(directory):
    files = {name: hashlib.sha256(path.read_bytes()).hexdigest()
             for name, path in sorted(payload_files(directory).items())}
    text = json.dumps({'schema_version': 1, 'version': VERSION, 'files': files}, sort_keys=True, indent=2) + '\n'
    return text, files


def runtime_archives(lock_body, cache):
    """Materialize the exact locked Alpine packages before the offline build."""
    lock = json.loads(lock_body)
    expected_names = {'apk-tools', 'libapk', 'busybox', 'busybox-binsh', 'ssl_client', 'sqlite-libs'}
    if lock.get('schema_version') != 1 or set(lock.get('platforms', {})) != {'amd64', 'arm64'}:
        raise ValueError('unsupported image runtime lock')
    result = {}
    for platform, apk_arch in (('amd64', 'x86_64'), ('arm64', 'aarch64')):
        row = lock['platforms'][platform]
        packages = row.get('packages', [])
        if row.get('apk_architecture') != apk_arch or len(packages) != len(expected_names) or {p['name'] for p in packages} != expected_names:
            raise ValueError('runtime package population differs from the locked image')
        for package in packages:
            name, version = package['name'], package['version']
            filename = name + '-' + version + '.apk'
            if (not re.fullmatch(r'[a-z0-9][a-z0-9.-]*', version)
                    or package['filename'] != filename
                    or package['architecture'] not in {apk_arch, 'noarch'}
                    or package['url'] != 'https://cdn.alpinelinux.org/v3.25/main/' + apk_arch + '/' + filename
                    or type(package['size']) is not int or not 0 < package['size'] <= 16 * 1024 * 1024
                    or not re.fullmatch(r'[a-f0-9]{64}', package['sha256'])):
                raise ValueError('invalid locked runtime package')
            path = cache / platform / filename
            if any(part.is_symlink() for part in (path, *path.parents)):
                raise ValueError('runtime cache cannot follow symbolic links')
            if path.exists():
                if not path.is_file() or path.stat().st_size != package['size']:
                    raise ValueError('cached runtime package has the wrong type or size')
                body = path.read_bytes()
            else:
                with urllib.request.urlopen(package['url'], timeout=30) as response:
                    body = response.read(package['size'] + 1)
                if len(body) != package['size'] or hashlib.sha256(body).hexdigest() != package['sha256']:
                    raise ValueError('downloaded runtime package differs from its lock')
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open('xb') as stream:
                    stream.write(body)
            if len(body) != package['size'] or hashlib.sha256(body).hexdigest() != package['sha256']:
                raise ValueError('cached runtime package differs from its lock')
            result['apks/' + platform + '/' + filename] = body
    return result


def archive_context(root, revision, output, text, files, cache):
    revision = git(root, 'rev-parse', '--verify', '--end-of-options', revision + '^{commit}')
    prefix = 'scripts/consumer/'
    expected = {'scripts/' + name for name in files} | {prefix + 'resources/manifest.json'}
    tracked = set(git(root, 'ls-tree', '-r', '--name-only', '-z', revision, '--', prefix).split('\0')) - {''}
    if tracked != {name for name in expected if name.startswith(prefix)}:
        raise ValueError('committed consumer population differs from its reviewed source manifest')
    if git(root, 'show', revision + ':' + prefix + 'resources/manifest.json', binary=True) != text.encode():
        raise ValueError('committed consumer manifest differs from the requested implementation')
    blobs = {}
    for path in sorted(expected | {'images/consumer/Dockerfile', 'images/consumer/runtime.lock.json',
                                   'images/consumer/verify_runtime.py', 'LICENSE'}):
        entry = git(root, 'ls-tree', revision, '--', path).split()
        if not entry or entry[0] != '100644':
            raise ValueError('consumer archive accepts only regular source/resource files')
        content = git(root, 'show', revision + ':' + path, binary=True)
        name = path.removeprefix('scripts/')
        if name in files and hashlib.sha256(content).hexdigest() != files[name]:
            raise ValueError('committed consumer content differs from manifest')
        if path == 'images/consumer/Dockerfile':
            marker = b'@BIJUX_IAC_REVISION@'
            if content.count(marker) != 1:
                raise ValueError('consumer Dockerfile revision marker is missing or ambiguous')
            blobs['Dockerfile'] = content.replace(marker, revision.encode('ascii'))
        elif path.startswith('images/consumer/'):
            blobs[path.removeprefix('images/consumer/')] = content
        else:
            blobs[path] = content
    blobs.update(runtime_archives(blobs['runtime.lock.json'], cache))
    output = Path(output).absolute()
    if any(parent.is_symlink() for parent in (output, *output.parents)):
        raise ValueError('image context cannot follow symbolic links')
    if not output.is_relative_to(root / 'artifacts'):
        raise ValueError('image context must be written under repository artifacts')
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open('xb') as stream:
        with tarfile.open(fileobj=stream, mode='w', format=tarfile.USTAR_FORMAT) as archive:
            for path, content in blobs.items():
                member = tarfile.TarInfo(path)
                member.size, member.mode = len(content), 0o644
                archive.addfile(member, io.BytesIO(content))


def main(argv=None):
    parser = argparse.ArgumentParser()
    operation = parser.add_mutually_exclusive_group()
    operation.add_argument('--write', action='store_true')
    operation.add_argument('--archive', type=Path)
    parser.add_argument('--revision', default='HEAD')
    parser.add_argument('--apk-cache', type=Path)
    args = parser.parse_args(argv)
    root = Path(__file__).resolve().parents[2]
    directory = root / 'scripts/consumer'
    text, files = manifest(directory)
    destination = directory / 'resources/manifest.json'
    if args.write:
        destination.write_text(text)
    elif destination.is_symlink() or not destination.is_file() or destination.read_text() != text:
        raise ValueError('consumer source manifest differs; regenerate explicitly with --write')
    if args.archive:
        cache = (args.apk_cache or root / 'artifacts/consumer-image/apks').absolute()
        if not cache.is_relative_to(root / 'artifacts'):
            raise ValueError('runtime cache must be under repository artifacts')
        archive_context(root, args.revision, args.archive, text, files, cache)


if __name__ == '__main__':
    main()
