"""Read-only consumer projection of the owning source governance policy."""
from __future__ import annotations

from scripts.github.protection import configuration, compare_settings, ruleset_mismatches


def expected_ruleset(required_checks, *, review_count=0):
    policy = configuration(review_count)
    return {key: policy[key] for key in ('name', 'target', 'enforcement', 'bypass_actors', 'conditions')} | {
        'rules': {
            **{name: {} for name in ('deletion', 'non_fast_forward') if policy[name]},
            'pull_request': policy['pull_request'],
            'required_status_checks': policy['required_status_checks'] | {'required_status_checks': [
                {'context': context, 'integration_id': policy['status_app_id']}
                for context in sorted(required_checks)]},
        },
    }
