"""Resolve only independently reviewed catalogue entries; never execute an image."""
from __future__ import annotations

from .contracts import PROFILES, catalogue, reference, require


def resolve(value, trusted_catalogue, *, command, source_revision=None, allow_candidate=False) -> dict:
    ref = reference(value)
    require(type(allow_candidate) is bool, 'local candidate admission must be explicit')
    require(isinstance(command, str) and command in PROFILES[ref['profile']]['commands'],
            'runtime command is outside its profile; governance permits read-only checks only')
    if source_revision is not None:
        require(source_revision == ref['source_revision'], 'runtime image and standards source pin disagree')
    entries = catalogue(trusted_catalogue)['releases']
    matches = [row for row in entries if row['reference'] == ref]
    require(len(matches) == 1, 'exact runtime release is unavailable; no tag, local source or alternate image fallback')
    selected = matches[0]
    require(selected['state'] == ('local-candidate' if allow_candidate else 'released'),
            'runtime requires a reviewed release; local candidates are not publication evidence')
    return {'schema_version': 1, 'status': 'resolved', 'mode': 'image',
            'reference': dict(ref), 'version': selected['version'], 'producer': dict(selected['producer']),
            'configuration_digest': selected['configuration_digest'],
            'manifest_digest': selected['manifest_digest'], 'evidence': dict(selected['evidence']),
            'oci_index': selected['oci_index'], 'oci_manifest': selected['oci_manifest'],
            'command': command, 'execution_authorized': False,
            'scope': 'local-candidate' if allow_candidate else 'reviewed-release'}
