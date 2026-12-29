"""Bounded OCI archive transport and deterministic platform-index assembly."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path, PurePosixPath
import shutil
import tarfile

from . import contracts, evidence, oci

MAX_MEMBERS = 4096


def require(condition, message):
    if not condition:
        raise ValueError(message)


def fresh_directory(path):
    path = Path(path).absolute()
    require(not path.exists() and not path.is_symlink() and path == path.resolve(),
            'image transport destination must be a fresh physical directory')
    require(all(not p.is_symlink() for p in path.parents), 'image transport parent aliases are unavailable')
    path.mkdir(parents=True)
    return path


def extract(archive, destination, *, layout_only=True):
    """No aliases, duplicate members, special files or unbounded decompression."""
    archive = Path(archive).absolute()
    info = oci.ordinary(archive)
    require(info.st_size <= contracts.MAX_LAYOUT_BYTES, 'image transport archive exceeds its byte bound')
    output = fresh_directory(destination)
    names = set();total = 0
    with archive.open('rb') as stream, tarfile.open(fileobj=stream, mode='r|*') as bundle:
        for member in bundle:
            name = member.name.removeprefix('./').rstrip('/')
            if not name and member.isdir():
                continue
            path = PurePosixPath(name)
            require(name and path.as_posix() == name and not path.is_absolute()
                    and all(part not in ('.', '..') for part in path.parts)
                    and '\\' not in name and not any(ord(c) < 32 for c in name), 'image archive member escapes its destination')
            require(name not in names and len(names) < MAX_MEMBERS, 'image archive has duplicate or excessive members')
            names.add(name)
            if layout_only:
                require(name in {'oci-layout', 'index.json', 'blobs', 'blobs/sha256'}
                        or (name.startswith('blobs/sha256/') and len(path.parts) == 3
                            and len(path.name) == 64 and all(c in '0123456789abcdef' for c in path.name)),
                        'image archive contains members outside its pure OCI layout')
            target = output / path
            require(member.isdir() or member.isfile(), 'image archive aliases and special files are unavailable')
            require(not target.exists(), 'image archive member collides with an existing path')
            if member.isdir():
                target.mkdir(parents=True)
                continue
            total += member.size
            require(0 <= member.size <= contracts.MAX_BLOB_BYTES and total <= contracts.MAX_LAYOUT_BYTES,
                    'image archive expanded bytes exceed the admitted transfer domain')
            target.parent.mkdir(parents=True, exist_ok=True)
            source = bundle.extractfile(member)
            require(source is not None, 'image archive file bytes are unavailable')
            with target.open('xb') as sink:
                remaining = member.size
                while remaining:
                    block = source.read(min(1024 * 1024, remaining))
                    require(block, 'image archive member is truncated')
                    sink.write(block);remaining -= len(block)
                sink.flush();os.fsync(sink.fileno())
            target.chmod(0o755 if member.mode & 0o111 else 0o644)
    return output


def archive(directory, output):
    """Retain exact file bytes with deterministic semantic modes and timestamps."""
    directory = Path(directory).absolute();output = Path(output).absolute()
    require(not output.exists() and not output.is_symlink() and directory not in output.parents,
            'image archive output already exists or overlaps its input')
    paths = sorted(directory.rglob('*'))
    require(len(paths) <= MAX_MEMBERS and output not in paths, 'image archive population is excessive or recursive')
    with output.open('xb') as stream, tarfile.open(fileobj=stream, mode='w', format=tarfile.PAX_FORMAT) as bundle:
        for path in paths:
            relative = path.relative_to(directory).as_posix()
            info = oci.ordinary(path, directory=path.is_dir())
            member = tarfile.TarInfo(relative);member.uid = member.gid = 0;member.mtime = 0
            if path.is_dir():
                member.type = tarfile.DIRTYPE;member.mode = 0o755;bundle.addfile(member)
            else:
                member.size = info.st_size;member.mode = 0o755 if info.st_mode & 0o111 else 0o644
                with path.open('rb') as body:
                    bundle.addfile(member, body)
    return output


def merge(layouts, output, *, repository, source_revision, version, expected_digests):
    """Add only an index; executable platform/config/layer bytes are never rebuilt."""
    owned = contracts.profile(repository)
    require(isinstance(layouts, dict) and set(layouts) == set(owned['platforms'])
            and isinstance(expected_digests, dict) and set(expected_digests) == set(layouts),
            'index assembly requires each independently tested supported platform')
    target = fresh_directory(output);(target/'blobs/sha256').mkdir(parents=True)
    members = [];reports = {}
    for platform in sorted(layouts):
        root = Path(layouts[platform])
        report = oci.inspect_layout(root, expected_repository=repository, expected_source=source_revision,
            expected_version=version, expected_platforms=[platform], expected_index=expected_digests[platform])
        row = report['platforms'][platform];reports[platform] = report
        os_name, arch = platform.split('/')
        members.append({'mediaType': evidence.decode(row['manifest_json'].encode())['mediaType'],
            'digest': row['manifest_digest'], 'size': row['manifest_size'],
            'platform': {'os': os_name, 'architecture': arch}})
        used = {row['manifest_digest'], row['configuration_digest'], *(layer['digest'] for layer in row['layers'])}
        for digest in used:
            name = digest.split(':')[1];source = root/'blobs/sha256'/name;destination = target/'blobs/sha256'/name
            if destination.exists():
                require(hashlib.sha256(destination.read_bytes()).hexdigest() == name, 'common OCI blob changed during index assembly')
            else:
                shutil.copyfile(source, destination)
    raw = evidence.canonical({'schemaVersion': 2, 'mediaType': 'application/vnd.oci.image.index.v1+json', 'manifests': members})
    (target/'index.json').write_bytes(raw)
    (target/'oci-layout').write_bytes(evidence.canonical({'imageLayoutVersion': '1.0.0'}))
    digest = 'sha256:' + hashlib.sha256(raw).hexdigest()
    graph = oci.inspect_layout(target, expected_repository=repository, expected_source=source_revision,
            expected_version=version, expected_platforms=owned['platforms'], expected_index=digest)
    return {'layout': target, 'graph': graph, 'tested_platform_graphs': reports,
            'rebuild_performed': False, 'parent_index_verified': True}
