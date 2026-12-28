"""Admit the exact IaC source and transfer only its two Git ownership roots."""
from __future__ import annotations
import json
import os
from pathlib import Path
from scripts.standards.source import git, commit_id, require

ORIGINS={'https://github.com/bijux/bijux-iac','https://github.com/bijux/bijux-iac.git',
         'git@github.com:bijux/bijux-iac','git@github.com:bijux/bijux-iac.git'}


def own(root,revision):
    root=Path(root).absolute();metadata=root/'.git';commit_id(revision)
    require(root==root.resolve() and root==Path.cwd().resolve() and root!=Path('/') and root.is_dir()
        and metadata.is_dir() and not any(path.is_symlink() for path in (root,metadata,*root.parents)),
        'Exact ordinary IaC checkout and physical Git directory are required')
    def frame(*options):
        rows=git(root,*options,'rev-parse','--show-toplevel','--absolute-git-dir','--verify','HEAD^{commit}').splitlines()
        require(rows==[str(root),str(metadata),revision], 'Git resolved outside the exact IaC checkout or source')
    scoped=('-c','safe.directory='+str(root));frame(*scoped)
    require(git(root,*scoped,'config','--get-all','remote.origin.url') in ORIGINS,'IaC checkout official origin differs')
    for path in (root,metadata):
        require(path.is_dir() and not path.is_symlink(),'IaC ownership root changed type')
        if path.stat().st_uid!=os.getuid():os.chown(path,os.getuid(),os.getgid(),follow_symlinks=False)
    frame()
    home=root/'artifacts/validation/home';require(not any(path.is_symlink() for path in (home,*home.parents)), 'Owned validation HOME is required')
    home.mkdir(parents=True,exist_ok=True);require(home.stat().st_uid==os.getuid(),'Validation HOME has a foreign owner')
    result={'schema':1,'revision':revision,'origin':git(root,'remote','get-url','origin'),'home':str(home),
            'ownership':'exact-worktree-and-git-directories','global_trust_required':False}
    folder=root/'artifacts/validation/runtime';folder.mkdir(parents=True,exist_ok=True)
    with (folder/'checkout.json').open('x') as stream:json.dump(result,stream,sort_keys=True)
    return result
