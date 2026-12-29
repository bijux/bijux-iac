"""Expose only finite, non-secret publisher admission guard categories."""

_GUARDS = {
    'publisher filename is missing or ambiguous': 'publisher-workflow-unavailable',
    'complete publisher tree is unavailable': 'publisher-workflow-unavailable',
    'publisher must be an ordinary immutable source file': 'publisher-workflow-unavailable',
    'publisher content identity differs from the admitted tree': 'publisher-workflow-unavailable',
    'publisher content is not canonical base64': 'publisher-workflow-unavailable',
    'publisher content differs from its immutable blob identity': 'publisher-workflow-unavailable',
    'publisher workflow must be an object': 'publisher-workflow-invalid',
    'publisher must expose only manual dispatch': 'publisher-workflow-invalid',
    'publisher must require an immutable accepted commit': 'publisher-workflow-invalid',
    'publisher inputs must match its exact workflow contract': 'publisher-workflow-invalid',
    'publisher admission differs from the accepted standard': 'publisher-workflow-invalid',
    'publisher jobs must depend on successful credential-free admission': 'publisher-workflow-invalid',
    'accepted publication requires a normal two-parent PR merge': 'accepted-merge-required',
    'accepted main must have one exact merged human pull request': 'accepted-pull-required',
    'accepted pull request identity changed during admission': 'accepted-pull-changed',
    'malformed associated pull request': 'accepted-pull-invalid',
    'malformed check run': 'required-checks-invalid',
    'malformed exact-commit check response': 'required-checks-invalid',
    'malformed effective protection response': 'protection-evidence-invalid',
    'publication requires declared GitHub Actions check bindings': 'required-checks-undeclared',
    'publication requires the common protection checks': 'required-checks-undeclared',
    'accepted PR publication requires the declared owner-consolidation policy': 'owner-policy-missing',
    'accepted PR publication requires the owner approval binding': 'owner-approval-binding-missing',
    'accepted main moved during publication admission': 'accepted-main-changed',
    'request and workflow must identify the same current accepted main commit': 'accepted-main-changed',
}


def publisher_guard(error):
    """Return a reviewed category, never raw provider or credential text."""
    if type(error) is not ValueError:
        return None
    message = str(error)
    if message.startswith('unhealthy or missing exact-commit checks: '):
        return 'required-checks-unhealthy'
    if message.startswith('publication is missing canonical product check bindings: '):
        return 'required-checks-undeclared'
    return _GUARDS.get(message)
