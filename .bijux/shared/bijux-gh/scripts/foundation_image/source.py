"""Load the finite accepted image contract closure without ambient package aliases."""
from __future__ import annotations

import builtins
import hashlib
import os
from pathlib import Path
import stat
import sys
from types import ModuleType, SimpleNamespace
import uuid

CONSUMER_MODULES = ('__init__.py', 'declaration.py', 'runtime/__init__.py', 'runtime/contracts.py')
API_MODULES = ('__init__.py', 'oci.py', 'contracts.py', 'evidence.py', 'mapping_recovery.py', 'mapping.py', 'trust.py', 'verification.py', 'census.py', 'qualification.py', 'promotion.py', 'registry.py', 'layout.py', 'recovery.py', 'bootstrap.py')
RESOURCE_FILES = ('trust/root.jsonl',)
EXTERNAL_FILES = ('bijux-gh/scripts/archive_release/tool.py', 'bijux-gh/scripts/archive_release/oras.lock.json')
MAX_SOURCE_BYTES = 1024 * 1024


def require(condition, message):
    if not condition:
        raise ValueError(message)


def captured(path):
    for parent in (path, *path.parents):
        require(not parent.is_symlink(), 'image API source cannot use path aliases')
    before = path.stat()
    require(stat.S_ISREG(before.st_mode) and before.st_nlink == 1 and before.st_size <= MAX_SOURCE_BYTES,
            'image API source requires a bounded ordinary single-link file')
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), 'rb') as stream:
        opened = os.fstat(stream.fileno());body = stream.read(MAX_SOURCE_BYTES + 1);closed = os.fstat(stream.fileno())
    after = path.stat()
    def identity(row):
        return row.st_dev, row.st_ino, row.st_size, row.st_mtime_ns, row.st_ctime_ns
    require(len(body) == before.st_size and identity(before) == identity(opened) == identity(closed) == identity(after),
            'image API source changed during its captured read')
    return body, identity(after)


def load_api(shared_root, *, expected_source_files):
    """The caller first verifies this shared root against its accepted Std pin.

    This factory records byte identity; it does not infer accepted-main membership,
    provider authority or operator approval from the supplied directory.
    """
    root = Path(shared_root).absolute()
    require(root.is_dir(), 'accepted shared source root is unavailable')
    sources = {};states = {}
    for folder, members in (('bijux-checks/consumer', CONSUMER_MODULES),
                            ('bijux-gh/scripts/foundation_image', (*API_MODULES, 'source.py', *RESOURCE_FILES))):
        for name in members:
            relative = folder + '/' + name
            body, state = captured(root / relative)
            sources[relative] = body;states[relative] = state
    for relative in EXTERNAL_FILES:
        body, state = captured(root / relative)
        sources[relative] = body;states[relative] = state
    hashes = {name: hashlib.sha256(body).hexdigest() for name, body in sorted(sources.items())}
    require(isinstance(expected_source_files, dict) and expected_source_files == hashes
            and all(isinstance(key, str) and isinstance(value, str) for key, value in expected_source_files.items()),
            'captured image API source differs from independently accepted source files')
    fingerprint = hashlib.sha256(''.join(digest + '  ' + name + '\n' for name, digest in hashes.items()).encode()).hexdigest()
    prefix = 'bijux_foundation_' + fingerprint[:16] + '_' + uuid.uuid4().hex
    registered = []

    def execute(name, relative, *, package=False, importer=None):
        module = ModuleType(name);module.__file__ = str(root / relative)
        module.__package__ = name if package else name.rpartition('.')[0]
        if package:
            module.__path__ = []
        if importer is not None:
            module.__dict__['__builtins__'] = {**vars(builtins), '__import__': importer}
        sys.modules[name] = module;registered.append(name)
        parent, _, leaf = name.rpartition('.')
        if parent in sys.modules:
            setattr(sys.modules[parent], leaf, module)
        exec(compile(sources[relative], module.__file__, 'exec'), module.__dict__)
        return module

    try:
        api = execute(prefix, 'bijux-gh/scripts/foundation_image/__init__.py', package=True)
        modules = {}
        for relative in CONSUMER_MODULES:
            suffix = relative.removesuffix('.py').replace('/', '.')
            package = suffix.endswith('__init__')
            suffix = suffix.removesuffix('.__init__') if suffix != '__init__' else ''
            name = prefix + '.consumer' + ('.' + suffix if suffix else '')
            modules['consumer' + ('.' + suffix if suffix else '')] = execute(
                name, 'bijux-checks/consumer/' + relative, package=package)

        real_import = builtins.__import__
        def local_import(name, globals=None, locals=None, fromlist=(), level=0):
            if level == 0 and (name == 'consumer' or name.startswith('consumer.')):
                require(name in modules, 'image API import is outside its finite consumer source closure')
                return modules[name] if fromlist else modules['consumer']
            return real_import(name, globals, locals, fromlist, level)

        oci = execute(prefix + '.oci', 'bijux-gh/scripts/foundation_image/oci.py', importer=local_import)
        contracts = execute(prefix + '.contracts', 'bijux-gh/scripts/foundation_image/contracts.py', importer=local_import)
        evidence = execute(prefix + '.evidence', 'bijux-gh/scripts/foundation_image/evidence.py', importer=local_import)
        mapping_recovery = execute(prefix + '.mapping_recovery', 'bijux-gh/scripts/foundation_image/mapping_recovery.py', importer=local_import)
        mapping = execute(prefix + '.mapping', 'bijux-gh/scripts/foundation_image/mapping.py', importer=local_import)
        trust = execute(prefix + '.trust', 'bijux-gh/scripts/foundation_image/trust.py', importer=local_import)
        verification = execute(prefix + '.verification', 'bijux-gh/scripts/foundation_image/verification.py', importer=local_import)
        census = execute(prefix + '.census', 'bijux-gh/scripts/foundation_image/census.py', importer=local_import)
        source = execute(prefix + '.source', 'bijux-gh/scripts/foundation_image/source.py', importer=local_import)
        qualification = execute(prefix + '.qualification', 'bijux-gh/scripts/foundation_image/qualification.py', importer=local_import)
        promotion = execute(prefix + '.promotion', 'bijux-gh/scripts/foundation_image/promotion.py', importer=local_import)
        registry = execute(prefix + '.registry', 'bijux-gh/scripts/foundation_image/registry.py', importer=local_import)
        execute(prefix + '.layout', 'bijux-gh/scripts/foundation_image/layout.py', importer=local_import)
        recovery = execute(prefix + '.recovery', 'bijux-gh/scripts/foundation_image/recovery.py', importer=local_import)
        bootstrap = execute(prefix + '.bootstrap', 'bijux-gh/scripts/foundation_image/bootstrap.py', importer=local_import)
        oras = execute(prefix + '.oras_tool', 'bijux-gh/scripts/archive_release/tool.py')
        lock_bytes = sources['bijux-gh/scripts/archive_release/oras.lock.json']
        def install_tool(cache, *, fetch=None):
            options = {} if fetch is None else {"fetch": fetch}
            return oras.install(cache, lock_bytes=lock_bytes, **options)
        def open_registry(request, executable, home, *, token=None, actor=None, run_command=None, execute=None):
            instance = registry.Registry(request, executable, home, token=token, actor=actor, run_command=run_command,
                qualify_tool=lambda path: oras.qualify(path, lock_bytes=lock_bytes, execute=execute))
            return SimpleNamespace(read=instance.read, public_pull=instance.public_pull)
        registry_reader = SimpleNamespace(install_tool=install_tool, open=open_registry)
        for relative, expected in states.items():
            _, observed = captured(root / relative)
            require(observed == expected, 'image API source changed before closure completion')
        return SimpleNamespace(api_schema_version=1, contracts=contracts, oci=oci, evidence=evidence, mapping=mapping, mapping_recovery=mapping_recovery, trust=trust, verification=verification, census=census, registry_reader=registry_reader, recovery=recovery, bootstrap=bootstrap, promotion=SimpleNamespace(registry_fact=promotion.registry_fact, verify_receipt=promotion.verify_receipt, publisher=promotion.publisher), source_sha256=fingerprint,
                               source_files=dict(hashes), module_prefix=prefix)
    except BaseException:
        for name in reversed(registered):
            sys.modules.pop(name, None)
        raise
