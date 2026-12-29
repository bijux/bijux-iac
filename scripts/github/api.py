"""Read GitHub governance data without converting uncertainty into absence."""
from __future__ import annotations

import json
import os
import selectors
import time
import urllib.parse
import urllib.request
import subprocess

from scripts.io.json import MAX_JSON_BYTES, strict_json

GH_TIMEOUT_SECONDS = 30
GH_STDERR_BYTES = 64 * 1024


def bounded_gh_output(arguments: list[str]) -> bytes:
    """Bound both output streams and elapsed time before decoding provider data."""
    process = subprocess.Popen(['gh', 'api', *arguments], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    streams = selectors.DefaultSelector()
    output = bytearray()
    errors = 0
    deadline = time.monotonic() + GH_TIMEOUT_SECONDS
    try:
        streams.register(process.stdout, selectors.EVENT_READ, 'stdout')
        streams.register(process.stderr, selectors.EVENT_READ, 'stderr')
        while streams.get_map():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ValueError('authenticated GitHub read exceeded its time budget')
            ready = streams.select(remaining)
            if not ready:
                raise ValueError('authenticated GitHub read exceeded its time budget')
            for key, _ in ready:
                data = os.read(key.fileobj.fileno(), 65536)
                if not data:
                    streams.unregister(key.fileobj)
                    continue
                if key.data == 'stdout':
                    output.extend(data)
                    if len(output) > MAX_JSON_BYTES:
                        raise ValueError('authenticated GitHub response exceeded its byte budget')
                else:
                    errors += len(data)
                    if errors > GH_STDERR_BYTES:
                        raise ValueError('authenticated GitHub error output exceeded its byte budget')
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ValueError('authenticated GitHub read exceeded its time budget')
        try:
            status = process.wait(timeout=remaining)
        except subprocess.TimeoutExpired:
            raise ValueError('authenticated GitHub read exceeded its time budget') from None
        if status:
            raise subprocess.CalledProcessError(status, ['gh', 'api'])
        return bytes(output)
    finally:
        streams.close()
        if process.poll() is None:
            process.kill()
        process.wait()
        process.stdout.close()
        process.stderr.close()


def public_api_json(path: str) -> object:
    base = os.environ['BIJUX_GITHUB_READ_URL']
    parsed = urllib.parse.urlsplit(base)
    if (parsed.scheme != 'http' or parsed.hostname != '127.0.0.1' or not parsed.port
            or parsed.username or parsed.password or parsed.path != '/api/v3' or parsed.query or parsed.fragment
            or path.startswith('/') or '://' in path):
        raise ValueError('anonymous reads require the explicit loopback gateway')
    with urllib.request.urlopen(base + '/' + path, timeout=25) as response:
        return strict_json(response.read(MAX_JSON_BYTES + 1))


def gh_api_json(path: str) -> object:
    if os.environ.get('BIJUX_GITHUB_READ_URL'):
        return public_api_json(path)
    return strict_json(bounded_gh_output([path]))


def list_rulesets(repository: str) -> list[dict]:
    if os.environ.get('BIJUX_GITHUB_READ_URL'):
        pages = []
        for page in range(1, 11):
            response = public_api_json(f'repos/bijux/{repository}/rulesets?per_page=100&page={page}')
            pages.append(response)
            if not isinstance(response, list) or len(response) < 100:
                break
        else:
            raise ValueError('ruleset discovery exceeded its page bound')
    else:
        pages = strict_json(bounded_gh_output(
            ['--paginate', '--slurp', f'repos/bijux/{repository}/rulesets?per_page=100']))
    if not isinstance(pages, list) or not all(isinstance(page, list) for page in pages):
        raise ValueError("ruleset discovery must return array pages")
    rulesets = [item for page in pages for item in page]
    if not all(isinstance(item, dict) and type(item.get("id")) is int
               and isinstance(item.get("name"), str) and isinstance(item.get("target"), str) and item.get("target") in {"branch", "tag", "push"}
               for item in rulesets):
        raise ValueError("malformed ruleset discovery response")
    return rulesets
