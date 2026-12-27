"""Transfer an exactly validated hosted checkout to its actual container user."""
from __future__ import annotations
import json
import os
from pathlib import Path
import re
import stat
import subprocess

ORIGINS={'https://github.com/bijux/bijux-std','https://github.com/bijux/bijux-std.git',
         'git@github.com:bijux/bijux-std','git@github.com:bijux/bijux-std.git'}


def require(condition,message):
    if not condition:raise ValueError(message)


def own(root,expected_source):
    root=Path(root).absolute();git=root/'.git'
    require(root!=Path('/') and root==root.resolve() and root==Path.cwd().resolve()
            and all(not path.is_symlink() for path in (root,*root.parents,git))
            and not any(ord(char)<32 or ord(char)==127 for char in str(root))
            and root.is_dir() and git.is_dir(),'Exact ordinary hosted checkout and physical Git directory are required')
    require(isinstance(expected_source,str) and re.fullmatch(r'[a-f0-9]{40}',expected_source),
            'Expected immutable hosted checkout source is unavailable')
    clean_git_home=root/'artifacts/ci/git-home'
    require(not any(path.is_symlink() for path in (clean_git_home,*clean_git_home.parents)),
            'Clean Git home must remain in ordinary checkout artifacts')
    clean_git_home.mkdir(parents=True,exist_ok=True)
    environment={key:value for key,value in os.environ.items() if not key.startswith('GIT_')}
    environment.update(HOME=str(clean_git_home),XDG_CONFIG_HOME=str(clean_git_home),GIT_CONFIG_NOSYSTEM='1',
                       GIT_CONFIG_GLOBAL='/dev/null',GIT_CONFIG_SYSTEM='/dev/null')
    local_keys=subprocess.check_output(['git','rev-parse','--local-env-vars'],cwd=root,env=environment,text=True).splitlines()
    require(0<len(local_keys)<=128 and all(re.fullmatch(r'GIT_[A-Z0-9_]+',key) for key in local_keys),
            'Complete Git repository environment declaration is unavailable')
    redirected=set(local_keys)|{'GIT_DIR','GIT_WORK_TREE','GIT_COMMON_DIR','GIT_CEILING_DIRECTORIES',
        'GIT_DISCOVERY_ACROSS_FILESYSTEM','GIT_PREFIX','GIT_SUPER_PREFIX','GIT_NAMESPACE'}
    require(not any(key in os.environ for key in redirected),'Ambient Git repository redirection is unsupported')
    # The scoped read admits only this validated path and writes no trust config.
    prefix=['git','-c','safe.directory='+str(root)]
    def frame(argv):
        rows=subprocess.check_output(argv+['rev-parse','--show-toplevel','--absolute-git-dir','--verify','HEAD^{commit}'],
                                     cwd=root,env=environment,text=True).splitlines()
        require(len(rows)==3 and rows[0]==str(root) and rows[1]==str(git) and rows[2]==expected_source,
                'Git resolved outside the exact physical checkout or expected source')
        return rows[2]
    source=frame(prefix)
    origin=subprocess.check_output(prefix+['config','--get-all','remote.origin.url'],cwd=root,env=environment,text=True).splitlines()
    require(len(origin)==1 and origin[0] in ORIGINS,'Hosted checkout origin differs from its exact contract')
    before={name:path.stat().st_uid for name,path in (('worktree',root),('git',git))}
    for path in (root,git):
        require(stat.S_ISDIR(path.lstat().st_mode),'Hosted ownership path changed type')
        if path.stat().st_uid!=os.getuid():os.chown(path,os.getuid(),os.getgid(),follow_symlinks=False)
    frame(['git'])
    candidate_home=root/'artifacts/ci/home'
    require(not any(path.is_symlink() for path in (candidate_home,*candidate_home.parents)),
            'Candidate HOME must remain in ordinary checkout artifacts')
    candidate_home.mkdir(parents=True,exist_ok=True)
    require(candidate_home.stat().st_uid==os.getuid(),'Candidate HOME must belong to the actual container user')
    result=dict(schema_version=1,source_head=source,origin=origin[0],process_uid=os.getuid(),
                previous_uids=before,home_path=str(candidate_home),ownership='exact-worktree-and-git-directories',global_trust_required=False)
    output=root/'artifacts/ci/runtime/checkout.json';output.parent.mkdir(parents=True,exist_ok=True)
    with output.open('x') as stream:stream.write(json.dumps(result,sort_keys=True)+'\n')
    return result


def main():
    result=own(os.environ['GITHUB_WORKSPACE'],os.environ['EXPECTED_TESTED_SOURCE'])
    with open(os.environ['GITHUB_ENV'],'a') as stream:
        stream.write('HOME='+result['home_path']+'\n')
        stream.write('BIJUX_STD_REPO='+str(Path(os.environ['GITHUB_WORKSPACE']).absolute())+'\n')


if __name__=='__main__':main()
