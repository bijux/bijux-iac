"""Pinned public maintained-verifier roots; never acquire caller-selected roots."""
import hashlib
import json
import os
from pathlib import Path
import stat

ROOT_SHA256 = 'b751601b8a079b8cbacff365715fa4f4dd769f90aed105cf517debc3903fcd91'
VERIFIER_VERSION = '2.107.0'
ROOT = Path(__file__).with_name('trust')/'root.jsonl'


def materialize(directory):
    for path in (ROOT,*ROOT.parents):
        if path.is_symlink():
            raise ValueError('public verification roots cannot use aliases')
    fd=os.open(ROOT,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,'rb') as stream:
        info=os.fstat(stream.fileno());body=stream.read(1024*1024+1)
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or len(body)!=info.st_size
            or hashlib.sha256(body).hexdigest()!=ROOT_SHA256):
        raise ValueError('public maintained-verifier root bytes differ from the accepted source pin')
    values=[json.loads(line) for line in body.splitlines() if line]
    if not values or not all(value.get('mediaType')=='application/vnd.dev.sigstore.trustedroot+json;version=0.1' for value in values):
        raise ValueError('unsupported maintained trust-root schema')
    directory=Path(directory).absolute()
    if any(p.is_symlink() for p in (directory,*directory.parents)) or not directory.is_dir():
        raise ValueError('verification-root output requires an owning physical artifact directory')
    output=directory/'trusted-root.jsonl'
    with output.open('xb') as stream:
        stream.write(body);stream.flush();os.fsync(stream.fileno())
    output.chmod(0o444)
    return output
