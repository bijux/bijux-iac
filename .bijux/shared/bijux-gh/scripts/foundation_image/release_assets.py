"""Publish immutable mapping assets with bounded post-write observation."""
from __future__ import annotations

import hashlib
from pathlib import Path
import time

from . import contracts, layout, mapping


def require(condition, message):
    if not condition:
        raise ValueError(message)


def _listing(read, path):
    rows = []; seen = set()
    for page in range(1, 11):
        values = read(path + '?per_page=100&page=' + str(page))
        require(isinstance(values, list) and len(values) <= 100, 'complete provider catalogue is unavailable')
        for row in values:
            require(isinstance(row, dict) and type(row.get('id')) is int and row['id'] > 0
                    and row['id'] not in seen, 'provider catalogue has invalid or duplicate identities')
            seen.add(row['id']); rows.append(row)
        if len(values) < 100:
            return rows
    raise ValueError('provider catalogue exceeds its bounded population')


def _observe(observe, *, clock, sleep):
    deadline = clock() + 10
    for index in range(5):
        try:
            value = observe()
            if value is not None:
                return value
        except ValueError:
            pass
        if index < 4 and clock() < deadline:
            sleep(min(1, max(0, deadline - clock())))
    raise ValueError('acknowledged provider write remains unconfirmed; no automatic retry')


def publish(request, subject: bytes, bundle: bytes, *, run: int, attempt: int, output: Path,
            read, write, fresh, expected_release_id=None, allow_create=True,
            clock=time.monotonic, sleep=time.sleep) -> dict:
    """Write at most once per missing item; never replace existing release assets."""
    require(isinstance(request, dict) and all(callable(x) for x in (read, write, fresh, clock, sleep)),
            'release publication capabilities are required')
    require(isinstance(subject, bytes) and isinstance(bundle, bytes) and subject and bundle
            and len(subject) <= contracts.MAX_EVIDENCE_BYTES and len(bundle) <= contracts.MAX_EVIDENCE_BYTES,
            'bounded signed mapping bytes are required')
    require(type(allow_create) is bool and (expected_release_id is None or
            (type(expected_release_id) is int and expected_release_id > 0)), 'invalid expected release')
    tag = mapping.release_tag(request['version'])
    names = mapping.asset_names(request['version'], run=run, attempt=attempt)
    ref = 'refs/tags/' + tag
    source = request['source_revision']

    def exact_tag():
        rows = read('/git/matching-refs/tags/' + tag)
        require(isinstance(rows, list) and len(rows) <= 100, 'complete mapping tag observation is unavailable')
        found = [row for row in rows if isinstance(row, dict) and row.get('ref') == ref]
        require(len(found) <= 1, 'mapping tag is ambiguous')
        if not found:
            return None
        require(found[0].get('object', {}).get('type') == 'commit'
                and found[0]['object'].get('sha') == source, 'mapping tag belongs to another source')
        return found[0]

    if exact_tag() is None:
        require(allow_create and expected_release_id is None, 'required immutable mapping tag is absent')
        require(fresh() is True, 'current release claim is unavailable')
        ack = write('create-tag', {'ref': ref, 'sha': source})
        require(isinstance(ack, dict) and ack.get('ref') == ref and ack.get('object', {}).get('type') == 'commit'
                and ack['object'].get('sha') == source, 'mapping tag creation is unconfirmed')
        _observe(exact_tag, clock=clock, sleep=sleep)

    releases = [row for row in _listing(read, '/releases') if row.get('tag_name') == tag]
    require(len(releases) <= 1, 'mapping release tag has duplicate releases')

    def valid_release(row, expected):
        require(isinstance(row, dict) and type(row.get('id')) is int and row['id'] > 0
                and (expected is None or row['id'] == expected) and row.get('tag_name') == tag
                and row.get('target_commitish') == source and row.get('draft') is False
                and row.get('prerelease') is False, 'mapping release identity or visibility differs')
        return row

    if releases:
        release_id = valid_release(releases[0], expected_release_id)['id']
        valid_release(read('/releases/' + str(release_id)), release_id)
    else:
        require(allow_create and expected_release_id is None, 'required immutable mapping release is absent')
        payload = {'tag_name': tag, 'target_commitish': source, 'name': 'Foundation executable image ' + request['version'],
                   'body': 'Immutable executable image mapping. OCI/tool version ' + request['release_tag'] + '.',
                   'draft': False, 'prerelease': False, 'make_latest': 'false'}
        require(fresh() is True, 'current release claim is unavailable')
        ack = valid_release(write('create-release', payload), None)
        release_id = ack['id']
        _observe(lambda: valid_release(read('/releases/' + str(release_id)), release_id), clock=clock, sleep=sleep)

    assets_dir = layout.fresh_directory(Path(output))
    for kind, body in (('mapping', subject), ('bundle', bundle)):
        name = names[kind]; digest = 'sha256:' + hashlib.sha256(body).hexdigest()
        path = assets_dir / name
        with path.open('xb') as stream:
            stream.write(body)

        def exact_asset():
            found = [row for row in _listing(read, '/releases/' + str(release_id) + '/assets') if row.get('name') == name]
            require(len(found) <= 1, 'immutable mapping asset has duplicate provider identities')
            if not found:
                return None
            require(type(found[0].get('size')) is int and found[0]['size'] == len(body)
                    and found[0].get('digest') == digest, 'immutable mapping asset has different or unverified bytes')
            return found[0]

        if exact_asset() is None:
            require(fresh() is True, 'current release claim is unavailable')
            require(exact_tag() is not None, 'mapping tag disappeared before asset publication')
            valid_release(read('/releases/' + str(release_id)), release_id)
            if exact_asset() is None:
                write('upload-asset', {'tag': tag, 'path': str(path), 'name': name})
                _observe(exact_asset, clock=clock, sleep=sleep)

    require(exact_tag() is not None, 'mapping tag disappeared before final readback')
    valid_release(read('/releases/' + str(release_id)), release_id)
    return {'schema_version': 1, 'status': 'published', 'repository': request['repository'], 'mapping_tag': tag,
            'mapping_sha256': hashlib.sha256(subject).hexdigest(), 'bundle_sha256': hashlib.sha256(bundle).hexdigest(),
            'image_digest': request['image_digest'], 'immutable_assets': names, 'old_assets_replaced': False,
            'publisher_run_id': run, 'publisher_attempt': attempt, 'release_id': release_id}
