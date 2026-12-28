"""Close rehearsal identities and rule ownership to two existing public fixtures."""
from __future__ import annotations
import copy

from scripts.governance.transition.github.admission import canonical, require
from scripts.governance.transition.requests import revision

TARGETS = {'bijux/bijux-std-qualification': 1513781568,
           'bijux/bijux-iac-qualification': 1513781654}
OWNER = 222414480
BRANCH = 'authority-rehearsal'
REF = 'refs/heads/' + BRANCH
WORKFLOW = '.github/workflows/authority-rehearsal.yml'
CONDITIONS = {'ref_name': {'include': [REF], 'exclude': []}}
NAMES = {'history': 'qualification branch history', 'legacy': 'qualification legacy admission',
         'native': 'qualification native validation'}
ADMISSION = 'qualification / fixture admission'
LEGACY = 'qualification / legacy validation'
NATIVE = 'qualification / native validation'
UNRELATED = 'qualification / unrelated probe'


def identity(repository):
    require(isinstance(repository, str) and repository in TARGETS,
            'Only the two existing isolated qualification repositories are admitted')
    return {'name': repository, 'id': TARGETS[repository], 'owner_id': OWNER, 'ref': REF}


def catalogue(rows):
    require(isinstance(rows, list) and len(rows) <= 1000
            and all(isinstance(row, dict) and type(row.get('id')) is int and row['id'] > 0 for row in rows)
            and len({row['id'] for row in rows}) == len(rows), 'Complete distinct ruleset population required')
    canonical(rows)
    return sorted(copy.deepcopy(rows), key=lambda row: row['id'])


def image(value, repository, kind):
    identity(repository)
    require(kind in NAMES and isinstance(value, dict) and type(value.get('id')) is int and value['id'] > 0
            and value.get('source') == repository and value.get('source_type') == 'Repository'
            and value.get('name') == NAMES[kind] and value.get('target') == 'branch'
            and value.get('enforcement') == 'active' and value.get('conditions') == CONDITIONS
            and isinstance(value.get('rules'), list) and isinstance(value.get('bypass_actors'), list),
            'Owned rehearsal rules must target only the exact non-main branch')
    canonical(value)
    return value


def validate(value, repository):
    require(isinstance(value, dict) and set(value) == {'schema', 'scope', 'repository', 'main_sha',
            'branch_sha', 'rulesets', 'effective_rules', 'actions', 'workflow_permissions', 'workflows',
            'production_authority'} and type(value['schema']) is int and value['schema'] == 1
            and value['scope'] == 'isolated-rehearsal' and value['repository'] == identity(repository)
            and value['production_authority'] is False, 'Complete isolated observation contract required')
    revision(value['main_sha']); revision(value['branch_sha']); catalogue(value['rulesets'])
    require(isinstance(value['effective_rules'], list)
            and all(isinstance(row, dict) for row in value['effective_rules'])
            and isinstance(value['actions'], dict) and isinstance(value['workflow_permissions'], dict)
            and isinstance(value['workflows'], list)
            and all(isinstance(row, dict) and type(row.get('id')) is int and row['id'] > 0
                    for row in value['workflows'])
            and len({row['id'] for row in value['workflows']}) == len(value['workflows']),
            'Unchanged workflow/settings and effective-rule populations are required')
    canonical(value)
    return value
