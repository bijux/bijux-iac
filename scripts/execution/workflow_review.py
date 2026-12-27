"""Read a bounded immutable review artifact from a successful protected run."""
from __future__ import annotations

import argparse
from datetime import datetime
import hashlib
import io
import math
import os
from pathlib import Path
import re
import selectors
import subprocess
import time
import zipfile

from scripts.execution.decision_binding import REPOSITORY, WORKFLOW, canonical_digest, create_review, require_source
from scripts.execution.receipts import persist_receipt
from scripts.inventory.repositories import ROOT
from scripts.io.json import MAX_JSON_BYTES, strict_json

MAX_ARCHIVE_BYTES = 2 * MAX_JSON_BYTES
MAX_ARTIFACTS = 1000


def bounded_command(command: list[str], *, maximum: int, timeout: float = 30, environment: dict | None = None) -> bytes:
    """Bound both pipe memory and wall time, including failed or stalled downloads."""
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=environment)
    deadline = time.monotonic() + timeout
    body = bytearray()
    try:
        with selectors.DefaultSelector() as selector:
            selector.register(process.stdout, selectors.EVENT_READ)
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0 or not selector.select(remaining):
                    raise ValueError('review artifact read exceeded its time bound')
                part = os.read(process.stdout.fileno(), min(65536, maximum + 1 - len(body)))
                if not part:
                    break
                body.extend(part)
                if len(body) > maximum:
                    raise ValueError('review artifact read exceeded its byte bound')
        remaining = deadline - time.monotonic()
        if remaining <= 0 or process.wait(timeout=remaining) != 0:
            raise ValueError('review artifact read failed')
        return bytes(body)
    except subprocess.TimeoutExpired:
        raise ValueError('review artifact read exceeded its time bound') from None
    finally:
        process.stdout.close()
        if process.poll() is None:
            process.kill()
        process.wait()


def _read(path: str, maximum: int) -> bytes:
    # The administration credential is never used to resolve review artifacts.
    # gh owns HTTPS and redirect handling for the fixed primary API origin.
    token = os.environ.get('BIJUX_REVIEW_READ_TOKEN', '')
    if not token or os.environ.get('BIJUX_GITHUB_READ_URL'):
        raise ValueError('review artifacts require the dedicated primary read credential')
    environment = {**os.environ, 'GH_TOKEN': token, 'GH_HOST': 'github.com'}
    return bounded_command(['gh', 'api', '--hostname', 'github.com', path],
                           maximum=maximum, environment=environment)


def _read_json(path: str) -> object:
    return strict_json(_read(path, MAX_JSON_BYTES))


def _read_archive(path: str) -> bytes:
    return _read(path, MAX_ARCHIVE_BYTES)


def timestamp(value: str) -> int:
    if not isinstance(value, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z', value):
        raise ValueError('review origin needs complete UTC timestamps')
    return int(datetime.fromisoformat(value.replace('Z', '+00:00')).timestamp())


def positive_identifier(value: str) -> int:
    if not isinstance(value, str) or not re.fullmatch(r'[1-9][0-9]{0,19}', value):
        raise ValueError('review reference needs bounded canonical numeric identifiers')
    return int(value)


def read_review_artifact(run_id: str, attempt: str, commit: str, *, current_run: str | None = None,
                         now: int | None = None) -> tuple[dict, dict]:
    run_number, attempt_number = positive_identifier(run_id), positive_identifier(attempt)
    current = os.environ.get('GITHUB_RUN_ID', '') if current_run is None else current_run
    if not current or run_id == current:
        raise ValueError('review must come from a separate prior protected preflight run')
    observed = int(time.time()) if now is None else now
    source = {'repository': REPOSITORY, 'workflow': WORKFLOW, 'run_id': run_number,
              'attempt': attempt_number, 'sha': commit}
    require_source(source)
    base = f'repos/{REPOSITORY}'
    repository = _read_json(base)
    workflow = _read_json(f'{base}/actions/workflows/{WORKFLOW.rsplit("/", 1)[1]}')
    run = _read_json(f'{base}/actions/runs/{run_number}/attempts/{attempt_number}')
    if (not isinstance(repository, dict) or repository.get('full_name') != REPOSITORY
            or type(repository.get('id')) is not int or repository['id'] <= 0
            or not isinstance(workflow, dict) or type(workflow.get('id')) is not int
            or workflow.get('path') != WORKFLOW or not isinstance(run, dict)):
        raise ValueError('review repository or workflow origin is unavailable')
    identity = {'id': repository['id'], 'full_name': REPOSITORY}
    expected = {'id': run_number, 'run_attempt': attempt_number, 'workflow_id': workflow['id'],
                'path': WORKFLOW, 'event': 'workflow_dispatch', 'head_branch': 'main', 'head_sha': commit,
                'status': 'completed', 'conclusion': 'success'}
    if (any(run.get(key) != value or type(run.get(key)) is not type(value) for key, value in expected.items())
            or any(not isinstance(run.get(key), dict)
                   or any(run[key].get(field) != value for field, value in identity.items())
                   for key in ('repository', 'head_repository'))):
        raise ValueError('review run must be the successful protected main attempt for these exact inputs')
    created, started, finished = (timestamp(run.get(key)) for key in ('created_at', 'run_started_at', 'updated_at'))
    if not created <= started <= finished <= observed:
        raise ValueError('review run time bounds are inconsistent')
    artifacts = []
    total = None
    page = 1
    while total is None or len(artifacts) < total:
        result = _read_json(f'{base}/actions/runs/{run_number}/artifacts?per_page=100&page={page}')
        if (not isinstance(result, dict) or type(result.get('total_count')) is not int
                or not 0 <= result['total_count'] <= MAX_ARTIFACTS
                or (total is not None and result['total_count'] != total)
                or not isinstance(result.get('artifacts'), list)):
            raise ValueError('review artifact inventory is unavailable or changed')
        total = result['total_count']
        expected_count = min(100, total - len(artifacts))
        if len(result['artifacts']) != expected_count or not all(isinstance(row, dict) for row in result['artifacts']):
            raise ValueError('review artifact inventory is incomplete')
        artifacts.extend(result['artifacts'])
        page += 1
        if page > math.ceil(MAX_ARTIFACTS / 100) + 1:
            raise ValueError('review artifact inventory exceeds its page bound')
    ids = [row.get('id') for row in artifacts]
    if any(type(identifier) is not int or identifier <= 0 for identifier in ids) or len(ids) != len(set(ids)):
        raise ValueError('review artifact identities are ambiguous')
    candidates = [row for row in artifacts if row.get('name') == f'governance-review-{run_number}-{attempt_number}']
    if len(candidates) != 1:
        raise ValueError('exact prior preflight review artifact is unavailable')
    artifact = candidates[0]
    artifact_source = {'id': run_number, 'head_sha': commit, 'head_branch': 'main',
                       'repository_id': repository['id'], 'head_repository_id': repository['id']}
    if (artifact.get('expired') is not False or not isinstance(artifact.get('workflow_run'), dict)
            or any(artifact['workflow_run'].get(key) != value for key, value in artifact_source.items())
            or not isinstance(artifact.get('digest'), str)
            or not re.fullmatch(r'sha256:[0-9a-f]{64}', artifact['digest'])
            or not started <= timestamp(artifact.get('created_at')) <= timestamp(artifact.get('updated_at')) <= finished):
        raise ValueError('review artifact origin, retention or time bounds differ')
    archive_bytes = _read_archive(f'{base}/actions/artifacts/{artifact["id"]}/zip')
    if (len(archive_bytes) > MAX_ARCHIVE_BYTES
            or 'sha256:' + hashlib.sha256(archive_bytes).hexdigest() != artifact['digest']):
        raise ValueError('review archive differs from its immutable artifact digest')
    try:
        with zipfile.ZipFile(io.BytesIO(archive_bytes)) as archive:
            members = archive.infolist()
            if (len(members) != 1 or members[0].filename != 'review.json'
                    or members[0].is_dir() or members[0].file_size > MAX_JSON_BYTES):
                raise ValueError('review archive must contain only the bounded review.json file')
            with archive.open(members[0]) as stream:
                review = strict_json(stream.read(MAX_JSON_BYTES + 1))
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError, OSError):
        raise ValueError('review archive is unreadable') from None
    if (not isinstance(review, dict) or review.get('source') != source
            or review.get('operation') != 'preflight' or type(review.get('issued_at')) is not int
            or not started <= review['issued_at'] <= timestamp(artifact['created_at'])):
        raise ValueError('review descriptor differs from its protected preflight artifact origin')
    return review, {'source': source, 'artifact_id': artifact['id'], 'artifact_digest': artifact['digest']}


def publish_review(receipt: dict, *, now: int | None = None) -> dict:
    event = strict_json(Path(os.environ['GITHUB_EVENT_PATH']).read_bytes())
    sha = os.environ.get('GITHUB_SHA', '')
    if (os.environ.get('GITHUB_REPOSITORY') != REPOSITORY
            or os.environ.get('GITHUB_EVENT_NAME') != 'workflow_dispatch'
            or os.environ.get('GITHUB_REF') != 'refs/heads/main'
            or os.environ.get('GITHUB_WORKFLOW_REF') != f'{REPOSITORY}/{WORKFLOW}@refs/heads/main'
            or not isinstance(event, dict) or not isinstance(event.get('inputs'), dict)
            or event['inputs'].get('operation') != 'preflight'):
        raise ValueError('only the explicit protected preflight can publish a review descriptor')
    source = {'repository': REPOSITORY, 'workflow': WORKFLOW, 'sha': sha,
              'run_id': positive_identifier(os.environ.get('GITHUB_RUN_ID', '')),
              'attempt': positive_identifier(os.environ.get('GITHUB_RUN_ATTEMPT', ''))}
    review = create_review(receipt, source, now=now)
    persist_receipt(ROOT / 'artifacts/governance/review.json', review)
    return review


def main() -> None:
    argparse.ArgumentParser(description=__doc__).parse_args()
    review = publish_review(strict_json((ROOT / 'artifacts/governance/receipt.json').read_bytes()))
    summary = (f"Prior preflight run: {review['source']['run_id']}\n\n"
               f"Prior attempt: {review['source']['attempt']}\n\n"
               f"Reviewed canonical descriptor SHA256: `{canonical_digest(review)}`\n\n"
               "Review the descriptor's full scope and baseline before supplying this reference to apply.\n")
    with Path(os.environ['GITHUB_STEP_SUMMARY']).open('a') as stream:
        stream.write(summary)


if __name__ == '__main__':
    main()
