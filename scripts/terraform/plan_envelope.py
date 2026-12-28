"""Admit complete Terraform exports and known source-owned protection values."""
from __future__ import annotations

import json
import re
from scripts.github.protection import configuration

# Computed metadata from the locked integrations/github 6.13.0 schema.
COMPUTED_FIELDS = frozenset({'id', 'node_id', 'etag', 'ruleset_id'})


def canonical(value) -> str:
    try:
        return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False)
    except (TypeError, ValueError, RecursionError):
        raise ValueError('saved plan contains malformed JSON values') from None


def export_status(plan: dict) -> None:
    version = plan.get('format_version')
    if not isinstance(version, str) or not re.fullmatch(r'1\.(0|[1-9][0-9]{0,8})', version):
        raise ValueError('saved plan requires a supported Terraform JSON major version one')
    if plan.get('complete') is not True or plan.get('errored') is not False or type(plan.get('applyable')) is not bool:
        raise ValueError('saved plan export is incomplete, errored or lacks authoritative completion flags')


def contains_unknown(value) -> bool:
    if isinstance(value, dict): return any(contains_unknown(item) for item in value.values())
    if isinstance(value, list): return any(contains_unknown(item) for item in value)
    return value is not False and value is not None


def unknown_metadata(value) -> set[str]:
    if not isinstance(value, dict):
        raise ValueError('saved plan has malformed unknown-value metadata')
    result = set()
    for key, marker in value.items():
        if key in COMPUTED_FIELDS:
            if marker is True: result.add(key)
            elif marker is not False and marker is not None:
                raise ValueError('saved plan has malformed computed-field metadata')
        elif contains_unknown(marker):
            raise ValueError('saved plan cannot prove preservation of unrelated rules or critical protection controls')
    return result


def protection_values(value: dict) -> dict:
    return {key: member for key, member in value.items() if key not in COMPUTED_FIELDS}


def single(value, key):
    blocks = value.get(key)
    if not isinstance(blocks, list) or len(blocks) != 1 or not isinstance(blocks[0], dict):
        raise ValueError('saved plan requires one complete known ' + key + ' block')
    return blocks[0]


def require_policy(value: dict, repository: dict) -> None:
    branch = repository.get('governance', {}).get('branch_protection')
    if not isinstance(branch, dict) or not isinstance(branch.get('required_status_checks'), list):
        raise ValueError('saved plan requires a complete independently owned repository policy')
    policy = configuration(branch.get('required_approving_review_count'))
    for key in ('name', 'target', 'enforcement'):
        if type(value.get(key)) is not type(policy[key]) or value[key] != policy[key]:
            raise ValueError('saved plan differs from the owned protection envelope: ' + key)
    # A known absent optional Terraform block denotes no configured bypass.
    if 'bypass_actors' not in value or value['bypass_actors'] not in (None, []):
        raise ValueError('saved plan cannot introduce bypass actors')
    conditions = single(value, 'conditions')
    if canonical(conditions) != canonical({'ref_name': [policy['conditions']['ref_name']]}):
        raise ValueError('saved plan selectors differ from the owned protection envelope')
    rules = single(value, 'rules')
    for key in ('deletion', 'non_fast_forward'):
        if rules.get(key) is not policy[key]:
            raise ValueError('saved plan must retain ' + key + ' protection')
    pull = single(rules, 'pull_request')
    for key, expected in policy['pull_request'].items():
        if key not in pull or canonical(pull[key]) != canonical(expected):
            raise ValueError('saved plan review controls differ from the owned policy: ' + key)
    status = single(rules, 'required_status_checks')
    for key, expected in policy['required_status_checks'].items():
        if status.get(key) is not expected:
            raise ValueError('saved plan check controls differ from the owned policy: ' + key)
    checks = status.get('required_check')
    if not isinstance(checks, list) or not all(isinstance(row, dict) and isinstance(row.get('context'), str)
            and type(row.get('integration_id')) is int and row['integration_id'] == policy['status_app_id'] for row in checks):
        raise ValueError('saved plan requires complete source-bound check integrations')
    contexts = [row['context'] for row in checks]
    if len(set(contexts)) != len(contexts) or sorted(contexts) != sorted(branch['required_status_checks']):
        raise ValueError('saved plan check contexts differ from the owned repository policy')
