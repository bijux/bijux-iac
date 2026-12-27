"""Validate receipt archives as bounded data; never extract or execute their contents."""
from __future__ import annotations
import hashlib
import io
import json
from pathlib import PurePosixPath
import stat
import zipfile
from ..contracts.discovery import require
MAX_ARCHIVE_BYTES=32*1024*1024
MAX_EXPANDED_BYTES=64*1024*1024
MAX_MEMBER_BYTES=16*1024*1024
MAX_MEMBERS=1024


def archive_members(data: bytes, *, allowed_members, reserve=None) -> dict:
    require(isinstance(data, bytes) and 0 < len(data) <= MAX_ARCHIVE_BYTES, 'Native archive byte count is unbounded')
    require(isinstance(allowed_members,set) and allowed_members,'Exact source-owned artifact member allowlist is required')
    files, modes, names, directories, total = {}, {}, set(), set(), 0
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            entries = archive.infolist()
            require(0 < len(entries) <= MAX_MEMBERS, 'Native archive member count is unbounded')
            for info in entries:
                require('\x00' not in info.orig_filename, 'Native artifact member contains an embedded null')
                name = info.filename[:-1] if info.is_dir() else info.filename
                require(name and len(name) <= 4096 and '\\' not in name and ':' not in name
                        and not any(ord(character) < 32 or ord(character) == 127 for character in name)
                        and not PurePosixPath(name).is_absolute()
                        and all(part not in ('', '.', '..') and len(part) <= 255 for part in name.split('/'))
                        and len(name.split('/')) <= 32, 'Unsafe native artifact member path')
                require(name not in names, 'Duplicate native artifact member')
                names.add(name)
                mode = info.external_attr >> 16
                kind = stat.S_IFMT(mode)
                require(kind in ((0, stat.S_IFDIR) if info.is_dir() else (0, stat.S_IFREG)), 'Native artifact links and special members are refused')
                require(not info.flag_bits & 1 and info.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED), 'Unsupported native artifact compression or encryption')
                require(0 <= info.file_size <= MAX_MEMBER_BYTES, 'Native artifact member is oversized')
                if info.is_dir():
                    require(info.file_size == 0, 'Native archive directory has a body')
                    directories.add(name)
                    continue
                total += info.file_size
                require(total <= MAX_EXPANDED_BYTES, 'Native artifact expansion exceeds byte limit')
                if reserve is not None:
                    reserve(info.file_size)
                body = archive.read(info)
                require(len(body) == info.file_size, 'Native archive member size changed')
                files[name] = body
                modes[name] = 0o755 if mode & 0o111 else 0o644
                directories.update(str(parent) for parent in PurePosixPath(name).parents if str(parent) != '.')
            require(set(files)==allowed_members, 'Native artifact member population differs from its exact owner allowlist')
            for name in names:
                require(not any(str(parent) in files for parent in PurePosixPath(name).parents if str(parent) != '.'),
                        'Native artifact file/directory ownership collides')
            require(not set(files) & directories, 'Native artifact file/directory ownership collides')
    except (zipfile.BadZipFile, EOFError, RuntimeError, NotImplementedError, OSError):
        raise ValueError('Native artifact archive body is corrupt or unsupported') from None
    hashes = {name: hashlib.sha256(body).hexdigest() for name, body in sorted(files.items())}
    return {'files': files, 'modes': modes, 'directories': sorted(directories), 'files_sha256': hashes, 'archive_sha256': hashlib.sha256(data).hexdigest(),
            'archive_bytes': len(data), 'expanded_bytes': total,
            'members_sha256': hashlib.sha256(json.dumps(hashes, sort_keys=True, separators=(',', ':')).encode()).hexdigest()}
