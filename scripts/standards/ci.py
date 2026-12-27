"""Load neutral CI and provider APIs only from an exact official accepted pin."""
from __future__ import annotations
import hashlib
import importlib
import importlib.util
from pathlib import Path
import sys
from scripts.standards.source import ordinary, acquire_std_source, commit_id, require


def load_ci(root):
    pin = ordinary(Path(root) / '.github/standards/bijux-std.sha').read_text().strip()
    checkout = acquire_std_source(root, commit_id(pin))
    package = checkout / 'shared/bijux-ci'
    namespace = 'bijux_accepted_ci_' + pin + '_' + hashlib.sha256(str(checkout).encode()).hexdigest()[:12]
    package_path = ordinary(package / 'bijux_ci/__init__.py')
    if namespace not in sys.modules:
        spec = importlib.util.spec_from_file_location(namespace, package_path,
            submodule_search_locations=[str(package_path.parent)])
        module = importlib.util.module_from_spec(spec)
        sys.modules[namespace] = module
        spec.loader.exec_module(module)
    require(Path(sys.modules[namespace].__file__).resolve() == package_path,
            'Accepted proof package namespace has conflicting source')
    attestation = importlib.import_module(namespace + '.provenance.attestation')
    family = importlib.import_module(namespace + '.reporting.family')
    artifacts = importlib.import_module(namespace + '.reporting.artifacts')
    path = ordinary(checkout / 'shared/bijux-gh/ci/native.py')
    spec = importlib.util.spec_from_file_location('bijux_accepted_native_proof_transport', path)
    native = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(native)
    return checkout, attestation, family, artifacts, native
