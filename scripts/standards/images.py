"""Load executable-image APIs from independently verified accepted Std bytes."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path, PurePosixPath
import stat

from scripts.io.source import source_bytes
from scripts.standards.source import acquire_std_source, clean_checkout, commit_id, git, require

LOADER = 'bijux-gh/scripts/foundation_image/source.py'
MAX_MEMBERS = 4096
MAX_TOTAL = 64 * 1024 * 1024


def checksum_rows(body):
    rows = {}
    for line in body.decode().splitlines():
        parts = line.split()
        require(len(parts) == 2, 'Managed checksum manifest has malformed rows')
        digest, name = parts
        path = PurePosixPath(name)
        require(len(digest) == 64 and all(char in '0123456789abcdef' for char in digest)
                and name not in rows and not path.is_absolute() and path.as_posix() == name
                and all(part not in {'', '.', '..'} for part in path.parts)
                and '\\' not in name and not any(ord(char) < 32 for char in name),
                'Managed checksum identity is malformed or repeated')
        rows[name] = digest
    require(0 < len(rows) <= MAX_MEMBERS, 'Complete bounded managed checksum manifest required')
    return rows


def directory_digest(root):
    """Match the maintained historical directory digest without running source."""
    root = Path(root).absolute()
    require(root.resolve() == root and root.is_dir(), 'Managed directory is unavailable or aliased')
    files = {}; total = 0
    ignored = {'__pycache__', '.mypy_cache', '.pytest_cache', '.ruff_cache'}
    def unavailable(error):
        raise error
    for parent, folders, names in os.walk(root, followlinks=False, onerror=unavailable):
        for name in folders + names:
            path = Path(parent) / name; info = path.lstat()
            require(not path.is_symlink() and (stat.S_ISDIR(info.st_mode)
                    or stat.S_ISREG(info.st_mode) and info.st_nlink == 1),
                    'Managed checksum input contains an alias or special member')
        folders[:] = [name for name in folders if name not in ignored]
        for name in names:
            if name == '.DS_Store' or name.endswith(('.pyc', '.pyo')):
                continue
            path = Path(parent) / name; relative = path.relative_to(root).as_posix()
            require('\\' not in relative and not any(ord(char) < 32 for char in relative),
                    'Managed checksum input has an ambiguous filename')
            body = source_bytes(path); total += len(body)
            files[relative] = hashlib.sha256(body).hexdigest()
            require(len(files) <= MAX_MEMBERS and total <= MAX_TOTAL,
                    'Managed checksum population exceeds its source bound')
    raw = ''.join(digest + '  ./' + name + '\n' for name, digest in sorted(files.items())).encode()
    return hashlib.sha256(raw).hexdigest()


def shared_files(checkout, revision):
    """Match captured physical bytes and modes to the exact committed Git tree."""
    tree = git(checkout, 'ls-tree', '-rz', '--full-tree', revision, '--', 'shared', binary=True)
    result = {}; total = 0
    for row in filter(None, tree.split(b'\0')):
        header, name = row.split(b'\t', 1); mode, kind, oid = header.decode().split()
        name = name.decode(); relative = PurePosixPath(name)
        require(kind == 'blob' and mode in {'100644', '100755'} and name.startswith('shared/')
                and relative.as_posix() == name and '..' not in relative.parts and '\\' not in name
                and not any(ord(char) < 32 for char in name) and name not in result,
                'Accepted shared source has an unsupported physical tree member')
        path = Path(checkout) / name; body = source_bytes(path); total += len(body)
        require(hashlib.sha1(b'blob ' + str(len(body)).encode() + b'\0' + body).hexdigest() == oid
                and bool(path.stat().st_mode & 0o111) == (mode == '100755'),
                'Accepted shared bytes or execute intent differ from their Git identity')
        result[name] = body
        require(len(result) <= MAX_MEMBERS and total <= MAX_TOTAL,
                'Accepted shared source exceeds its finite loader bound')
    require(result, 'Complete accepted shared source is unavailable')
    return result


def verify_managed(root, committed):
    owned = checksum_rows(committed['shared/shared-dir-sha256.txt'])
    local = checksum_rows(source_bytes(root / '.bijux/shared/shared-dir-sha256.txt'))
    require({'shared/bijux-checks', 'shared/bijux-gh'} <= set(local),
            'Image API requires both managed consumer and GitHub package checksums')
    for name, digest in local.items():
        require(name in owned and digest == owned[name] and name.startswith('shared/')
                and len(PurePosixPath(name).parts) == 2,
                'Managed directory manifest differs from its accepted source')
        require(directory_digest(root / '.bijux' / name) == digest,
                'Managed directory bytes differ from their accepted checksum')
    files = checksum_rows(source_bytes(root / '.github/bijux-std-shared.sha256'))
    for name, digest in files.items():
        require(name.startswith(('.github/', '.bijux/shared/'))
                and hashlib.sha256(source_bytes(root / name)).hexdigest() == digest,
                'Managed workflow checksum differs before executable image API loading')


def load_api(root, *, checkout=None):
    root = Path(root).absolute()
    clean_checkout(root, git(root, 'rev-parse', 'HEAD'))
    revision = commit_id(source_bytes(root / '.github/standards/bijux-std.sha').decode().strip())
    if checkout is None:
        checkout = acquire_std_source(root, revision)
    else:
        checkout = clean_checkout(checkout, revision)
        require(git(checkout, 'remote', 'get-url', 'origin') in {
            'https://github.com/bijux/bijux-std', 'https://github.com/bijux/bijux-std.git'},
            'Supplied image API checkout must have its fixed official accepted origin')
    committed = shared_files(checkout, revision)
    require('shared/' + LOADER in committed,
            'Accepted Std pin has no executable image API; no local source fallback is permitted')
    verify_managed(root, committed)
    namespace = {'__file__': str(Path(checkout) / 'shared' / LOADER),
                 '__name__': 'bijux_accepted_foundation_source'}
    exec(compile(committed['shared/' + LOADER], namespace['__file__'], 'exec'), namespace)
    names = (['bijux-checks/consumer/' + name for name in namespace['CONSUMER_MODULES']]
             + ['bijux-gh/scripts/foundation_image/' + name
                for name in (*namespace['API_MODULES'], 'source.py', *namespace.get('RESOURCE_FILES', ()))]
             + list(namespace.get('EXTERNAL_FILES', ())))
    expected = {name: hashlib.sha256(committed['shared/' + name]).hexdigest() for name in names}
    api = namespace['load_api'](Path(checkout) / 'shared', expected_source_files=expected)
    require(api.api_schema_version == 1 and api.source_files == expected,
            'Owning image API returned a different captured source contract')
    return checkout, api
