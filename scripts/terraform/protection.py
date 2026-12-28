"""Render the owned protection policy as native Terraform JSON configuration."""
from __future__ import annotations

from scripts.github.protection import configuration


def module_configuration() -> dict:
    policy = configuration()
    pull_request = policy['pull_request']
    pull_request['required_approving_review_count'] = '${var.ruleset_required_approving_review_count[each.value]}'
    checks = policy['required_status_checks']
    checks['dynamic'] = {'required_check': {
        'for_each': '${toset(var.ruleset_required_status_checks[each.value])}',
        'content': {'context': '${required_check.value}', 'integration_id': policy['status_app_id']}}}
    body = {key: policy[key] for key in ('name', 'target', 'enforcement')}
    body.update(for_each='${var.ruleset_repositories}', repository='${each.value}',
                conditions=[{'ref_name': [policy['conditions']['ref_name']]}],
                rules=[{'deletion': policy['deletion'], 'non_fast_forward': policy['non_fast_forward'],
                        'pull_request': [pull_request], 'required_status_checks': [checks]}])
    return {'resource': {'github_repository_ruleset': {'main': body}}}
