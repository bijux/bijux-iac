"""Assemble independently tested platform images without rebuilding their bytes."""
from __future__ import annotations

import copy
import hashlib
import io
import os
from pathlib import Path
import re
import stat
import tarfile

from . import contracts, evidence, layout, oci, qualification

FILES = {'context': 'context.tar', 'graph': 'graph.json', 'qualification': 'qualification/qualification.json',
         'source_version': 'source_version.json', 'payload': 'payload.json', 'sbom': 'sbom.json'}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def capture(path, *, maximum):
    path = Path(path).absolute()
    require(path == path.resolve() and all(not item.is_symlink() for item in (path, *path.parents)),
            'platform artifact requires a physical path without aliases')
    before = oci.ordinary(path)
    require(0 < before.st_size <= maximum, 'platform artifact is empty or exceeds its byte bound')
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), 'rb') as stream:
        opened = os.fstat(stream.fileno())
        data = stream.read(maximum + 1)
        after = os.fstat(stream.fileno())
    current = path.lstat()
    fields = ('st_dev', 'st_ino', 'st_size', 'st_mtime_ns', 'st_ctime_ns', 'st_nlink')
    require(stat.S_ISREG(opened.st_mode) and len(data) == before.st_size
            and all(getattr(before, key) == getattr(value, key) for value in (opened, after, current) for key in fields),
            'platform artifact changed during capture')
    return data


def platform_result(directory, request, platform):
    root = Path(directory).absolute()
    require(root == root.resolve() and all(not item.is_symlink() for item in (root, *root.parents)),
            'platform output requires a physical directory')
    oci.ordinary(root, directory=True)
    result = evidence.decode(capture(root / 'result.json', maximum=contracts.MAX_EVIDENCE_BYTES))
    require(result.get('schema_version') == 1 and result.get('status') == 'qualified'
            and result.get('repository') == request['repository']
            and result.get('source_revision') == request['source_revision'] and result.get('version') == request['version']
            and result.get('platform') == platform and type(result.get('build_invocations')) is int
            and result['build_invocations'] == 1 and result.get('registry_publication') is False
            and result.get('final_multi_platform_index_executed') is False,
            'platform result differs from the one-build candidate subject')
    image = contracts.digest(result.get('image_digest'))
    leaf = contracts.digest(result.get('platform_manifest'))
    require(result.get('executed_subject_digest') == image,
            'platform result does not bind the actual executed image subject')
    descriptors = result.get('files')
    require(isinstance(descriptors, dict) and set(descriptors) == set(FILES),
            'platform result requires its exact complete retained files')
    files = {}
    for name, relative in FILES.items():
        row = descriptors[name]
        require(isinstance(row, dict) and set(row) == {'path', 'sha256', 'size'} and row['path'] == relative
                and type(row['size']) is int and 0 < row['size'] <= contracts.MAX_LAYOUT_BYTES,
                'platform file descriptor differs from its source-owned path')
        maximum = contracts.MAX_LAYOUT_BYTES if name == 'context' else contracts.MAX_EVIDENCE_BYTES
        body = capture(root / relative, maximum=maximum)
        require(len(body) == row['size'] and evidence.sha256(body) == row['sha256'],
                'platform retained artifact does not match its exact descriptor')
        files[name] = body
    require(result.get('context_sha256') == descriptors['context']['sha256'], 'platform context identity differs')
    graph, qualified, source_version, payload, sbom = (evidence.decode(files[key])
        for key in ('graph', 'qualification', 'source_version', 'payload', 'sbom'))
    require(graph.get('status') == 'verified' and graph.get('repository') == request['repository']
            and graph.get('source_revision') == request['source_revision'] and graph.get('version') == request['version']
            and graph.get('image_digest') == image and isinstance(graph.get('platforms'), dict)
            and set(graph['platforms']) == {platform} and graph['platforms'][platform].get('manifest_digest') == leaf,
            'platform graph differs from the tested image subject')
    execution_image = contracts.digest(result.get('execution_image_id', image))
    require(execution_image in {image, leaf, graph['platforms'][platform].get('configuration_digest')}
            and qualified.get('execution_images', {platform: image}) == {platform: execution_image}
            and payload.get('execution_image', image) == execution_image,
            'platform physical execution identity differs from its admitted graph')
    require(qualified.get('status') == 'qualified' and qualified.get('source_plan_parity_verified') is True
            and qualified.get('repository') == request['repository'] and qualified.get('source_revision') == request['source_revision']
            and qualified.get('version') == request['version'] and qualified.get('image_digest') == image
            and qualified.get('platforms') == [platform]
            and qualified.get('oci_graph_sha256') == evidence.sha256(evidence.canonical(graph))
            and qualified.get('source_version_sha256') == evidence.sha256(evidence.canonical(source_version))
            and source_version.get('version') == request['version'],
            'platform qualification does not bind its exact source and graph')
    qualification.source_identity(source_version, request['repository'], request['version'])
    licenses = qualified.get('project_license_hashes')
    license_paths = contracts.profile(request['repository'])['license_paths']
    require(isinstance(licenses, dict) and set(licenses) == set(license_paths)
            and all(isinstance(value, str) and re.fullmatch(r'[a-f0-9]{64}', value) for value in licenses.values()),
            'platform qualification lacks the independently compared physical project licences')
    prefix = platform.replace('/', '-')
    parity = ('plan', 'check') if request['repository'] == 'bijux/bijux-std' else ('validate', 'compare')
    expected = {'version': 0, 'licences': 0, parity[0]: 0, parity[1]: 1 if parity[1] == 'check' else 2}
    observations = qualified.get('observations');source_observations = qualified.get('source_observations')
    require(isinstance(observations, list) and len(observations) == len(expected)
            and all(isinstance(row, dict) and isinstance(row.get('name'), str) for row in observations)
            and {row.get('name') for row in observations} == {prefix + '-' + name for name in expected}
            and all(row.get('platform') == platform and type(row.get('exit_status')) is int
                    and row['exit_status'] == expected[row['name'].removeprefix(prefix + '-')]
                    for row in observations), 'platform qualification lacks the exact successful image observations')
    require(isinstance(source_observations, list) and len(source_observations) == len(parity)
            and all(isinstance(row, dict) and isinstance(row.get('name'), str) for row in source_observations)
            and {row.get('name') for row in source_observations} == {prefix + '-' + name for name in parity},
            'platform qualification lacks independent source observations')
    images = {row['name']: row for row in observations}
    require(all(row.get('execution_image', image) == execution_image
                and ('create_argv' not in row or (isinstance(row['create_argv'], list)
                     and row['create_argv'].count(execution_image) == 1)) for row in observations),
            'platform observations do not bind the actual immutable execution identity')
    for row in source_observations:
        command = row['name'].removeprefix(prefix + '-')
        require(row.get('command') == command and type(row.get('exit_status')) is int
                and row['exit_status'] == expected[command] and isinstance(row.get('input_hashes'), dict)
                and evidence.equal(row['input_hashes'], images[row['name']].get('input_hashes')),
                'image and independent source observations do not share the same fixture inputs')
    forbidden = payload.get('forbidden_runtime')
    require(payload.get('status') == 'observed' and payload.get('repository') == request['repository']
            and payload.get('source_revision') == request['source_revision'] and payload.get('version') == request['version']
            and payload.get('platform') == platform and payload.get('image_digest') == image
            and isinstance(forbidden, dict) and set(forbidden) == {'commands', 'modules', 'apk_packages', 'python_distributions'}
            and all(value == [] for value in forbidden.values())
            and evidence.equal(payload.get('sbom'), sbom) and payload.get('sbom_sha256') == evidence.sha256(evidence.canonical(sbom))
            and sbom.get('bomFormat') == 'CycloneDX' and isinstance(sbom.get('components'), list),
            'platform payload or SBOM differs from its observed runtime')
    return {'root': root, 'result': result, 'context': files['context'], 'graph': graph,
            'qualification': qualified, 'source_version': source_version, 'sbom': sbom}


def composite_context(rows):
    require(sum(len(row['context']) for row in rows.values()) + 16384 <= contracts.MAX_LAYOUT_BYTES,
            'combined build context exceeds its bounded artifact domain')
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode='w', format=tarfile.PAX_FORMAT) as bundle:
        for platform, row in sorted(rows.items()):
            body = row['context'];member = tarfile.TarInfo(platform.split('/')[1] + '/context.tar')
            member.size = len(body);member.mode = 0o644;member.uid = member.gid = 0;member.mtime = 0
            bundle.addfile(member, io.BytesIO(body))
    body = output.getvalue()
    require(len(body) <= contracts.MAX_LAYOUT_BYTES, 'combined build context exceeds its byte bound')
    return body


def combined_sbom(rows, request):
    components = [];refs = set()
    source_component = {'type': 'application', 'bom-ref': request['repository'] + '@' + request['source_revision'],
                        'name': request['repository'].split('/')[1], 'version': request['version'],
                        'externalReferences': [{'type': 'vcs', 'url': 'https://github.com/' + request['repository']
                                                + '/commit/' + request['source_revision']}]}
    for platform, row in sorted(rows.items()):
        sbom = row['sbom'];metadata = sbom.get('metadata')
        require(isinstance(metadata, dict) and isinstance(metadata.get('component'), dict),
                'platform SBOM lacks its source component')
        require(evidence.equal(source_component, metadata['component']),
                'platform SBOM source component differs from the admitted repository, revision or version')
        for original in sbom['components']:
            require(isinstance(original, dict) and isinstance(original.get('bom-ref'), str) and original['bom-ref'],
                    'platform SBOM component requires its own identity')
            item = copy.deepcopy(original);item['bom-ref'] += '#platform=' + platform
            require(item['bom-ref'] not in refs, 'platform SBOM contains duplicate component identities')
            refs.add(item['bom-ref'])
            properties = item.setdefault('properties', [])
            require(isinstance(properties, list), 'platform SBOM component properties are malformed')
            properties.append({'name': 'bijux:platform', 'value': platform})
            components.append(item)
    return {'bomFormat': 'CycloneDX', 'specVersion': '1.6', 'version': 1,
            'metadata': {'component': source_component,
                         'properties': [{'name': 'bijux:source-revision', 'value': request['source_revision']},
                                        {'name': 'bijux:scope', 'value': 'combined per-platform observed components; no vulnerability or licence-compliance verdict'}]},
            'components': sorted(components, key=lambda item: item['bom-ref'])}


def assemble(request, platform_outputs, output, *, producer):
    """Bind two actual platform executions to a verified, unexecuted parent index."""
    request = contracts.request_identity(request)['subject']
    require(request['operation'] == 'candidate', 'index assembly requires a candidate request')
    evidence.producer(producer, request)
    platforms = contracts.profile(request['repository'])['platforms']
    require(isinstance(platform_outputs, dict) and set(platform_outputs) == set(platforms),
            'index assembly requires exactly the supported platform artifacts')
    rows = {platform: platform_result(platform_outputs[platform], request, platform) for platform in platforms}
    first = rows[platforms[0]]['source_version']
    require(all(evidence.equal(first, row['source_version']) for row in rows.values()),
            'platform builds disagree on the source version interface')
    licenses = rows[platforms[0]]['qualification']['project_license_hashes']
    require(all(evidence.equal(licenses, row['qualification']['project_license_hashes']) for row in rows.values()),
            'platform builds disagree on the independently verified project licences')
    output = Path(output).absolute()
    require('artifacts' in output.parts, 'image assembly output belongs under the owning artifacts directory')
    target = layout.fresh_directory(output)
    extracted = {platform: layout.extract(row['root'] / 'image.tar', target / ('input-' + platform.split('/')[1]))
                 for platform, row in rows.items()}
    merged = layout.merge(extracted, target / 'layout', repository=request['repository'],
                          source_revision=request['source_revision'], version=request['version'],
                          expected_digests={platform: row['result']['image_digest'] for platform, row in rows.items()})
    graph = merged['graph']
    for platform, row in rows.items():
        require(evidence.equal(merged['tested_platform_graphs'][platform], row['graph'])
                and graph['platforms'][platform]['manifest_digest'] == row['result']['platform_manifest'],
                'physical platform graph differs from the retained tested evidence')
    qualification = {'schema_version': 1, 'status': 'qualified', 'repository': request['repository'],
                     'source_revision': request['source_revision'], 'version': request['version'],
                     'image_digest': graph['image_digest'], 'platforms': list(platforms),
                     'oci_graph_sha256': evidence.sha256(evidence.canonical(graph)),
                     'source_version_sha256': evidence.sha256(evidence.canonical(first)),
                     'project_license_hashes': licenses,
                     'source_plan_parity_verified': True, 'parent_index_verified': True,
                     'parent_index_executed': False,
                     'platform_executions': {platform: {'executed_subject_digest': row['result']['executed_subject_digest'],
                         'execution_image_id': row['result'].get('execution_image_id', row['result']['image_digest']),
                         'platform_manifest': row['result']['platform_manifest'],
                         'qualification_sha256': evidence.sha256(evidence.canonical(row['qualification']))}
                         for platform, row in rows.items()}}
    candidate, files = evidence.create(request=request, expected_producer=producer, graph=graph,
                                       qualification=qualification, source_version=first,
                                       context=composite_context(rows), sbom=combined_sbom(rows, request))
    evidence_dir = target / 'evidence';evidence_dir.mkdir()
    for name, body in files.items():
        (evidence_dir / (name + ('.tar' if name == 'context' else '.json'))).write_bytes(body)
    (evidence_dir / 'candidate.json').write_bytes(evidence.canonical(candidate))
    layout.archive(merged['layout'], target / 'layout.tar')
    return {'schema_version': 1, 'status': 'qualified', 'image_digest': graph['image_digest'],
            'platform_manifests': candidate['platform_manifests'], 'candidate_sha256': evidence.sha256(evidence.canonical(candidate)),
            'evidence': str(evidence_dir), 'layout': str(target / 'layout.tar'),
            'parent_index_verified': True, 'parent_index_executed': False, 'rebuild_performed': False}
