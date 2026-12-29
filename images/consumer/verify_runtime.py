"""Verify locked archive bytes before installation and the installed runtime after it."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import platform
import sys


def require(condition, message):
    if not condition:
        raise ValueError(message)


def installed_matches(locked, installed, architecture):
    # An unchanged noarch data package may retain the base image's native DB
    # architecture. Native executable packages must still match exactly.
    admitted = {locked['architecture']}
    if locked['architecture'] == 'noarch':
        admitted.add(architecture)
    return installed.get('V') == locked['version'] and installed.get('A') in admitted


def verify(directory: Path, architecture: str, *, installed=False):
    lock = json.loads((directory / 'runtime.lock.json').read_bytes())
    expected = lock['platforms'][architecture]
    require(platform.machine() == expected['apk_architecture'], 'Runtime architecture differs from the locked platform')
    require(platform.python_version() == lock['base']['python'], 'Python runtime differs from the locked base')
    require(Path('/etc/alpine-release').read_text().strip() == lock['base']['alpine'], 'Alpine runtime differs from the locked base')
    packages = directory / 'apks' / architecture
    require({p.name for p in packages.iterdir()} == {p['filename'] for p in expected['packages']},
            'Locked APK population is missing or unexpected')
    for row in expected['packages']:
        path = packages / row['filename']
        require(not path.is_symlink() and path.is_file() and path.stat().st_nlink == 1
                and path.stat().st_size == row['size']
                and hashlib.sha256(path.read_bytes()).hexdigest() == row['sha256'], 'Locked APK bytes differ')
    if installed:
        records = {}
        for block in Path('/lib/apk/db/installed').read_text().split('\n\n'):
            fields = dict(line.split(':', 1) for line in block.splitlines() if ':' in line)
            if 'P' in fields:
                require(fields['P'] not in records, 'Installed package identity is duplicated')
                records[fields['P']] = fields
        for row in expected['packages']:
            item = records.get(row['name'], {})
            require(installed_matches(row, item, expected['apk_architecture']),
                    'Installed package version or architecture differs from the archive lock: ' + row['name'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory', type=Path, required=True)
    parser.add_argument('--architecture', choices=('arm64', 'amd64'), required=True)
    parser.add_argument('--installed', action='store_true')
    args = parser.parse_args()
    try:
        verify(args.directory, args.architecture, installed=args.installed)
    except (ValueError, OSError, KeyError) as error:
        raise SystemExit(str(error)) from None
