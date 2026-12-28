"""Run common validation against its physical IaC checkout without namespace overrides."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import subprocess

from scripts.inventory.repositories import ROOT
from scripts.io.json import strict_json
from scripts.standards import runtime
from scripts.standards.ci import load_ci
from scripts.standards.source import clean_checkout, commit_id, git, require
from scripts.validation.github import execution
from scripts.validation.github.common.contracts import validate


def workload_environment(root, pin):
    """Keep parent identity credentials outside candidate workload processes."""
    record = runtime.neutral_runtime(root)
    ruby = record['tools']['ruby']['environment']
    require(isinstance(ruby, dict) and set(ruby) == {'LD_LIBRARY_PATH', 'RUBYLIB', 'RUBYOPT'}
            and all(isinstance(value, str) and value for value in ruby.values()),
            'Verified portable Ruby loader environment is required')
    folder = runtime.ordinary(root / 'artifacts/native-producers/common/workload')
    home = runtime.ordinary(folder / 'home'); temporary = runtime.ordinary(folder / 'temporary')
    for path in (home, temporary): path.mkdir(parents=True, exist_ok=True)
    paths = [str(root / 'artifacts/tools'),
             *(str(Path(row['executable']).parent) for row in record['tools'].values()),
             '/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin']
    return {'PATH': os.pathsep.join(paths), 'HOME': str(home), 'TMPDIR': str(temporary),
            'LANG': 'C', 'LC_ALL': 'C', 'PYTHONDONTWRITEBYTECODE': '1',
            'PYTHONPYCACHEPREFIX': str(folder / 'python-cache'),
            'XDG_CACHE_HOME': str(home / '.cache'), 'XDG_CONFIG_HOME': str(home / '.config'),
            'GIT_CONFIG_NOSYSTEM': '1', 'GIT_CONFIG_GLOBAL': os.devnull,
            'GIT_TERMINAL_PROMPT': '0', 'GIT_ASKPASS': '/bin/false', 'GIT_NO_REPLACE_OBJECTS': '1',
            'BIJUX_STD_REF': pin, 'BIJUX_REPOSITORY_PATH_BIJUX_IAC': str(root), **ruby}


def run(operation, environment=None):
    environment = dict(os.environ) if environment is None else dict(environment)
    require(operation in {'policy', 'standard'}, 'Explicit common workload required')
    tested = commit_id(environment.get('BIJUX_TESTED_SOURCE_REVISION'))
    root = clean_checkout(ROOT, tested)
    require(root == Path.cwd().resolve(), 'Common workload requires its exact physical IaC working directory')
    selected = environment.get('BIJUX_REPOSITORY_PATH_BIJUX_IAC')
    require(selected == str(root), 'Structural policy must select its validated physical IaC checkout')
    config = validate(strict_json(environment.get('BIJUX_PRODUCER_CONFIG', '')))
    standard, _, family, _, native = load_ci(root)
    pin = commit_id((root / '.github/standards/bijux-std.sha').read_text().strip())
    require(pin == config['standard'], 'Workload standard differs from its fixed producer contract')
    api = native.NativeAPI(environment['GITHUB_REPOSITORY'], environment.get('BIJUX_NATIVE_READ_TOKEN', ''))
    observed, frame = execution.observe({**environment, 'TESTED_SOURCE_REVISION': tested}, api,
                                       execution.event_document(environment), config)
    name = 'policy / github' if operation == 'policy' else 'std / standard'
    require(environment.get('GITHUB_JOB') == operation, 'Actual common logical workload differs')
    jobs = [row for row in frame['jobs']['jobs'] if row.get('name') == name]
    active = family.population({name: {'frontend': False, 'timeout_seconds': 1200}},
                              {**frame, 'jobs': {'total_count': len(jobs), 'jobs': jobs}}, active_report=name)
    require(len(active) == 1 and active[0]['status'] == 'pending', 'Actual common workload is not running')
    commands = []
    if operation == 'standard':
        commands = [['make', 'bijux-std-checks', 'BIJUX_STD_REF=' + pin],
                    ['bash', '.bijux/shared/bijux-checks/scripts/validate-shared-contracts.sh']]
    else:
        require(observed['event'] == 'pull_request', 'PR policy is explicitly inapplicable to manual validation')
        base = observed['source']['base'] if config['execution']['mode'] == 'production-qualification-only' \
            else commit_id(git(root, 'rev-parse', tested + '^'))
        changed = git(root, 'diff', '--name-only', base + '...' + tested)
        output = root / 'artifacts/native-producers/common'; output.mkdir(parents=True, exist_ok=True)
        changed_file = output / 'changed-files.txt'
        require(not changed_file.is_symlink() and (not changed_file.exists() or changed_file.stat().st_nlink == 1),
                'Common policy input list cannot follow aliases')
        changed_file.write_text(changed + '\n')
        commands = [['python3', '.github/scripts/check_protected_github_changes.py', '--changed-file-list', str(changed_file)],
            ['python3', str(standard / '.github/scripts/check_workflow_projection.py'), '--target', str(root),
             '--repo', 'bijux-iac', '--source-sha', pin],
            ['python3', '.github/scripts/render_repo_configs.py', '--repo', 'bijux-iac'],
            ['sha256sum', '--check', '.github/bijux-std-shared.sha256'],
            ['python3', '.github/scripts/check_pinned_actions.py', '--manifest-managed',
             '.github/standards/repo-config.manifest.json', '--profile', 'consumer', '--repository', 'bijux-iac', '.github/workflows']]
    child = workload_environment(root, pin)
    for command in commands:
        subprocess.run(command, cwd=root, env=child, check=True, timeout=600)
    clean_checkout(root, tested)
    return {'status': 'passed', 'workload': operation, 'scope': config['execution']['mode'],
            'source': tested, 'application_ready': False, 'remote_writes': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__); parser.add_argument('operation', choices=['policy', 'standard'])
    arguments = parser.parse_args()
    try: run(arguments.operation)
    except Exception: raise SystemExit('Complete common workload evidence is unavailable') from None


if __name__ == '__main__': main()
