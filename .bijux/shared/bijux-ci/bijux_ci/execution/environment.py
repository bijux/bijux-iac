"""Construct a candidate environment from explicit public inputs only."""
from pathlib import Path
import os

PUBLIC_CONTEXT = frozenset({
    'GITHUB_ACTIONS', 'GITHUB_RUN_ID', 'GITHUB_RUN_ATTEMPT', 'GITHUB_WORKFLOW_REF',
    'GITHUB_WORKFLOW_SHA', 'GITHUB_EVENT_NAME', 'GITHUB_REPOSITORY', 'GITHUB_REPOSITORY_ID',
    'GITHUB_REPOSITORY_OWNER_ID', 'GITHUB_SHA', 'GITHUB_REF', 'GITHUB_HEAD_REF',
    'GITHUB_BASE_REF', 'GITHUB_EVENT_PATH', 'GITHUB_API_URL', 'GITHUB_WORKSPACE',
})
PROCESS_INPUTS = frozenset({'PATH', 'HOME', 'LANG', 'LC_ALL', 'TZ', 'TERM'})


def candidate_environment(root, original):
    """Exclude ambient tokens, signing transport, caches and executable overrides."""
    artifacts=Path(root).resolve()/'artifacts'
    paths={'HOME':artifacts/'ci/home','TMPDIR':artifacts/'ci/process', 'TMP':artifacts/'ci/process',
           'TEMP':artifacts/'ci/process', 'PIP_CACHE_DIR':artifacts/'ci/cache/pip',
           'UV_CACHE_DIR':artifacts/'ci/cache/uv', 'UV_PYTHON_INSTALL_DIR':artifacts/'ci/tools/python',
           'NPM_CONFIG_CACHE':artifacts/'ci/cache/npm', 'XDG_CACHE_HOME':artifacts/'ci/cache'}
    for path in paths.values():
        if any(parent.is_symlink() for parent in (path,*path.parents)):
            raise ValueError('Candidate runtime paths must be ordinary repository artifacts')
        path.mkdir(parents=True,exist_ok=True)
    if paths['HOME'].stat().st_uid!=os.getuid():raise ValueError('Candidate HOME must belong to the actual executor')
    return {**{key:value for key,value in original.items() if key in PUBLIC_CONTEXT|PROCESS_INPUTS},
            **{key:str(path) for key,path in paths.items()}, 'PYTHONDONTWRITEBYTECODE':'1',
            'PYTHONUNBUFFERED':'1','PIP_DISABLE_PIP_VERSION_CHECK':'1','BIJUX_STD_REPO':str(Path(root).resolve()),
            'VERIFICATION_MODE':'full','EXPECTED_FRONTEND':'true','PLAYWRIGHT_BROWSERS_PATH':'/ms-playwright'}
