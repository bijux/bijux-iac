"""Own one OCI-capable Buildx builder without selecting an ambient default."""
from __future__ import annotations

from pathlib import Path
import re
import uuid

from . import evidence
from .source import captured


def require(condition, message):
    if not condition:
        raise ValueError(message)


def locked_image():
    body, _ = captured(Path(__file__).with_name('builder.lock.json'))
    lock = evidence.decode(body)
    require(isinstance(lock, dict) and set(lock) == {'schema_version', 'repository', 'version', 'image'}
            and type(lock['schema_version']) is int and lock['schema_version'] == 1
            and lock['repository'] == 'moby/buildkit' and isinstance(lock['version'], str)
            and re.fullmatch(r'v[0-9]+\.[0-9]+\.[0-9]+', lock['version'])
            and isinstance(lock['image'], str) and re.fullmatch(r'moby/buildkit@sha256:[a-f0-9]{64}', lock['image']),
            'OCI builder requires its closed immutable BuildKit image lock')
    return lock


class Owned:
    def __init__(self, executable, run, output):
        self.executable = executable;self.run = run;self.output = Path(output)
        self.name = 'bijux-foundation-' + uuid.uuid4().hex
        self.lock = locked_image();self.created = False
        self.record = {'schema_version': 1, 'name': self.name, 'driver': 'docker-container',
                       'image': self.lock['image'], 'version': self.lock['version'],
                       'state': 'not-created', 'default_builder_changed': False}

    def retain(self):
        (self.output / 'builder.json').write_bytes(evidence.canonical(self.record))

    def __enter__(self):
        self.record['state'] = 'creation-attempted';self.retain()
        try:
            result = self.run('builder-create', [self.executable, 'buildx', 'create', '--name', self.name,
                '--driver', 'docker-container', '--driver-opt', 'image=' + self.lock['image']])
            require(result.decode().strip() == self.name, 'OCI builder creation did not acknowledge the exact owned name')
            self.created = True;self.record['state'] = 'created';self.retain()
            result = self.run('builder-inspect', [self.executable, 'buildx', 'inspect', self.name, '--bootstrap'])
            header = result.decode().split('\nNodes:', 1)[0]
            names = re.findall(r'^Name:\s+(\S+)\s*$', header, re.MULTILINE)
            drivers = re.findall(r'^Driver:\s+(\S+)\s*$', header, re.MULTILINE)
            require(names == [self.name] and drivers == ['docker-container'],
                    'OCI build must use its positively owned docker-container driver')
            self.record['state'] = 'ready';self.retain()
            return self
        except BaseException:
            if self.created:
                self.close()
            else:
                self.record['state'] = 'creation-unconfirmed';self.retain()
            raise

    def close(self):
        if not self.created:
            return
        try:
            self.run('builder-remove', [self.executable, 'buildx', 'rm', '--force', self.name],
                     timeout=30, check_source=False, retain_operation=False)
        except BaseException:
            self.record['state'] = 'removal-unconfirmed';self.retain()
            raise
        self.created = False;self.record['state'] = 'removed';self.retain()

    def __exit__(self, kind, error, traceback):
        self.close()
        return False
