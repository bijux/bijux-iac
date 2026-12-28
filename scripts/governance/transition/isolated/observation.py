"""Read both qualification namespaces through the existing bounded census."""
from __future__ import annotations
import copy

from scripts.governance.transition.github.admission import require
from scripts.governance.transition.requests import digest, revision
from scripts.governance.transition.isolated import contracts



def capture(reader, repository):
    """Read one complete resource image; the owning protocol repeats comparisons."""
    expected = contracts.identity(repository); prefix = 'repos/' + repository
    metadata = reader.read('github', prefix)
    require(isinstance(metadata, dict) and type(metadata.get('id')) is int
            and metadata['id'] == expected['id'] and metadata.get('full_name') == repository
            and metadata.get('owner', {}).get('id') == contracts.OWNER
            and type(metadata['owner']['id']) is int and metadata.get('default_branch') == 'main'
            and metadata.get('private') is False and metadata.get('archived') is False
            and metadata.get('disabled') is False, 'Actual public qualification identity or execution availability differs')

    def head(branch):
        value = reader.read('github', prefix + '/git/ref/heads/' + branch)
        require(isinstance(value, dict) and value.get('ref') == 'refs/heads/' + branch
                and value.get('object', {}).get('type') == 'commit', 'Actual exact branch is unavailable')
        sha = value['object'].get('sha'); revision(sha)
        return sha

    main, branch = head('main'), head(contracts.BRANCH)
    summaries = reader.pages('github', prefix + '/rulesets?includes_parents=true')
    require(all(row.get('source') == repository and row.get('source_type') == 'Repository'
                for row in summaries), 'Inherited rules require separately admitted source custody')
    rows = []
    for summary in summaries:
        value = reader.read('github', prefix + '/rulesets/' + str(summary['id']))
        require(isinstance(value, dict) and value.get('id') == summary['id']
                and type(value.get('id')) is int and value.get('source') == repository
                and value.get('source_type') == 'Repository'
                and all(value.get(key) == summary[key] for key in
                        ('id', 'source', 'source_type', 'name', 'target', 'enforcement') if key in summary),
                'Ruleset detail does not match complete source-owned catalogue')
        rows.append(value)
    effective = reader.pages('github', prefix + '/rules/branches/' + contracts.BRANCH,
                             identity=lambda row: digest(row))
    value = {'schema': 1, 'scope': 'isolated-rehearsal', 'repository': expected,
             'main_sha': main, 'branch_sha': branch, 'rulesets': contracts.catalogue(rows),
             'effective_rules': effective,
             'actions': reader.read('github', prefix + '/actions/permissions'),
             'workflow_permissions': reader.read('github', prefix + '/actions/permissions/workflow'),
             'workflows': reader.pages('github', prefix + '/actions/workflows', member='workflows'),
             'production_authority': False}
    return contracts.validate(value, repository)


def observe(census, repository):
    """Retain complete repeated provider reads; denied/missing surfaces never mean empty."""
    return copy.deepcopy(census.stable(lambda reader: capture(reader, repository)))
