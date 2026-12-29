"""Qualify the retained real IaC consumer through its public read-only Make interfaces."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess

REPOSITORY = 'https://github.com/bijux/bijux-iac.git'
REVISION = 'b0078b3cfdd534e17cf8d29e4d73997aed2d3811'


def require(condition, message):
    if not condition:
        raise ValueError(message)


def environment(root):
    result = {key: value for key, value in os.environ.items() if key in {
        'PATH', 'LANG', 'LC_ALL', 'TZ', 'LD_LIBRARY_PATH', 'RUBYLIB', 'RUBYOPT'}}
    home = root / 'artifacts/ci/consumer-home'
    home.mkdir(parents=True, exist_ok=True)
    result.update(HOME=str(home), TMPDIR=str(home), PYTHONDONTWRITEBYTECODE='1',
                  GIT_TERMINAL_PROMPT='0', GIT_CONFIG_NOSYSTEM='1',
                  GIT_CONFIG_GLOBAL='/dev/null', GIT_CONFIG_SYSTEM='/dev/null')
    return result


def run(root: Path) -> dict:
    root = Path(root).absolute()
    require(root == root.resolve(), 'Ordinary owning checkout is required')
    owner = root / 'artifacts/ci/consumer-compatibility'
    require(not owner.exists() and not any(p.is_symlink() for p in (owner, *owner.parents)),
            'Preserve previous consumer verification and refuse aliases')
    isolation = json.loads((root / 'artifacts/ci/runtime/gitlab-unavailable.json').read_bytes())
    require(isolation.get('status') == 'unavailable', 'Real retired-provider denial must precede consumer qualification')
    owner.mkdir(parents=True)
    consumer = owner / 'bijux-iac'
    consumer.mkdir()
    env = environment(root)
    commands = []

    def invoke(argv, cwd=consumer, *, log=None):
        result = subprocess.run(argv, cwd=cwd, env=env, capture_output=True)
        commands.append({'argv': argv, 'exit': result.returncode})
        if log:
            (owner / log).write_bytes(result.stdout + result.stderr)
        require(result.returncode == 0, 'Consumer compatibility command failed: ' + ' '.join(argv))
        return result.stdout

    invoke(['git', 'init', '--quiet'])
    invoke(['git', 'remote', 'add', 'origin', REPOSITORY])
    invoke(['git', '-c', 'core.hooksPath=/dev/null', 'fetch', '--quiet', '--no-tags', 'origin', REVISION], log='source-fetch.log')
    invoke(['git', '-c', 'core.hooksPath=/dev/null', 'checkout', '--quiet', '--detach', 'FETCH_HEAD'])
    require(invoke(['git', 'rev-parse', 'HEAD']).decode().strip() == REVISION, 'Consumer source differs')
    pin = (consumer / '.github/standards/bijux-std.sha').read_text().strip()
    require(re.fullmatch('[a-f0-9]{40}', pin), 'Retained consumer pin must be exact')
    # Resolve the real retained pin independently, without replacing its origin.
    cache = owner / 'accepted-standard'
    cache.mkdir()
    invoke(['git', 'init', '--quiet'], cache)
    invoke(['git', 'remote', 'add', 'origin', 'https://github.com/bijux/bijux-std.git'], cache)
    invoke(['git', 'fetch', '--quiet', '--no-tags', '--depth', '1', 'origin', pin], cache, log='retained-pin-fetch.log')
    require(invoke(['git', 'rev-parse', 'FETCH_HEAD'], cache).decode().strip() == pin, 'Retained pin does not resolve')
    invoke(['make', 'bijux-std-checks'], log='source-checks.log')
    invoke(['make', 'contract-tests'], log='contracts.log')
    first = None
    for index in (1, 2):
        invoke(['make', 'bijux-std-update'], log=f'synchronization-{index}.log')
        current = invoke(['git', 'diff', '--binary'])
        require(not current, 'Retained-source synchronization changed accepted consumer bytes')
        if first is not None:
            require(current == first, 'Repeated synchronization differs')
        first = current
    require(not invoke(['git', 'status', '--porcelain', '--untracked-files=all']), 'Consumer source changed during verification')
    result = {'schema_version': 1, 'status': 'passed', 'repository': 'bijux/bijux-iac',
              'source': REVISION, 'retained_standard': pin, 'synchronizations': 2,
              'synchronization_diff_sha256': hashlib.sha256(first).hexdigest(),
              'gitlab': 'unavailable', 'execution': 'source-validation-only',
              'provider_settings_changed': False, 'commands': commands}
    (owner / 'receipt.json').write_text(json.dumps(result, indent=2) + '\n')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    args = parser.parse_args()
    run(args.root)


if __name__ == '__main__':
    main()
