"""Observe the current GitHub publication and registry boundary without legacy gates."""
from __future__ import annotations

import copy

from scripts.publication.credentials import require

REGISTRY_FIELDS = {'schema_version', 'target', 'authenticated', 'complete', 'state', 'digest', 'media_type', 'body'}


def observe(subject, *, read_registry, registry_fact):
    """Use live readers, not request JSON verdicts or reconstructed empty queues.

    Registry unavailability can support only the accepted publisher's exact-digest
    content bootstrap. Version tagging requires its later complete absence read.
    """
    require(all(callable(callback) for callback in (read_registry, registry_fact)),
            'Current GitHub publication boundary requires live owning registry capabilities')
    registry = read_registry()
    require(isinstance(registry, dict) and set(registry) == REGISTRY_FIELDS
            and type(registry['schema_version']) is int and registry['schema_version'] == 1
            and registry['target'] == subject['destination'] + ':' + subject['release_tag']
            and registry['authenticated'] is True,
            'Current registry observation requires its exact authenticated package/version')
    if registry['state'] == 'unavailable':
        require(registry['complete'] is False and all(registry[key] is None for key in ('digest', 'media_type', 'body')),
                'Known partial registry content cannot be relabelled as an unknown first namespace')
        version = 'not-granted; complete live tag readback required after content bootstrap'
    else:
        checked = registry_fact(copy.deepcopy(registry), copy.deepcopy(subject))
        require(isinstance(checked, dict) and checked == registry
                and registry['complete'] is True and registry['state'] in {'present', 'absent'},
                'Complete exact owning registry graph or authenticated absence required')
        version = ('not-granted; existing tag requires authenticated successful release acknowledgment'
                   if registry['state'] == 'present' else 'not-granted; publisher must reobserve complete absence')
    return {'status': 'observed-current-writer-boundary', 'historical_retirement': 'not-requested; historical-accounting-only',
        'registry_before': copy.deepcopy(registry), 'content_scope': 'exact-tested-digest-content-only',
        'version_tag_admission': version, 'legacy_execution_history': 'unavailable',
        'legacy_queue_population': 'unavailable', 'controller_history_scope': 'current-github-controller',
        'grant_revocation': 'not-asserted', 'remote_writes': False}
