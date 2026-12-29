"""Expose the existing protected App key as one ordinary file during control only."""
import os
from pathlib import Path

from scripts.inventory.repositories import ROOT
from scripts.publication.authority import require_controller
from scripts.publication.credentials import require


def main():
    image = os.environ.get('PUBLICATION_TARGET_WORKFLOW') == 'release-foundation-image'
    if image:
        os.environ.pop('BIJUX_GITLAB_READ_TOKEN', None)
        os.environ.pop('BIJUX_PUBLICATION_READ_TOKEN', None)
        from scripts.publication.images.application import Controller
        context = Controller(ROOT, os.environ)
    else:
        require_controller(ROOT, 'github')
        os.environ.pop('BIJUX_GITLAB_READ_TOKEN', None)
        from scripts.publication.github.general import Controller
        context = Controller(ROOT, os.environ)
    pem = os.environ.pop('BIJUX_PUBLICATION_APP_KEY_PEM', '')
    require(isinstance(pem, str) and pem.startswith('-----BEGIN ') and len(pem) <= 16384,
            'Existing protected dispatch App key is unavailable')
    directory = ROOT / 'artifacts/publication/credentials'
    require(not any(path.is_symlink() for path in (directory, *directory.parents)), 'Private credential storage must be ordinary')
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    key = directory / 'dispatch-app.pem'
    descriptor = os.open(key, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(descriptor, 'w') as stream:
            stream.write(pem)
        pem = None
        os.environ['BIJUX_PUBLICATION_APP_PRIVATE_KEY'] = str(key)
        if image:
            from scripts.publication.images.application import main as control
            return control(context)
        else:
            from scripts.publication.__main__ import main as control
            return control(context)
    finally:
        key.unlink()
        os.environ.pop('BIJUX_PUBLICATION_APP_PRIVATE_KEY', None)


if __name__ == '__main__':
    raise SystemExit(main())
