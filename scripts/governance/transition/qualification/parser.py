"""Parse workflow structure in an explicitly pinned isolated Python distribution."""
from __future__ import annotations
import hashlib
import os
from pathlib import Path
import stat
import subprocess

from scripts.governance.transition.github.admission import require
from scripts.governance.transition.requests import digest
from scripts.io.json import strict_json

FIELDS={'python','python_sha256','runtime','runtime_sha256','yaml','yaml_sha256'}


def tree(root):
    root=Path(root)
    require(root.is_absolute() and root.resolve()==root and root.is_dir(),
            'Ordinary absolute structural parser distribution required')
    rows={};total=0
    for path in sorted(root.rglob('*')):
        name=path.relative_to(root).as_posix();meta=path.lstat()
        require(len(rows)<20000,'Structural parser distribution is unbounded')
        if stat.S_ISDIR(meta.st_mode):continue
        if stat.S_ISLNK(meta.st_mode):
            require(path.resolve().is_relative_to(root) and path.resolve().exists(),
                    'Structural parser link leaves its reviewed distribution')
            rows[name]={'link':os.readlink(path)};continue
        require(stat.S_ISREG(meta.st_mode) and meta.st_nlink==1 and meta.st_size<=128*1024*1024,
                'Structural parser distribution has an unqualified member')
        total+=meta.st_size;require(total<=512*1024*1024,'Structural parser distribution exceeds its bound')
        body=path.read_bytes();after=path.stat()
        require((meta.st_ino,meta.st_size,meta.st_mtime_ns,meta.st_ctime_ns)==
                (after.st_ino,after.st_size,after.st_mtime_ns,after.st_ctime_ns),
                'Structural parser distribution changed during observation')
        rows[name]={'mode':stat.S_IMODE(meta.st_mode),'sha256':hashlib.sha256(body).hexdigest()}
    require(rows,'Structural parser distribution is empty')
    return digest(rows)


def validate(value):
    require(isinstance(value,dict) and set(value)==FIELDS,'Closed reviewed structural parser identity required')
    from scripts.governance.transition.qualification.policy import sha
    for key in ('python_sha256','runtime_sha256','yaml_sha256'):sha(value[key])
    require(all(isinstance(value[key],str) and 0<len(value[key])<=4096
                for key in ('python','runtime','yaml')),'Closed ordinary parser paths required')
    paths={key:Path(value[key]) for key in ('python','runtime','yaml')}
    require(all(path.is_absolute() and path.resolve()==path for path in paths.values())
            and paths['python'].is_relative_to(paths['runtime'])
            and paths['yaml'].name=='yaml','Exact ordinary parser/runtime/package paths required')
    require(paths['python'].is_file() and paths['python'].stat().st_nlink==1
            and hashlib.sha256(paths['python'].read_bytes()).hexdigest()==value['python_sha256']
            and tree(paths['runtime'])==value['runtime_sha256']
            and tree(paths['yaml'])==value['yaml_sha256'],
            'Structural parser executable, distribution or package bytes differ')
    return paths


class Parser:
    def __init__(self,value,*,execute=subprocess.run):
        self.value=dict(value);self.execute=execute;self.paths=validate(value)

    def __call__(self,body):
        require(isinstance(body,bytes) and 0<len(body)<=16*1024*1024,'Bounded physical workflow source required')
        # -I -S excludes ambient paths, site hooks and environment overrides.
        # The sole extra import path is the independently pinned YAML package.
        self.paths=validate(self.value)
        code=('import sys,json,importlib.util;spec=importlib.util.spec_from_file_location("yaml",'
              +repr(str(self.paths['yaml']/'__init__.py'))+',submodule_search_locations=['
              +repr(str(self.paths['yaml']))+']);yaml=importlib.util.module_from_spec(spec);'
              'sys.modules["yaml"]=yaml;spec.loader.exec_module(yaml);assert sys.version_info[:3]==(3,14,4) and yaml.__version__=="6.0.3";'
              'print(json.dumps(yaml.safe_load(sys.stdin.buffer.read()),allow_nan=False))')
        result=self.execute([str(self.paths['python']),'-B','-I','-S','-c',code],
                            input=body,env={},capture_output=True,timeout=30,check=False)
        require(result.returncode==0 and isinstance(result.stdout,bytes) and len(result.stdout)<=32*1024*1024,
                'Pinned structural workflow parsing is unavailable')
        validate(self.value)
        return strict_json(result.stdout,max_bytes=32*1024*1024)
