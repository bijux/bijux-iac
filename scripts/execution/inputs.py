"""One complete execution-input inventory for local and immutable source readers."""
from __future__ import annotations
import hashlib
from pathlib import Path,PurePosixPath
from scripts.standards.source import require

FILES={'inventory/repositories.json','inventory/repository-authority.json','inventory/authority-governance.json',
       'inventory/foundation-transition.json','Makefile','makes/root.mk','.github/standards/bijux-std.sha'}
DIRECTORIES=('scripts','infra/github/repository-rulesets','.github/workflows')


def selected(name):
    require(isinstance(name,str),'Execution input path must be text');path=PurePosixPath(name)
    require(name and path.as_posix()==name and not path.is_absolute() and '..' not in path.parts
        and '\\' not in name and not any(ord(char)<32 for char in name), 'Execution input path is not canonical')
    return name in FILES or '.terraform' not in path.parts and any(name.startswith(root+'/') for root in DIRECTORIES)


def local(root):
    root=Path(root);paths={root/name for name in FILES}
    for directory in DIRECTORIES:
        folder=root/directory;require(folder.is_dir() and not folder.is_symlink(),'Execution input directory must be ordinary')
        paths.update(path for path in folder.rglob('*') if path.is_file() and selected(path.relative_to(root).as_posix()))
    require(all(path.is_file() and not path.is_symlink() for path in paths),'Execution inputs must be ordinary complete source files')
    return {path.relative_to(root).as_posix():hashlib.sha256(path.read_bytes()).hexdigest() for path in sorted(paths)}
