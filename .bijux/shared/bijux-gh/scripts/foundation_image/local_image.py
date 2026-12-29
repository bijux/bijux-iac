"""Load an admitted OCI graph into a classic Docker image store by exact config ID."""
from __future__ import annotations

import hashlib
import io
import json
import os
from pathlib import Path
import stat
import tarfile

from . import contracts, oci


def require(condition, message):
    if not condition:
        raise ValueError(message)


def identity(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns, info.st_nlink)


def member(name, size):
    value = tarfile.TarInfo(name)
    value.size = size; value.mode = 0o644; value.mtime = 0
    value.uid = value.gid = 0; value.uname = value.gname = ''
    return value


class DigestReader:
    def __init__(self, stream):
        self.stream = stream; self.digest = hashlib.sha256(); self.size = 0

    def read(self, size=-1):
        value = self.stream.read(size)
        self.digest.update(value); self.size += len(value)
        return value


def add_file(archive, path, digest, size, name):
    contracts.digest(digest)
    require(type(size) is int and 0 < size <= oci.MAX_BLOB, 'loaded image blob size is invalid')
    before = oci.ordinary(path)
    require(before.st_size == size, 'loaded image blob size differs from its admitted graph')
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), 'rb') as stream:
        opened = os.fstat(stream.fileno())
        require(stat.S_ISREG(opened.st_mode) and identity(before) == identity(opened),
                'loaded image blob changed before its read')
        reader = DigestReader(stream)
        archive.addfile(member(name, size), reader)
        after = os.fstat(stream.fileno())
        require(reader.size == size and 'sha256:' + reader.digest.hexdigest() == digest
                and identity(opened) == identity(after) == identity(oci.ordinary(path)),
                'loaded image blob changed or differs from its admitted digest')


def load(layout_root, graph, platforms, output, *, engine, run):
    """Import graph bytes without tags and verify each engine config before use."""
    root = Path(layout_root).absolute(); output = Path(output).absolute()
    require(root == root.resolve() and output == output.resolve() and not output.is_relative_to(root) and not output.exists()
            and not output.is_symlink() and all(not path.is_symlink() for path in (output.parent, *output.parents)),
            'loaded image archive requires physical input and a fresh output')
    require(isinstance(graph, dict) and graph.get('status') == 'verified'
            and isinstance(graph.get('platforms'), dict)
            and isinstance(platforms, (tuple, list)) and platforms
            and len(platforms) == len(set(platforms))
            and set(platforms).issubset(graph['platforms'])
            and all(platform in contracts.PLATFORMS for platform in platforms)
            and callable(run) and isinstance(engine, str) and engine,
            'loaded image requires distinct admitted graph platforms')
    for path in (root, root / 'blobs', root / 'blobs/sha256'):
        oci.ordinary(path, directory=True)
    raw_status = run('docker-store', [engine, 'info', '--format', '{{json .DriverStatus}}'])
    status = json.loads(raw_status)
    require(isinstance(status, list) and all(isinstance(row, list) and len(row) == 2
            and all(isinstance(value, str) for value in row) for row in status),
            'Docker image-store identity is unavailable')
    drivers = [value for name, value in status if name == 'driver-type']
    require(len(drivers) <= 1 and (not drivers or drivers[0] == 'io.containerd.snapshotter.v1'),
            'Docker image-store type is unsupported')
    containerd = bool(drivers)
    rows = []; blobs = {}; expected = {}
    for platform in platforms:
        row = graph['platforms'][platform]
        raw_manifest = row['manifest_json'].encode(); raw_config = row['configuration_json'].encode()
        require(len(raw_manifest) == row['manifest_size'] and oci.identity(raw_manifest) == row['manifest_digest']
                and len(raw_config) == row['configuration_size'] and oci.identity(raw_config) == row['configuration_digest'],
                'loaded image graph documents differ from their admitted identities')
        manifest = oci.document(raw_manifest); configuration = oci.document(raw_config)
        config = manifest.get('config', {})
        require(config.get('digest') == row['configuration_digest'] and config.get('size') == len(raw_config)
                and manifest.get('layers') == row['layers'] and isinstance(row['layers'], list)
                and configuration.get('os') == 'linux' and configuration.get('architecture') == platform.split('/')[1]
                and isinstance(configuration.get('config'), dict), 'loaded image graph differs from its admitted platform')
        config_name = row['configuration_digest'].split(':')[1] + '.json'
        blobs[config_name] = (row['configuration_digest'], len(raw_config))
        layers = []
        for layer in row['layers']:
            require(isinstance(layer, dict), 'loaded image layer descriptor is invalid')
            digest = layer.get('digest'); contracts.digest(digest)
            name = digest.split(':')[1] + '/layer.tar'
            value = (digest, layer.get('size'))
            require(name not in blobs or blobs[name] == value, 'loaded image layer identity conflicts')
            blobs[name] = value; layers.append(name)
        rows.append({'Config': config_name, 'RepoTags': [], 'Layers': layers})
        expected[platform] = (row['manifest_digest'] if containerd else row['configuration_digest'],
                              configuration['config'])
    require(len(blobs) <= oci.MAX_BLOBS and sum(size for _, size in blobs.values()) <= oci.MAX_TOTAL,
            'loaded image archive exceeds its bounded graph')
    output.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(output, mode='x', format=tarfile.PAX_FORMAT) as archive:
        if containerd:
            files = graph.get('members')
            require(isinstance(files, dict) and {'oci-layout', 'index.json'}.issubset(files)
                    and len(files) <= oci.MAX_BLOBS + 2,
                    'verified OCI member census is unavailable')
            actual_files = set()
            for path in root.rglob('*'):
                relative = path.relative_to(root).as_posix()
                if path.is_dir() and not path.is_symlink():
                    require(relative in {'blobs', 'blobs/sha256'}, 'unexpected OCI layout directory')
                    oci.ordinary(path, directory=True)
                else:
                    actual_files.add(relative)
            require(actual_files == set(files), 'OCI layout membership changed before image loading')
            for name, row in sorted(files.items()):
                require(name in {'oci-layout', 'index.json'} or
                        (name.startswith('blobs/sha256/') and len(name) == len('blobs/sha256/') + 64),
                        'unexpected OCI layout member')
                require(isinstance(row, dict), 'OCI layout member identity is unavailable')
                add_file(archive, root / name, row.get('sha256'), row.get('size'), name)
        else:
            for name, (digest, size) in sorted(blobs.items()):
                add_file(archive, root / 'blobs/sha256' / digest.split(':')[1], digest, size, name)
            manifest = json.dumps(rows, sort_keys=True, separators=(',', ':')).encode()
            archive.addfile(member('manifest.json', len(manifest)), io.BytesIO(manifest))
    run('load-image', [engine, 'load', '--input', str(output)])
    result = {}
    for platform in platforms:
        digest, config = expected[platform]
        argv = [engine, 'image', 'inspect']
        if containerd:
            argv += ['--platform', platform]
        raw = run('inspect-loaded-' + platform.split('/')[1], [*argv, digest])
        observed = json.loads(raw)
        require(isinstance(observed, list) and len(observed) == 1 and isinstance(observed[0], dict),
                'loaded image inspect result is invalid')
        image = observed[0]
        require(image.get('Id') == digest and image.get('Os') == 'linux'
                and image.get('Architecture') == platform.split('/')[1]
                and isinstance(image.get('Config'), dict)
                and all(image['Config'].get(key) == value for key, value in config.items()),
                'loaded image identity or executable configuration differs from the admitted graph')
        result[platform] = digest
    return result
