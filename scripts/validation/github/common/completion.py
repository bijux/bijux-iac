"""Admit common completion only after maintained origin and final signer checks."""
from scripts.io.json import strict_json
from scripts.standards.source import require
from scripts.validation.github import execution
from scripts.validation.github.common import collector
from scripts.validation.github.common.contracts import validate


def completed(body, native, origin, config, *, population):
    validate(config); value = strict_json(body)
    observed, inapplicable = collector.observe_population(native, population, active_report=None)
    require(execution.same(value.get('inapplicable'), inapplicable)
            and isinstance(value.get('input_digests'), dict) and value['input_digests'],
            'Common inapplicable policy or original source inputs differ')
    result = execution.authenticated(body, value, native, origin, config, observed)
    return {**result, 'inapplicable': inapplicable,
            'merge_policy_qualified': native['run']['event'] == 'pull_request'
                and config['execution']['mode'] == 'production-qualification-only'}
