"""Deny the retired provider in the owning Linux validation container."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import socket
import stat
import subprocess
import sys

HOSTS = ('gitlab.com', 'registry.gitlab.com', 'altssh.gitlab.com')


def require(condition, message):
    if not condition:
        raise ValueError(message)


def block(root: Path, hosts: Path = Path('/etc/hosts')) -> dict:
    root = Path(root).absolute()
    require(sys.platform == 'linux' and root == root.resolve(), 'Owning Linux checkout is required')
    require(not any(os.environ.get(key) for key in ('HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY',
                                                   'http_proxy', 'https_proxy', 'all_proxy')),
            'Provider-unavailable validation cannot use an ambient proxy')
    output = root / 'artifacts/ci/runtime/gitlab-unavailable.json'
    require(not output.exists() and not any(p.is_symlink() for p in (output, *output.parents)),
            'Preserve previous provider-unavailable evidence and refuse output aliases')
    before = hosts.lstat()
    require(stat.S_ISREG(before.st_mode) and before.st_nlink == 1 and before.st_size < 1024 * 1024
            and not any(p.is_symlink() for p in (hosts, *hosts.parents)), 'Ordinary bounded hosts file is required')
    original = hosts.read_bytes()
    for line in original.decode().splitlines():
        row = line.split('#', 1)[0].split()
        if row and set(row[1:]) & set(HOSTS):
            require(row[0] == '127.0.0.1', 'Conflicting retired-provider resolver mapping')
    with hosts.open('ab') as stream:
        opened = os.fstat(stream.fileno())
        require((opened.st_dev, opened.st_ino) == (before.st_dev, before.st_ino), 'Hosts file changed before isolation')
        stream.write(('\n127.0.0.1 ' + ' '.join(HOSTS) + '\n').encode())
        stream.flush()
        os.fsync(stream.fileno())
    rows = []
    for host in HOSTS:
        addresses = sorted({row[4][0] for row in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)})
        require(addresses == ['127.0.0.1'], 'Retired-provider resolver denial is unavailable')
        try:
            connection = socket.create_connection((host, 443), timeout=3)
        except OSError:
            rows.append({'host': host, 'addresses': addresses, 'connection': 'unavailable'})
        else:
            connection.close()
            raise ValueError('Retired-provider connection unexpectedly available')
    environment = {key: value for key, value in os.environ.items()
                   if key in {'PATH', 'HOME', 'LANG', 'LC_ALL', 'TMPDIR'}}
    environment.update(GIT_TERMINAL_PROMPT='0', GIT_CONFIG_NOSYSTEM='1',
                       GIT_CONFIG_GLOBAL='/dev/null', GIT_CONFIG_SYSTEM='/dev/null')
    query = subprocess.run(['git', '-c', 'credential.helper=', 'ls-remote',
                            'https://gitlab.com/bijux-oss/bijux-std.git', 'HEAD'],
                           env=environment, capture_output=True, timeout=10)
    require(query.returncode != 0, 'Retired-provider Git transport unexpectedly available')
    result = {'schema_version': 1, 'provider': 'gitlab', 'status': 'unavailable', 'hosts': rows,
              'git_fetch_exit': query.returncode, 'scope': 'current-linux-validation-container',
              'provider_settings_changed': False}
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open('x') as stream:
        stream.write(json.dumps(result, indent=2) + '\n')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    args = parser.parse_args()
    block(args.root)


if __name__ == '__main__':
    main()
