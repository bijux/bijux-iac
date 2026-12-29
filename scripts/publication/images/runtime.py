"""Prepare only the source-owned verifier and portable structural parser."""
from __future__ import annotations

import argparse
import importlib
import json
from pathlib import Path
import platform
import subprocess
import tarfile

from scripts.inventory.repositories import ROOT
from scripts.publication.credentials import require
from scripts.standards import ci, runtime


def paths(root, bootstrap):
    row = bootstrap.read_lock()['tools']['ruby']
    return {'gh': Path(root) / 'artifacts/publication/runtime' / runtime.target_platform() / 'gh',
            'ruby': Path(root) / 'artifacts/publication/runtime/parser' / row['executable']}


def verifier(root, *, offline=False):
    """Install the one source-owned verifier without importing producer runtimes."""
    root = Path(root).absolute()
    lock = runtime.release(root / 'configs/publication/gh-runtime.json')
    target = runtime.target_platform()
    executable = runtime.install(root, lock, target, offline=offline)
    digest = runtime.digest(executable, runtime.MAX_EXECUTABLE)
    require(digest == lock['platforms'][target]['executable_sha256'],
            'Installed verifier changed before its source-bound result')
    return {'schema_version': 1, 'status': 'verified', 'version': runtime.VERSION,
        'executable': str(executable.absolute()), 'executable_sha256': digest, 'writer_grants': False}


def prepare(root, *, offline=False, modules=None):
    require(platform.system() == 'Linux' and platform.machine() in {'x86_64', 'amd64'},
            'Foundation controller proof runtime requires native Linux AMD64')
    root = Path(root).absolute(); modules = modules or ci.load_ci(root)
    bootstrap = importlib.import_module(modules[1].__package__.removesuffix('.provenance') + '.runtime.bootstrap')
    executable = runtime.install(root, runtime.release(root / 'configs/publication/gh-runtime.json'),
                                 runtime.target_platform(), offline=offline)
    row = bootstrap.read_lock()['tools']['ruby']
    base = runtime.ordinary(root / 'artifacts/publication/runtime/parser')
    archive = bootstrap.member(row, root / 'artifacts/publication/runtime/parser-supply', offline=offline)
    if not base.exists():
        base.mkdir(parents=True)
        with tarfile.open(archive) as bundle:
            require(len(bundle.getmembers()) <= 100000, 'Portable parser archive population exceeds its bound')
            bundle.extractall(base, filter='data')
    parser = base / row['executable']
    require(parser.resolve() == parser and parser.is_file()
            and runtime.digest(parser, runtime.MAX_EXECUTABLE) == row['executable_sha256']
            and bootstrap.tool_tree_digest(base) == row['tree_sha256'],
            'Portable parser executable or complete library tree differs from accepted supply')
    environment = bootstrap.tool_environment('ruby', base, row)
    environment.update(PATH='/usr/bin:/bin', HOME=str(base.parent), TMPDIR=str(base.parent), LANG='C', LC_ALL='C')
    result = subprocess.run([str(parser), '--version'], env=environment, capture_output=True, timeout=15, check=False)
    require(result.returncode == 0 and len(result.stdout) <= 65536
            and result.stdout.decode().split()[1] == '3.3.12', 'Portable parser runtime version differs')
    record = {'schema_version': 1, 'gh_version': runtime.VERSION,
        'ruby_archive_sha256': row['sha256'], 'ruby_executable_sha256': row['executable_sha256'],
        'ruby_tree_sha256': row['tree_sha256'], 'publication_authorization': False}
    destination = base.parent / 'parser-installation.json'
    if destination.exists():
        require(json.loads(destination.read_bytes()) == record, 'Preserve changed parser installation custody')
    else:
        with destination.open('x') as stream: json.dump(record, stream, sort_keys=True); stream.write('\n')
    return {'gh': executable, 'ruby': parser}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--offline', action='store_true')
    parser.add_argument('--verifier-only', action='store_true', help='emit the fixed source-owned verifier result as JSON')
    arguments = parser.parse_args(argv)
    if arguments.verifier_only:
        print(json.dumps(verifier(ROOT, offline=arguments.offline), sort_keys=True, separators=(',', ':')))
        return
    prepare(ROOT, offline=arguments.offline)
    print('Verified source-owned foundation proof runtime; no publication authority granted')


if __name__ == '__main__': main()
