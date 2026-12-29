"""Acquire immutable official Std objects with isolated Git and ordinary storage."""
from __future__ import annotations
import os
from pathlib import Path
import re
import subprocess


def require(condition, message):
    if not condition:
        raise ValueError(message)


def commit_id(value):
    require(isinstance(value, str) and re.fullmatch(r'[a-f0-9]{40}', value), 'Immutable native source commit is required')
    return value

def git(root, *arguments, binary=False, timeout=60):
    require(type(timeout) in {int, float} and 0 < timeout <= 60,
            'Native source command requires a positive bounded remaining deadline')
    environment = {'PATH': os.environ.get('PATH', '/usr/bin:/bin'), 'LANG': 'C', 'LC_ALL': 'C',
        'HOME': str(Path(root).absolute() / 'artifacts/publication-control/git-home'),
        'GIT_CONFIG_NOSYSTEM': '1', 'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_NO_REPLACE_OBJECTS': '1',
        'GIT_TERMINAL_PROMPT': '0', 'GIT_ASKPASS': '/bin/false'}
    try:
        result = subprocess.run(['git', '-c', 'credential.helper=', '-c', 'http.followRedirects=false',
            '-c', 'core.hooksPath=/dev/null', '-c', 'core.fsmonitor=false', '-C', str(root), *arguments],
            env=environment, text=not binary, capture_output=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        raise ValueError('Native publication source operation is unavailable') from None
    require(result.returncode == 0, 'Native publication requires an actual source checkout')
    return result.stdout if binary else result.stdout.strip()

def ordinary(path):
    path = Path(path).absolute()
    require(path.is_file() and not any(parent.is_symlink() for parent in (path, *path.parents)),
            'Native publication inputs must be ordinary source files')
    return path

def clean_checkout(root, commit):
    root = Path(root).absolute()
    require(not any(parent.is_symlink() for parent in (root, *root.parents)), 'Native source checkout must not follow links')
    root = root.resolve()
    require(Path(git(root, 'rev-parse', '--show-toplevel')).resolve() == root
            and git(root, 'rev-parse', 'HEAD') == commit, 'Native checkout differs from the requested immutable source')
    require(not git(root, 'status', '--porcelain', '--untracked-files=all'), 'Native source checkout has modified or untracked inputs')
    return root

def acquire_std_source(root, commit):
    """Acquire exactly the publicly accepted object without credentials or fallback."""
    destination = Path(root).absolute() / 'artifacts/publication-control/sources/bijux-std' / commit
    require(not any(parent.is_symlink() for parent in (destination, *destination.parents)),
            'Immutable Std source checkout cannot follow symbolic links')
    if destination.exists():
        return clean_checkout(destination, commit)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.mkdir(mode=0o700)
    git(destination, 'init', '--quiet')
    git(destination, 'remote', 'add', 'origin', 'https://github.com/bijux/bijux-std.git')
    git(destination, 'fetch', '--quiet', '--depth=1', '--no-tags', '--no-write-fetch-head',
        'https://github.com/bijux/bijux-std.git', commit)
    git(destination, 'checkout', '--quiet', '--detach', commit)
    return clean_checkout(destination, commit)
