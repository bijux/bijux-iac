"""Retain exclusive local transition intents across processes and restarts."""
import hashlib
import json
import os
from pathlib import Path
import re


def encoded(value):
    return (json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False) + '\n').encode()


class IntentStore:
    """A pre-existing operator-owned directory is the trust and storage boundary."""

    def __init__(self, root):
        self.root = Path(root).absolute()
        if self.root.resolve() != self.root or not self.root.is_dir():
            raise ValueError('Intent root must be an existing ordinary directory')
        metadata = self.root.stat()
        if metadata.st_uid != os.getuid() or metadata.st_mode & 0o077:
            raise ValueError('Intent root must be private and owned by the current operator')
        self._directory = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        opened = os.fstat(self.directory)
        if (opened.st_dev, opened.st_ino) != (metadata.st_dev, metadata.st_ino):
            self.close()
            raise ValueError('Intent directory changed while opening')

    @property
    def directory(self):
        if self._directory is None:
            raise ValueError('Transition custody is closed')
        return self._directory

    def close(self):
        if self._directory is not None:
            os.close(self._directory)
            self._directory = None

    def __enter__(self):
        os.fstat(self.directory)
        return self

    def __exit__(self, *unused):
        self.close()

    def claim(self, proposal):
        digest = proposal.get('sha256')
        if not isinstance(digest, str) or not re.fullmatch('[0-9a-f]{64}', digest):
            raise ValueError('Intent needs a complete descriptor digest')
        payload = dict(proposal)
        del payload['sha256']
        canonical = json.dumps(payload, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()
        if hashlib.sha256(canonical).hexdigest() != digest:
            raise ValueError('Intent descriptor bytes differ from its digest')
        name = digest + '.intent.json'
        try:
            descriptor = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                                 0o600, dir_fd=self.directory)
        except FileExistsError:
            return False
        # An incomplete or uncertain intent remains claimed. Never unlink it on error.
        try:
            body = encoded({'state': 'claimed', 'descriptor': proposal})
            with os.fdopen(descriptor, 'wb') as stream:
                stream.write(body)
                stream.flush()
                os.fsync(stream.fileno())
            os.fsync(self.directory)
        except BaseException:
            raise
        return True

    def retain(self, record):
        body = encoded(record)
        identifier = hashlib.sha256(body).hexdigest() + '.observation.json'
        try:
            descriptor = os.open(identifier, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                                 0o600, dir_fd=self.directory)
        except FileExistsError:
            with os.fdopen(os.open(identifier, os.O_RDONLY | os.O_NOFOLLOW,
                                   dir_fd=self.directory), 'rb') as stream:
                if stream.read(len(body) + 1) != body:
                    raise ValueError('Retained observation has changed')
            return
        with os.fdopen(descriptor, 'wb') as stream:
            stream.write(body)
            stream.flush()
            os.fsync(stream.fileno())
        os.fsync(self.directory)
