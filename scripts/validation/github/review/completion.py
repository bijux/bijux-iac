"""Reconcile the current review decision with its authenticated final native signer."""
from scripts.io.json import strict_json
from scripts.standards.source import require
from scripts.validation.github import execution
from scripts.validation.github.review.contracts import OWNERS, SIGNER, validate


def completed(body, native, origin, config, *, population):
    validate(config); value = strict_json(body)
    observed = population({**OWNERS, SIGNER: {'frontend': False, 'timeout_seconds': 300}}, native)
    decision = value.get('decision', {})
    require(decision.get('status') == 'passed'
            and decision.get('head_sha') == native['run']['head_sha'],
            'Authenticated review decision belongs to another current head')
    return {**execution.authenticated(body, value, native, origin, config, observed),
            'decision': decision}
