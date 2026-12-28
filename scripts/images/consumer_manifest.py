"""Bind and package only the public offline implementation from immutable Git objects."""
from __future__ import annotations

import argparse
import hashlib
import io
import json
from pathlib import Path
import tarfile

from scripts.consumer.contracts import VERSION, payload_files
from scripts.standards.source import git


def manifest(directory):
    files = {name: hashlib.sha256(path.read_bytes()).hexdigest()
             for name, path in sorted(payload_files(directory).items())}
    text = json.dumps({'schema_version': 1, 'version': VERSION, 'files': files}, sort_keys=True, indent=2) + '\n'
    return text, files


def archive_context(root, revision, output, text, files):
    revision = git(root, 'rev-parse', '--verify', '--end-of-options', revision + '^{commit}')
    prefix = 'scripts/consumer/'
    expected = {'scripts/' + name for name in files} | {prefix + 'resources/manifest.json'}
    tracked = set(git(root, 'ls-tree', '-r', '--name-only', '-z', revision, '--', prefix).split('\0')) - {''}
    if tracked != {name for name in expected if name.startswith(prefix)}:
        raise ValueError('committed consumer population differs from its reviewed source manifest')
    if git(root, 'show', revision + ':' + prefix + 'resources/manifest.json', binary=True) != text.encode():
        raise ValueError('committed consumer manifest differs from the requested implementation')
    blobs = {}
    for path in sorted(expected | {'images/consumer/Dockerfile', 'LICENSE'}):
        entry = git(root, 'ls-tree', revision, '--', path).split()
        if not entry or entry[0] != '100644':
            raise ValueError('consumer archive accepts only regular source/resource files')
        content = git(root, 'show', revision + ':' + path, binary=True)
        name = path.removeprefix('scripts/')
        if name in files and hashlib.sha256(content).hexdigest() != files[name]:
            raise ValueError('committed consumer content differs from manifest')
        blobs[path] = content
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
        archive_context(root, args.revision, args.archive, text, files)


if __name__ == '__main__':
    main()
