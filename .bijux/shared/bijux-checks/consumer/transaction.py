"""Exclusive reviewed application with durable, explicit crash recovery."""
from __future__ import annotations

from contextlib import contextmanager
import fcntl
import os
from pathlib import Path
import shutil
import uuid

from . import ConsumerError, declaration, ownership

JOURNAL = 'artifacts/bijux-std/transactions/active'


def artifact_path(root: Path, relative: str) -> Path:
    path = root / relative
    for member in (path, *path.parents):
        if member == root:
            break
        if member.is_symlink() or (member.exists() and not member.is_dir()):
            raise ConsumerError('transaction storage requires regular directories')
    return path


@contextmanager
def exclusive(root: Path):
    directory = artifact_path(root, 'artifacts/bijux-std/transactions')
    directory.mkdir(parents=True, exist_ok=True)
    lock = directory / 'writer.lock'
    declaration.regular(lock)
    with lock.open('a+b') as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ConsumerError('another standards update or recovery owns this root') from error
        try:
            yield
        finally:
            fcntl.flock(stream, fcntl.LOCK_UN)


def store(path: Path, body: bytes, executable=False, *, mode=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('xb') as stream:
        stream.write(body)
        stream.flush()
        os.fchmod(stream.fileno(), mode if mode is not None else 0o755 if executable else 0o644)
        os.fsync(stream.fileno())
    sync_directory(path.parent)


def sync_directory(path: Path):
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def sync_ancestors(path: Path, root: Path):
    for directory in (path, *path.parents):
        sync_directory(directory)
        if directory == root:
            return
    raise ConsumerError('durability boundary does not contain the consumer root')


def install(staged: Path, destination: Path):
    destination.parent.mkdir(parents=True, exist_ok=True)
    os.replace(staged, destination)
    sync_directory(destination.parent)


def recover_locked(root: Path) -> dict:
    directory = artifact_path(root, JOURNAL)
    if not directory.exists():
        return {'schema': 1, 'status': 'unchanged', 'restored_paths': []}
    record = declaration.json_file(directory / 'journal.json')
    info = root.stat()
    if (not isinstance(record, dict) or set(record) != {'schema', 'root_identity', 'changes', 'created_directories'}
            or type(record['schema']) is not int or record['schema'] != 1
            or record['root_identity'] != [info.st_dev, info.st_ino]
            or not isinstance(record['changes'], list) or not isinstance(record['created_directories'], list)):
        raise ConsumerError('recovery journal does not bind this physical consumer root')
    seen = set()
    for index, change in enumerate(record['changes']):
        if (not isinstance(change, dict) or set(change) != {'path', 'before', 'after', 'before_mode'}
                or change['path'] in seen or type(change['before_mode']) is not int
                or not 0 <= change['before_mode'] <= 0o777):
            raise ConsumerError('recovery journal has invalid or repeated paths')
        seen.add(change['path'])
        actual = ownership.observe(root, change['path'])
        if actual not in (change['before'], change['after']):
            raise ConsumerError('recovery refuses independently changed work: ' + change['path'])
        if change['before'] is not None:
            backup = directory / 'before' / str(index)
            if (not declaration.regular(backup)
                    or ownership.describe(backup.read_bytes(), bool(backup.stat().st_mode & 0o111)) != change['before']
                    or backup.stat().st_mode & 0o777 != change['before_mode']):
                raise ConsumerError('recovery backup is missing or corrupt; preserve the journal')
    allowed_directories = {parent.relative_to(root).as_posix()
                           for change in record['changes']
                           for parent in ownership.target(root, change['path']).parents if parent != root and root in parent.parents}
    if any(relative not in allowed_directories for relative in record['created_directories']):
        raise ConsumerError('recovery directory population exceeds the admitted changed paths')
    restored = []
    for index, change in reversed(list(enumerate(record['changes']))):
        destination = ownership.target(root, change['path'])
        if ownership.observe(root, change['path']) == change['before']:
            continue
        if change['before'] is None:
            destination.unlink()
            sync_directory(destination.parent)
        else:
            restore = directory / 'restore' / str(index)
            if restore.exists():
                if not declaration.regular(restore):
                    raise ConsumerError('recovery staging is not a regular file')
                restore.unlink()
            store(restore, (directory / 'before' / str(index)).read_bytes(), mode=change['before_mode'])
            install(restore, destination)
        restored.append(change['path'])
    for relative in sorted(record['created_directories'], key=lambda x: (x.count('/'), x), reverse=True):
        path = root / relative
        if path.exists():
            try:
                path.rmdir()
            except OSError:
                pass  # A concurrently created consumer file is retained.
            else:
                sync_directory(path.parent)
    sync_ancestors(root / 'artifacts/bijux-std/transactions', root)
    restored_directory = directory.with_name('restored-' + uuid.uuid4().hex)
    directory.rename(restored_directory)
    sync_directory(restored_directory.parent)
    shutil.rmtree(restored_directory)
    return {'schema': 1, 'status': 'restored', 'restored_paths': sorted(restored)}


def recover(root: Path) -> dict:
    with exclusive(root):
        return recover_locked(root)


def apply(root: Path, record: dict, payload: dict, *, expected_plan: str, reobserve) -> dict:
    with exclusive(root):
        active = artifact_path(root, JOURNAL)
        if active.exists():
            raise ConsumerError('an interrupted update requires explicit recover before another update')
        if record['conflicts']:
            raise ConsumerError('update refuses conflicts; inspect the read-only plan')
        if not record['changes']:
            # A settled result needs the same writer exclusion and fresh observation
            # as a changing update; the initial read-only plan grants neither.
            if reobserve()['plan_sha256'] != record['plan_sha256']:
                raise ConsumerError('consumer/source changed before application; no target was modified')
            return {'schema': 1, 'status': 'unchanged', 'plan_sha256': record['plan_sha256'], 'changed_paths': []}
        if expected_plan != record['plan_sha256']:
            raise ConsumerError('explicit update requires the exact reviewed plan_sha256; re-run plan after any change')
        directory = active.with_name('preparing-' + uuid.uuid4().hex)
        directory.mkdir()
        created = set()
        changes = []
        try:
            for index, change in enumerate(record['changes']):
                destination = ownership.target(root, change['path'])
                before_mode = destination.stat().st_mode & 0o777 if destination.exists() else 0
                if destination.exists():
                    store(directory / 'before' / str(index), destination.read_bytes(), mode=before_mode)
                if change['after'] is not None:
                    body, executable = payload[change['path']]
                    store(directory / 'after' / str(index), body, executable)
                for parent in destination.parents:
                    if parent == root:
                        break
                    if not parent.exists():
                        created.add(parent.relative_to(root).as_posix())
                changes.append({**{key: change[key] for key in ('path', 'before', 'after')}, 'before_mode': before_mode})
            fresh = reobserve()
            if fresh['plan_sha256'] != record['plan_sha256']:
                raise ConsumerError('consumer/source changed before application; no target was modified')
            info = root.stat()
            journal = {'schema': 1, 'root_identity': [info.st_dev, info.st_ino],
                       'changes': changes, 'created_directories': sorted(created)}
            store(directory / 'journal.json', ownership.canonical(journal))
            # All backups and the intent are durable before the first replacement.
            directory.rename(active)
            directory = active
            # Persist the renamed intent and every newly created ancestor before
            # a target can outlive its recovery record after a filesystem crash.
            sync_ancestors(directory.parent, root)
            for index, change in enumerate(changes):
                if ownership.observe(root, change['path']) != change['before']:
                    raise ConsumerError('consumer changed during application; explicit recovery may be required')
                destination = ownership.target(root, change['path'])
                if change['after'] is None:
                    destination.unlink()
                    sync_directory(destination.parent)
                else:
                    install(directory / 'after' / str(index), destination)
            for change in changes:
                if ownership.observe(root, change['path']) != change['after']:
                    raise ConsumerError('applied file differs from the reviewed plan')
            for relative in sorted(created, key=lambda path: (path.count('/'), path), reverse=True):
                if (root / relative).exists():
                    sync_ancestors(root / relative, root)
            sync_directory(root)
        except Exception:
            if directory == active and (directory / 'journal.json').exists():
                recover_locked(root)
            else:
                shutil.rmtree(directory)
            raise
        # Publish completion atomically before removing disposable backup files.
        committed = directory.with_name('committed-' + uuid.uuid4().hex)
        directory.rename(committed)
        sync_directory(committed.parent)
        shutil.rmtree(committed)
    return {'schema': 1, 'status': 'updated', 'plan_sha256': record['plan_sha256'],
            'changed_paths': [change['path'] for change in changes]}
