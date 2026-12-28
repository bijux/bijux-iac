"""Observe current retired-runtime and registry boundaries without inventing history."""
from __future__ import annotations

import copy

from scripts.publication.credentials import require
from scripts.publication.retirement import PROJECTS

REGISTRY_FIELDS = {'schema_version', 'target', 'authenticated', 'complete', 'state', 'digest', 'media_type', 'body'}


def observe(subject, *, read_archived, read_registry, registry_fact):
    """Use live readers, not request JSON verdicts or reconstructed empty queues.

    Registry unavailability can support only the accepted publisher's exact-digest
    content bootstrap. Version tagging requires its later complete absence read.
    """
    require(all(callable(callback) for callback in (read_archived, read_registry, registry_fact)),
            'Current writer boundary requires live owned runtime and registry capabilities')
    archived = read_archived()
    require(isinstance(archived, dict) and archived.get('status') == 'observed-archived'
            and archived.get('remote_writes') is False and archived.get('queue_observation') == 'not-requested'
            and archived.get('controller_history') == 'not-qualified'
            and archived.get('grant_revocation') == 'not-asserted' and archived.get('requests') == 16
            and isinstance(archived.get('projects'), list) and len(archived['projects']) == len(PROJECTS),
            'Positive current archived-runtime observation required; hidden execution APIs are not empty')
    projects = archived['projects']
    require([(row.get('project_id'), row.get('project_path')) for row in projects] == list(PROJECTS)
            and all(type(row.get('project_id')) is int and row.get('archived') is True
                    and row.get('ci_execution') == 'disabled' and isinstance(row.get('main_commit'), str)
                    and len(row['main_commit']) == 40
                    and all(char in '0123456789abcdef' for char in row['main_commit']) for row in projects),
            'Archived current writer fence differs from the fixed four source identities')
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
    return {'status': 'observed-current-writer-boundary', 'archived_sources': copy.deepcopy(archived),
        'registry_before': copy.deepcopy(registry), 'content_scope': 'exact-tested-digest-content-only',
        'version_tag_admission': version, 'legacy_execution_history': 'unavailable',
        'legacy_queue_population': 'unavailable', 'controller_history_scope': 'current-github-controller',
        'grant_revocation': 'not-asserted', 'remote_writes': False}
