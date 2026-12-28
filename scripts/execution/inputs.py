"""One complete execution-input inventory for local and immutable source readers."""
from __future__ import annotations
import hashlib
from pathlib import Path,PurePosixPath
import stat
from scripts.io.source import source_bytes
from scripts.standards.source import require

FILES={'inventory/repositories.json','inventory/repository-authority.json','inventory/authority-governance.json',
       'inventory/foundation-transition.json','Makefile','.gitignore','makes/root.mk','makes/bijux-std.mk',
       '.github/standards/bijux-std.sha','.github/standards/repo-config.manifest.json',
       '.github/bijux-std-shared.sha256','.bijux/checks.consumer.json','.bijux/shared/shared-dir-sha256.txt'}
# Hash the owned routes and their actual managed projection directly. A pin or
# checksum row alone never proves that the installed executable bytes match it.
DIRECTORIES=('scripts','tests','makes','inventory','infra/github/repository-rulesets','.github','.bijux/shared')


def selected(name):
    require(isinstance(name,str),'Execution input path must be text');path=PurePosixPath(name)
    require(name and path.as_posix()==name and not path.is_absolute() and '..' not in path.parts
        and '\\' not in name and not any(ord(char)<32 for char in name), 'Execution input path is not canonical')
    if (name.startswith('infra/github/repository-rulesets/.terraform/')
            or '__pycache__' in path.parts and path.suffix in {'.pyc','.pyo'}):
        return False
    return name in FILES or any(name.startswith(root+'/') for root in DIRECTORIES)


def local(root):
    root=Path(root).absolute();paths={root/name for name in FILES}
    require(root.resolve()==root,'Execution input root must be ordinary without aliases')
    for directory in DIRECTORIES:
        folder=root/directory;require(folder.is_dir() and not folder.is_symlink(),'Execution input directory must be ordinary')
        for path in folder.rglob('*'):
            if not selected(path.relative_to(root).as_posix()):continue
            kind=path.lstat().st_mode
            require(stat.S_ISREG(kind) or stat.S_ISDIR(kind),'Execution inputs must be ordinary source without aliases')
            if stat.S_ISREG(kind):paths.add(path)
    require(all(path.is_file() and not path.is_symlink() for path in paths),'Execution inputs must be ordinary complete source files')
    return {path.relative_to(root).as_posix():hashlib.sha256(source_bytes(path)).hexdigest() for path in sorted(paths)}
