"""Run an admitted native manual request; the default operation is preflight."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import uuid

from scripts.inventory.repositories import ROOT
from scripts.publication.controller import PublicationFailure, Request, execute


def retained_failure(context, error):
    """Recognize the exact durable native receipt before creating a fallback."""
    if context is None or not isinstance(error, PublicationFailure) or error.receipt.get('receipt_retention_failed'):
        return False
    try:
        from scripts.execution.receipts import complete_bytes, regular_file
        from scripts.io.json import strict_json
        owner = error.receipt['controller']
        run, attempt = owner['run_id'], owner['attempt']
        if owner.get('provider') != 'github' or type(run) is not int or run <= 0 or type(attempt) is not int or attempt <= 0:
            return False
        expected = ROOT / 'artifacts/publication/control' / f'github-{run}-{attempt}.json'
        path = Path(context.journal.path)
        if path != expected or not regular_file(path) or any(parent.is_symlink() for parent in (path, *path.parents)):
            return False
        body = complete_bytes(path)
        history = path.parent / 'receipt-history' / (hashlib.sha256(body).hexdigest() + '.json')
        return (strict_json(body) == error.receipt and regular_file(history)
                and complete_bytes(history) == body)
    except (AttributeError, KeyError, OSError, TypeError, ValueError):
        return False


def main(context=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--operation",
        choices=["verify-credential", "preflight", "dispatch"],
        help="explicit operation; otherwise PUBLICATION_OPERATION or preflight",
    )
    arguments = parser.parse_args()
    environment = dict(os.environ)
    if arguments.operation is not None:
        environment["PUBLICATION_OPERATION"] = arguments.operation
    if environment.get('PUBLICATION_TARGET_WORKFLOW') == 'release-foundation-image':
        from scripts.publication.images.application import main as image_control
        return image_control(root=ROOT, environment=environment)
    try:
        if context is not None and hasattr(context, "prepare"):
            context.prepare(environment)
        request = Request.from_environment(environment)
        receipt = (context.execute(request, environment) if context is not None else
                   execute(request, root=ROOT, environment=environment))
    except Exception as error:
        if context is not None and hasattr(context, "refuse_preparation") and not isinstance(error, PublicationFailure):
            try:
                error = context.refuse_preparation(error) or error
            except Exception:
                pass
        receipt = (
            {
                key: error.receipt[key]
                for key in (
                    "version",
                    "authority",
                    "status",
                    "error_type",
                    "remote_writes",
                    "remote_write_attempted",
                    "dispatch",
                    "receipt_retention_failed",
                    "failed_stage",
                    "failed_guard",
                )
                if key in error.receipt
            }
            if isinstance(error, PublicationFailure)
            else {
                "version": 1,
                "authority": "manual-publication-request",
                "status": "blocked",
                "error_type": type(error).__name__,
            }
        )
        if not retained_failure(context, error):
            folder = ROOT / "artifacts/publication/control"
            try:
                if any(
                    path.is_symlink()
                    for path in (folder, *folder.parents)
                    if path.is_relative_to(ROOT)
                ):
                    raise OSError("Unsafe fallback receipt destination")
                folder.mkdir(parents=True, exist_ok=True)
                path = folder / ("blocked-" + uuid.uuid4().hex + ".json")
                with path.open("x") as stream:
                    json.dump(receipt, stream, indent=2)
                    stream.write("\n")
            except Exception:
                receipt["receipt_retention_failed"] = True
        print(json.dumps(receipt))
        return 1
    print(
        json.dumps(
            {
                "status": receipt["status"],
                "operation": receipt["operation"],
                "remote_writes": receipt["remote_writes"],
            }
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
