"""Complete locked-provider value shapes for saved-plan admission controls."""
import copy
from tests.github.ruleset_fixtures import healthy_ruleset

EXPORT = {'format_version': '1.2', 'complete': True, 'errored': False, 'applyable': False}


def values(repository):
    name = repository['name']; branch = repository.get('governance', {}).get('branch_protection', {})
    api = healthy_ruleset(); rules = {row['type']: row.get('parameters', {}) for row in api['rules']}
    pull = copy.deepcopy(rules['pull_request'])
    pull['required_approving_review_count'] = branch.get('required_approving_review_count', 0)
    status = {key: value for key, value in rules['required_status_checks'].items() if key != 'required_status_checks'}
    status['required_check'] = [{'context': context, 'integration_id': 15368}
                                for context in branch.get('required_status_checks', ['example'])]
    return {key: copy.deepcopy(api[key]) for key in ('name', 'target', 'enforcement', 'bypass_actors')} | {
        'repository': name, 'conditions': [{'ref_name': [api['conditions']['ref_name']]}],
        'rules': [{'deletion': True, 'non_fast_forward': True, 'pull_request': [pull], 'required_status_checks': [status]}]}


def resource(repository):
    return {'address': 'github_repository_ruleset.main["' + repository['name'] + '"]',
            'mode': 'managed', 'type': 'github_repository_ruleset', 'name': 'main', 'values': values(repository)}


def plan(inventory):
    resources = [resource(row) for row in inventory['repositories'] if row['name'] not in {'bijux-std', 'bijux-iac'}]
    return {**EXPORT, 'planned_values': {'root_module': {'resources': resources}},
            'prior_state': {'values': {'root_module': {'resources': copy.deepcopy(resources)}}}, 'resource_changes': []}


def operation(body, actions=('no-op',)):
    item = body['planned_values']['root_module']['resources'][0]
    value = copy.deepcopy(item['values']);before = None if actions == ('create',) else copy.deepcopy(value)
    change = {key: item[key] for key in ('address', 'mode', 'type', 'name')}
    change['change'] = {'actions': list(actions), 'before': before, 'after': value, 'after_unknown': {}}
    body['resource_changes'] = [change];body['applyable'] = actions != ('no-op',)
    return change['change']
