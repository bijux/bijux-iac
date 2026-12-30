"""Report finite controller boundaries without provider bodies or credentials."""
from __future__ import annotations

import copy
import re

from scripts.io.json import strict_json
from scripts.io.source import source_bytes

ERROR_TYPES = {'ValueError', 'HTTPFailure', 'TimeoutError', 'OSError', 'RuntimeError', 'TypeError', 'KeyError'}


def error_type(error):
    name = type(error).__name__
    return name if name in ERROR_TYPES else 'Exception'


PHASES = {'controller-initialization', 'controller-entry', 'app-credential', 'app-actor',
          'source-proof-runtime', 'source-proof', 'candidate-proof', 'registry-runtime', 'lifecycle',
          'package-history', 'package-exclusion', 'complete'}
RECOVERY_PHASES = {'recovery-custody', 'recovery-controller-native', 'recovery-publisher-native',
                   'recovery-claim-artifact', 'recovery-source-closure', 'recovery-source-inputs',
                   'recovery-origin', 'recovery-candidate-native', 'recovery-layout',
                   'recovery-implementation', 'recovery-classifier', 'recovery-registry', 'recovery-refresh'}
PHASES |= RECOVERY_PHASES
GUARDS = {
    'Existing exact selected App identity and installation are required': 'configured-app-identity',
    'Explicit dispatch App key file is required': 'app-key-file',
    'Declared dispatch installation ID is malformed': 'configured-installation-id',
    'Dispatch App signing failed': 'app-signature',
    'Dispatch App signature is unavailable': 'app-signature',
    'Existing dispatch App identity or exact permissions differ': 'app-identity',
    'Dispatch installation identity or exact permissions differ': 'installation-identity',
    'Dispatch token permissions are unverified': 'selected-token-permissions',
    'Explicit dispatch token is unavailable': 'selected-token-unavailable',
    'Dispatch token expiry is unavailable': 'selected-token-expiry',
    'Dispatch token lifetime is outside its permitted bound': 'selected-token-expiry',
    'Dispatch token must expose exactly one destination repository': 'selected-repository-population',
    'Dispatch token destination readback differs': 'selected-repository-identity',
    'Selected existing App returned another publisher': 'selected-publisher',
    'Selected App actor numeric identity differs': 'app-actor',
    'verification-root output requires an owning physical artifact directory': 'trust-output-directory',
    'Native family observation budget exhausted': 'native-family-budget',
    'Native artifact expansion exceeds family budget': 'native-artifact-budget',
    'Operator transport elapsed budget exhausted': 'invocation-deadline',
    'Operator transport API invocation budget exhausted': 'invocation-request-limit',
    'Operator transport captured-byte or elapsed budget exhausted': 'invocation-byte-time-limit',
    'Shared historical settlement deadline exhausted': 'historical-deadline',
    'Complete public proof response is unavailable': 'public-proof-response',
    'Public proof transport is unavailable': 'public-proof-transport',
    'Public proof response exceeds the combined-family byte/time bound': 'public-proof-byte-time-limit',
    'Maintained execution-origin verification is unavailable or failed': 'maintained-origin-refused',
    'Owning production Std workloads must include their complete GitHub policy family': 'std-source-owner-family',
    'Current highest role run attempt or complete native population changed': 'native-population-changed',
    'Original controller highest attempt or claim artifact changed': 'historical-controller-changed',
    'Original controller or failed publisher highest attempt changed': 'historical-publisher-changed',
    'Original local OCI layout changed after historical origin verification': 'historical-layout-changed',
}
GUARD_CODES = frozenset(GUARDS.values()) | {'unclassified'}
REQUESTS = (
    ('GET', r'/app', 'app-identity'),
    ('GET', r'/repos/bijux/bijux-(std|iac)/installation', 'repository-installation'),
    ('POST', r'/app/installations/[1-9][0-9]*/access_tokens', 'mint-selected-token'),
    ('GET', r'/installation/repositories\?per_page=100', 'selected-repositories'),
    ('GET', r'/users/bijux-publication\[bot\]', 'app-actor'),
    ('GET', r'/users/bijux-publication%5Bbot%5D', 'app-actor'),
    ('GET', r'/repos/bijux/bijux-(std|iac)/actions/variables/BIJUX_[A-Z_]+', 'publisher-policy'),
    ('POST', r'/repos/bijux/bijux-(std|iac)/actions/workflows/release-foundation-image.yml/dispatches', 'publisher-dispatch'),
)
OPERATIONS = {row[2] for row in REQUESTS} | {'unclassified'}


def guard(error):
    code = getattr(error, 'diagnostic_guard', None)
    return code if isinstance(code, str) and code in GUARD_CODES else GUARDS.get(str(error), 'unclassified')


def request(method, path, state, status=None):
    operation = next((name for verb, pattern, name in REQUESTS
                      if verb == method and isinstance(path, str) and re.fullmatch(pattern, path)), 'unclassified')
    return {'operation': operation, 'state': state if state in {'started', 'response-verified', 'failed'}
            else 'unavailable', 'status': status if type(status) is int and 100 <= status <= 599 else None}


def failure(error, context=None):
    phase = getattr(context, 'failure_phase', 'controller-initialization')
    previous = getattr(context, 'last_app_request', None)
    observed = None
    if isinstance(previous, dict) and previous.get('operation') in OPERATIONS:
        observed = {'operation': previous['operation'],
                    'state': previous.get('state') if previous.get('state') in
                    {'started', 'response-verified', 'failed'} else 'unavailable',
                    'status': previous.get('status') if type(previous.get('status')) is int
                    and 100 <= previous['status'] <= 599 else None}
    return {'schema_version': 1, 'phase': phase if phase in PHASES else 'controller-initialization',
            'guard': guard(error), 'app_request': observed}


def observations(context):
    """Read only in-memory numeric counters; never retain routes, tokens or messages."""
    registered = getattr(context, 'failure_readers', None)
    if not isinstance(registered, dict):
        return None
    def numbers(values):
        return values if all(type(value) is int and 0 <= value <= 2**53 - 1
                             for value in values.values()) else {'status': 'unavailable'}
    readers = {}
    for name in ('controller', 'publisher', 'historical-publisher', 'bootstrap-publisher'):
        native = getattr(registered.get(name), 'native', None)
        if native is not None:
            readers[name] = numbers({'api_invocations': getattr(native, 'requests', None),
                'maximum_api_invocations': getattr(native, 'request_limit', None),
                'captured_bytes': getattr(native, 'bytes', None), 'maximum_captured_bytes': getattr(native, 'bytes_limit', None)})
    budget = getattr(context, 'budget', None)
    result = {'schema_version': 1, 'source_readers': readers, 'authority': 'diagnostic-only'}
    if budget is not None:
        elapsed = budget.clock() - budget.started
        result['invocation'] = numbers({'api_invocations': budget.calls,
            'maximum_api_invocations': budget.maximum_calls, 'captured_bytes': budget.bytes,
            'maximum_captured_bytes': budget.maximum_bytes,
            'elapsed_milliseconds': int(max(0, elapsed) * 1000), 'maximum_milliseconds': budget.seconds * 1000})
    binary = getattr(context, 'failure_binary', None)
    if binary is not None:
        result['binary_evidence'] = numbers({'compressed_and_expanded_bytes': getattr(binary, 'bytes', None),
            'api_invocations': getattr(getattr(binary, 'api', None), 'requests', None),
            'maximum_captured_bytes': 512 * 1024 * 1024})
    return result


def retain(context, value):
    """Append diagnostics to the actual last state without changing its outcome."""
    journal = getattr(context, 'journal', None)
    if journal is None or not journal.path.exists():
        return False
    previous = strict_json(source_bytes(journal.path))
    if not isinstance(previous, dict) or previous.get('authority') != 'manual-publication-request':
        return False
    retained = copy.deepcopy(previous)
    retained['failure_diagnostics'] = copy.deepcopy(value)
    counters = observations(context)
    if counters is not None:
        retained['failure_observations'] = counters
    return journal(retained) is True
